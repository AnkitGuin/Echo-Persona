"""TTS backend protocol and capability declaration."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..models import SynthesisRequest


@dataclass(frozen=True)
class TTSCapabilities:
    supported_controls: tuple[str, ...] = ()
    categorical_emotion_control: bool = False
    supports_reference_switching: bool = True
    notes: list[str] = field(default_factory=list)


@dataclass
class BackendOutput:
    wav_bytes: bytes
    sample_rate: int


class TTSBackend(Protocol):
    name: str

    def health_check(self) -> str: ...
    def load(self) -> None: ...
    def synthesize(self, request: SynthesisRequest) -> BackendOutput: ...
    def unload(self) -> None: ...
