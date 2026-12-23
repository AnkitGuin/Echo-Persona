"""Conversation / chat backend protocol."""
from __future__ import annotations

from typing import Protocol

from ..models import ConversationReply, ConversationRequest


class ChatBackend(Protocol):
    name: str
    model_id: str
    is_cloud: bool

    def health_check(self) -> str: ...
    def load(self) -> None: ...
    def generate_reply(self, request: ConversationRequest) -> ConversationReply: ...
    def unload(self) -> None: ...
