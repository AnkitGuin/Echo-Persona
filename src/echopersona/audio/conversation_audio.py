"""Conversation-recording audio validation and 16 kHz mono WAV preparation for ASR.

Kept separate from reference-voice validation (`audio/validation.py`) because
microphone conversation turns have distinct duration, size, and sample-rate
requirements. Performs no unmeasured denoising or speech enhancement.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from io import BytesIO
from math import gcd
import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

_ALLOWED_EXTENSIONS = {'wav', 'flac', 'ogg', 'mp3'}


@dataclass
class ConversationAudioCheck:
    wav_bytes: bytes
    duration: float
    original_sample_rate: int
    channels: int
    rms: float
    silence_fraction: float
    warnings: list[str]
    content_hash: str


def validate_conversation_audio(
    data: bytes,
    filename: str = 'recording.wav',
    *,
    max_mb: int = 15,
    min_seconds: float = 0.4,
    max_seconds: float = 60.0,
    target_rate: int = 16000,
) -> ConversationAudioCheck:
    if not data:
        raise ValueError('The microphone recording is empty. Please try recording again or type your message.')
    if len(data) > max_mb * 1024 * 1024:
        raise ValueError(f'Recording exceeds the {max_mb} MB upload limit. Record a shorter turn or type instead.')
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'wav'
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValueError('Unsupported recording format. Use WAV, FLAC, OGG, or supported MP3 audio.')

    # Inspect container metadata before allocating decoded arrays where supported.
    try:
        info = sf.info(BytesIO(data))
    except Exception as exc:
        raise ValueError('Unable to read this recording. Please retry with your microphone or type instead.') from exc

    if not 8000 <= info.samplerate <= 192000 or info.channels < 1 or info.channels > 8:
        raise ValueError('Recording has an unsupported sample rate or channel count.')
    if info.frames > 0:
        header_duration = info.frames / info.samplerate
        if header_duration > max_seconds + 0.5:
            raise ValueError(
                f'Recording is too long ({header_duration:.1f}s). Keep each turn under {max_seconds:.0f} seconds.'
            )

    try:
        arr, sr = sf.read(BytesIO(data), dtype='float32', always_2d=True)
    except Exception as exc:
        raise ValueError('Unable to decode this recording. Please retry or type your message.') from exc

    if not 8000 <= sr <= 192000 or arr.shape[1] < 1 or arr.shape[1] > 8:
        raise ValueError('Recording has an unsupported sample rate or channel count.')
    duration = len(arr) / sr
    if duration < min_seconds:
        raise ValueError(
            f'Recording is too short ({duration:.2f}s). Hold push-to-talk for at least {min_seconds:.1f} seconds.'
        )
    if duration > max_seconds:
        raise ValueError(
            f'Recording is too long ({duration:.1f}s). Keep each turn under {max_seconds:.0f} seconds.'
        )
    if not np.all(np.isfinite(arr)):
        raise ValueError('Recording contains invalid audio samples.')

    original_channels = arr.shape[1]
    mono = arr.mean(axis=1)
    channel_rms = np.sqrt(np.mean(arr.astype(np.float64) ** 2, axis=0))
    mono_rms = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2)))
    strongest = int(np.argmax(channel_rms))
    used_single_channel = (
        original_channels > 1
        and channel_rms[strongest] > 0
        and mono_rms < 0.25 * channel_rms[strongest]
    )
    if used_single_channel:
        mono = arr[:, strongest]

    rms = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2)))
    if rms < 0.0015:
        raise ValueError('No speech detected — the recording is silent or nearly silent. Check your microphone and retry.')

    warnings: list[str] = []
    if used_single_channel:
        warnings.append('Stereo channels nearly cancelled; retained the strongest channel.')
    if float(np.max(np.abs(mono))) >= 0.999:
        warnings.append('Recording appears clipped; consider lowering microphone gain.')
    silence_fraction = float(np.mean(np.abs(mono) < 0.003))
    if silence_fraction > 0.85:
        warnings.append('Most of the recording is quiet; verify the recognized transcript carefully.')

    if sr != target_rate:
        divisor = gcd(sr, target_rate)
        mono = resample_poly(mono, target_rate // divisor, sr // divisor).astype(np.float32)

    mono = np.clip(mono, -1.0, 1.0)
    out = BytesIO()
    sf.write(out, mono, target_rate, format='WAV', subtype='PCM_16')
    wav_bytes = out.getvalue()
    content_hash = hashlib.sha256(wav_bytes).hexdigest()
    return ConversationAudioCheck(
        wav_bytes=wav_bytes,
        duration=round(duration, 3),
        original_sample_rate=sr,
        channels=original_channels,
        rms=round(rms, 6),
        silence_fraction=round(silence_fraction, 3),
        warnings=warnings,
        content_hash=content_hash,
    )
