"""ASR backend protocol."""
from __future__ import annotations

from typing import Protocol

from ..models import TranscriptionRequest, TranscriptionResult


class ASRBackend(Protocol):
    name: str
    is_cloud: bool

    def health_check(self) -> str: ...
    def load(self) -> None: ...
    def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult: ...
    def unload(self) -> None: ...
