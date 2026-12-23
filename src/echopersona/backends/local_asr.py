"""Lazy local Whisper ASR adapter powered by optional faster-whisper.

Never imports heavyweight ML packages during app startup. Always deletes
temporary audio files on success, failure, or cancellation, and never
manufactures calibrated confidence values.
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
import threading
from time import perf_counter

from ..models import TranscriptionRequest, TranscriptionResult
from .errors import (
    BackendError,
    DependencyMissingError,
    ModelDownloadError,
    ResourceLimitError,
)


class LocalWhisperASRBackend:
    name = 'Local faster-whisper ASR'
    is_cloud = False

    def __init__(self, model_size: str = 'base.en', device: str = 'auto') -> None:
        self.model_size = model_size
        self.device = device
        self.model = None
        self._lock = threading.Lock()

    def health_check(self) -> str:
        if importlib.util.find_spec('faster_whisper'):
            return f'faster-whisper installed (model "{self.model_size}" loads on demand).'
        return 'faster-whisper not installed; install requirements-asr.txt for local voice recognition.'

    def load(self) -> None:
        with self._lock:
            self._load_unlocked()

    def _load_unlocked(self) -> None:
        if self.model is not None:
            return
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise DependencyMissingError(
                'Missing faster-whisper dependency. Install requirements-asr.txt or use typed input.'
            ) from exc

        resolved_device = self.device
        compute_type = 'int8'
        if resolved_device == 'auto':
            try:
                import torch
                resolved_device = 'cuda' if torch.cuda.is_available() else 'cpu'
            except ImportError:
                resolved_device = 'cpu'
        if resolved_device == 'mps':
            # CTranslate2 (faster-whisper) does not support Apple MPS; fall back transparently to CPU.
            resolved_device = 'cpu'
        if resolved_device == 'cuda':
            compute_type = 'float16'

        try:
            self.model = WhisperModel(self.model_size, device=resolved_device, compute_type=compute_type)
        except MemoryError as exc:
            raise ResourceLimitError('Insufficient memory to load local Whisper model.') from exc
        except Exception as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in ('connection', 'download', 'huggingface', 'http', 'offline')):
                raise ModelDownloadError(
                    f'Could not download Whisper model "{self.model_size}". Check network and cache access.'
                ) from exc
            raise BackendError(
                f'Could not load faster-whisper "{self.model_size}" on {resolved_device}.'
            ) from exc

    def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        if request.language != 'en':
            raise ValueError('Local ASR is currently configured for English ("en") only.')
        start = perf_counter()
        tmp_path: str | None = None
        with self._lock:
            self._load_unlocked()
            try:
                with tempfile.NamedTemporaryFile(prefix='echopersona-asr-', suffix='.wav', delete=False) as tmp:
                    tmp.write(request.audio_bytes)
                    tmp_path = tmp.name
                segments, _info = self.model.transcribe(
                    tmp_path,
                    language=request.language,
                    beam_size=1,
                    condition_on_previous_text=False,
                )
                parts = [seg.text.strip() for seg in segments if getattr(seg, 'text', '').strip()]
                text = ' '.join(parts).strip()
                elapsed = round(perf_counter() - start, 3)
                # Whisper log-probabilities are not calibrated confidence probabilities; leave None.
                return TranscriptionResult(
                    text=text,
                    language=request.language,
                    backend=f'{self.name} ({self.model_size})',
                    elapsed_seconds=elapsed,
                    confidence=None,
                    warnings=[],
                    status='ok' if text else 'empty',
                    recording_id=request.recording_id,
                )
            except (BackendError, ValueError):
                raise
            except Exception as exc:
                raise BackendError('Local speech recognition failed. You can retry or use typed input.') from exc
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    def unload(self) -> None:
        with self._lock:
            self.model = None
