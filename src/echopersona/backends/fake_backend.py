"""Test-only deterministic synthetic tone; never used as mocked human speech."""
from __future__ import annotations

from io import BytesIO
import numpy as np
import soundfile as sf

from ..models import SynthesisRequest
from .base import BackendOutput, TTSCapabilities


class FakeBackend:
    name = 'Fake test tone (never speech)'
    is_cloud = False

    def __init__(self, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.call_count = 0
        self.last_request: SynthesisRequest | None = None

    def capabilities(self) -> TTSCapabilities:
        return TTSCapabilities(
            supported_controls=(),
            categorical_emotion_control=False,
            supports_reference_switching=True,
            notes=['Test fixture emitting a deterministic 440 Hz tone; never human speech.'],
        )

    def health_check(self) -> str:
        return 'Test fixture ready.'

    def load(self) -> None:
        pass

    def synthesize(self, request: SynthesisRequest) -> BackendOutput:
        self.call_count += 1
        self.last_request = request
        if self.fail_with is not None:
            raise self.fail_with
        sr = 16000
        t = np.arange(sr // 4, dtype=np.float32) / sr
        samples = 0.15 * np.sin(2 * np.pi * 440 * t)
        out = BytesIO()
        sf.write(out, samples, sr, format='WAV')
        return BackendOutput(out.getvalue(), sr)

    def unload(self) -> None:
        pass
