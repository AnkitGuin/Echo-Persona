"""Speech recognition service with deduplication, hallucination checks, and transcript confirmation."""
from __future__ import annotations

from collections import OrderedDict
import re

from ..audio.conversation_audio import validate_conversation_audio
from ..backends.asr_base import ASRBackend
from ..config import Settings
from ..models import TranscriptionRequest, TranscriptionResult
from ..privacy import require_cloud_opt_in, sanitize_diagnostic_error

_COMMON_SILENCE_HALLUCINATIONS = {
    'thank you',
    'thank you.',
    'thanks for watching',
    'thanks for watching.',
    'you',
    'you.',
    'bye',
    'bye.',
    'subtitles by',
    '...',
}


def _normalize_for_hallucination_check(text: str) -> str:
    return re.sub(r'\s+', ' ', text.strip().lower())


def confirm_transcript(raw_text: str, edited_text: str) -> tuple[str, str]:
    """Validate confirmed transcript text and classify whether the user edited it."""
    cleaned = re.sub(r'\s+', ' ', (edited_text or '').strip())
    if not cleaned:
        raise ValueError('Transcript is empty. Edit the text, re-record, or type a message instead.')
    raw_clean = re.sub(r'\s+', ' ', (raw_text or '').strip())
    source = 'voice_transcript' if cleaned == raw_clean else 'voice_edited_transcript'
    return cleaned, source


class TranscriptionService:
    def __init__(self, backend: ASRBackend | None, settings: Settings, *, cache_size: int = 8) -> None:
        self.backend = backend
        self.settings = settings
        self._cache_size = max(1, cache_size)
        self._cache: OrderedDict[str, TranscriptionResult] = OrderedDict()

    def clear_cache(self) -> None:
        self._cache.clear()

    def transcribe_recording(
        self,
        audio_bytes: bytes,
        filename: str = 'recording.wav',
        *,
        recording_id: str | None = None,
    ) -> TranscriptionResult:
        if self.backend is None:
            return TranscriptionResult(
                text='',
                language=self.settings.asr_language,
                backend='none',
                status='error',
                error='Speech recognition is disabled (ASR_BACKEND=none). Use typed input instead.',
                recording_id=recording_id or '',
            )

        if getattr(self.backend, 'is_cloud', False):
            require_cloud_opt_in(self.settings, 'asr')

        try:
            checked = validate_conversation_audio(
                audio_bytes,
                filename,
                max_mb=self.settings.max_recording_mb,
                min_seconds=self.settings.min_recording_seconds,
                max_seconds=float(self.settings.max_recording_seconds),
                target_rate=16000,
            )
        except ValueError as exc:
            return TranscriptionResult(
                text='',
                language=self.settings.asr_language,
                backend=getattr(self.backend, 'name', 'asr'),
                status='error',
                error=str(exc),
                recording_id=recording_id or '',
            )

        cache_key = recording_id or checked.content_hash
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]

        req = TranscriptionRequest(
            audio_bytes=checked.wav_bytes,
            filename='normalized_16k.wav',
            language=self.settings.asr_language,
            sample_rate_hz=16000,
            recording_id=cache_key,
        )
        try:
            res = self.backend.transcribe(req)
        except PermissionError:
            raise
        except Exception as exc:
            return TranscriptionResult(
                text='',
                language=self.settings.asr_language,
                backend=getattr(self.backend, 'name', 'asr'),
                status='error',
                error=sanitize_diagnostic_error(
                    exc, 'Speech recognition failed. You can retry or use typed input.'
                ),
                warnings=list(checked.warnings),
                recording_id=cache_key,
                audio_duration_seconds=checked.duration,
            )

        normalized_text = re.sub(r'\s+', ' ', (res.text or '').strip())
        warnings = list(dict.fromkeys(checked.warnings + list(res.warnings)))

        # Guard against common Whisper phantom outputs on mostly silent recordings.
        if (
            checked.silence_fraction > 0.85
            and _normalize_for_hallucination_check(normalized_text) in _COMMON_SILENCE_HALLUCINATIONS
        ):
            normalized_text = ''
            warnings.append('Suppressed likely silence hallucination; please re-record or type your message.')

        status = 'ok' if normalized_text else 'empty'
        error = None if normalized_text else 'No intelligible speech was recognized. Retry recording or type your message.'

        final = TranscriptionResult(
            text=normalized_text,
            language=res.language,
            backend=res.backend or getattr(self.backend, 'name', 'asr'),
            elapsed_seconds=res.elapsed_seconds,
            confidence=res.confidence,
            warnings=warnings,
            error=error,
            status=status,
            recording_id=cache_key,
            audio_duration_seconds=checked.duration,
        )
        self._cache[cache_key] = final
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return final
