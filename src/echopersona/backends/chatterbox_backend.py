"""Lazy, offline-once-downloaded English voice-conditioned Chatterbox adapter.

Checked against resemble-ai/chatterbox docs and ChatterboxTTS.generate API.
Never import heavyweight packages on app launch.
"""
from __future__ import annotations

from io import BytesIO
import importlib.util
import threading
import numpy as np
import soundfile as sf

from ..models import SynthesisRequest
from .base import BackendOutput, TTSCapabilities
from .errors import (
    BackendError,
    DependencyMissingError,
    InvalidOutputError,
    ModelDownloadError,
    ResourceLimitError,
)


def map_expressiveness(intensity: float, neutral: bool = False) -> dict[str, float]:
    if not 0 <= intensity <= 1:
        raise ValueError('Intensity outside [0,1].')
    # The scalar is expressiveness, NOT a per-emotion strength value.
    return {
        'exaggeration': 0.5 if neutral else round(0.4 + 0.35 * intensity, 3),
        'cfg_weight': 0.5,
    }


class ChatterboxBackend:
    name = 'Chatterbox original English (local)'
    is_cloud = False

    def __init__(self, device: str = 'auto') -> None:
        self.device = device
        self.model = None
        self._lock = threading.Lock()

    def capabilities(self) -> TTSCapabilities:
        return TTSCapabilities(
            supported_controls=('exaggeration', 'cfg_weight'),
            categorical_emotion_control=False,
            supports_reference_switching=True,
            notes=[
                'Chatterbox exaggeration adjusts general expressiveness, not guaranteed categorical emotion.',
                'Voice conditioning relies on the selected authorized speaker reference clip.',
                'Upstream Chatterbox embeds PerTh audio watermarking, which this app preserves.',
            ],
        )

    def health_check(self) -> str:
        return (
            'Chatterbox package installed (weights loaded only on demand).'
            if importlib.util.find_spec('chatterbox')
            else 'chatterbox-tts not installed; use requirements-live.txt for optional live inference.'
        )

    def load(self) -> None:
        with self._lock:
            self._load_unlocked()

    def _load_unlocked(self) -> None:
        if self.model is not None:
            return
        try:
            import torch
            from chatterbox.tts import ChatterboxTTS
        except ImportError as exc:
            raise DependencyMissingError(
                'Missing Chatterbox dependency. Install requirements-live.txt in Python 3.11.'
            ) from exc
        device = self.device
        if device == 'auto':
            device = (
                'cuda'
                if torch.cuda.is_available()
                else 'mps'
                if hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()
                else 'cpu'
            )
        try:
            self.model = ChatterboxTTS.from_pretrained(device=device)
        except MemoryError as exc:
            raise ResourceLimitError(
                f'Insufficient memory to load Chatterbox on {device}.'
            ) from exc
        except Exception as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in ('out of memory', 'cuda', 'oom', 'alloc')):
                raise ResourceLimitError(
                    f'Memory or device limit while loading Chatterbox on {device}. Try CPU or free GPU memory.'
                ) from exc
            if any(tok in msg for tok in ('connection', 'download', 'huggingface', 'http', 'offline', '401', '403')):
                raise ModelDownloadError(
                    'Could not download Chatterbox weights. Check internet connectivity and cache access.'
                ) from exc
            raise BackendError(
                f'Could not load Chatterbox on {device}. Check model download, memory and runtime compatibility.'
            ) from exc

    def synthesize(self, request: SynthesisRequest) -> BackendOutput:
        if request.language != 'en':
            raise ValueError('The configured Chatterbox original backend supports English only.')
        if set(request.controls) - {'exaggeration', 'cfg_weight'}:
            raise ValueError('Unsupported Chatterbox control requested.')
        if not request.reference_path:
            raise ValueError('A consenting speaker reference is required.')
        with self._lock:
            self._load_unlocked()
            try:
                wave = self.model.generate(
                    request.text,
                    audio_prompt_path=request.reference_path,
                    **request.controls,
                )
                signal = wave.detach().cpu().float().numpy().squeeze()
                if signal.ndim != 1 or not np.isfinite(signal).all() or len(signal) == 0:
                    raise InvalidOutputError('Model returned invalid audio.')
                output = BytesIO()
                # Preserve watermark: no DSP except WAV serialization.
                sf.write(output, signal, int(self.model.sr), format='WAV', subtype='PCM_16')
                return BackendOutput(output.getvalue(), int(self.model.sr))
            except (BackendError, ValueError):
                raise
            except MemoryError as exc:
                raise ResourceLimitError('Out of memory during Chatterbox synthesis.') from exc
            except Exception as exc:
                msg = str(exc).lower()
                if 'out of memory' in msg:
                    raise ResourceLimitError('Out of memory during Chatterbox synthesis.') from exc
                raise BackendError(
                    'Chatterbox inference failed; see setup and troubleshooting guidance.'
                ) from exc

    def unload(self) -> None:
        with self._lock:
            self.model = None
