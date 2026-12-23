"""Deterministic fake ASR adapter for automated tests and transparent previews."""
from __future__ import annotations

from collections import deque
from time import perf_counter

from ..models import TranscriptionRequest, TranscriptionResult


class FakeASRBackend:
    name = 'Fake deterministic ASR (test fixture)'
    is_cloud = False

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        default_text: str = 'Hello, I would like to talk through my plans for today.',
        fail_with: Exception | None = None,
        confidence: float | None = None,
    ) -> None:
        self._queue: deque[str] = deque(responses or [])
        self.default_text = default_text
        self.fail_with = fail_with
        self.confidence = confidence
        self.call_count = 0
        self.last_request: TranscriptionRequest | None = None

    def health_check(self) -> str:
        return 'Fake ASR test fixture ready (does not perform real speech recognition).'

    def load(self) -> None:
        pass

    def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        start = perf_counter()
        self.call_count += 1
        self.last_request = request
        if self.fail_with is not None:
            raise self.fail_with
        text = self._queue.popleft() if self._queue else self.default_text
        return TranscriptionResult(
            text=text,
            language=request.language,
            backend=self.name,
            elapsed_seconds=round(perf_counter() - start, 4),
            confidence=self.confidence,
            warnings=['Fake ASR fixture: transcript was not recognized from real human speech.'],
            status='ok' if text.strip() else 'empty',
            recording_id=request.recording_id,
        )

    def unload(self) -> None:
        pass
