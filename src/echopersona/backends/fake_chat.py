"""Deterministic fake chat adapter for automated orchestration and failure testing."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from time import perf_counter

from ..models import ConversationReply, ConversationRequest


class FakeChatBackend:
    name = 'Fake deterministic Chat (test fixture)'
    model_id = 'fake-chat-v1'
    is_cloud = False

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        responder: Callable[[ConversationRequest], str] | None = None,
        fail_with: Exception | None = None,
        fail_times: int = 0,
        transient_error: Exception | None = None,
    ) -> None:
        self._queue: deque[str] = deque(responses or [])
        self.responder = responder
        self.fail_with = fail_with
        self.fail_times = fail_times
        self.transient_error = transient_error
        self.call_count = 0
        self.requests: list[ConversationRequest] = []

    def health_check(self) -> str:
        return 'Fake chat test fixture ready.'

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def generate_reply(self, request: ConversationRequest) -> ConversationReply:
        start = perf_counter()
        self.call_count += 1
        self.requests.append(request)
        if self.fail_with is not None:
            raise self.fail_with
        if self.transient_error is not None and self.call_count <= self.fail_times:
            raise self.transient_error
        if self.responder is not None:
            text = self.responder(request)
        elif self._queue:
            text = self._queue.popleft()
        else:
            latest = request.messages[-1].content if request.messages else ''
            topic = request.conversation_state.active_topic if request.conversation_state else ''
            focus = topic or latest[:60]
            text = f'I hear you on {focus}. Let us take the next step together.'
        return ConversationReply(
            reply_text=text,
            spoken_text=text,
            finish_reason='stop',
            provider='fake_chat',
            model_id=self.model_id,
            elapsed_seconds=round(perf_counter() - start, 4),
        )
