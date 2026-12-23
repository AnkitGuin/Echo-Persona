"""Optional, explicitly consented local conversation history storage.

Disabled by default. Saving a session requires BOTH application configuration
opt-in (`enabled=True`) AND per-session user consent (`save_history_consent=True`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from ..models import ConversationSession, SCHEMA_VERSION, now, validate_identifier


class ConversationStore:
    def __init__(
        self,
        data_dir: str | Path,
        *,
        enabled: bool = False,
        max_saved_sessions: int = 25,
        max_messages_per_session: int = 200,
    ) -> None:
        self.root = Path(data_dir).expanduser().resolve() / 'conversations'
        self.enabled = bool(enabled)
        self.max_saved_sessions = max(1, int(max_saved_sessions))
        self.max_messages_per_session = max(2, int(max_messages_per_session))
        if self.enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _file_path(self, session_id: str) -> Path:
        validate_identifier(session_id, 'session_id')
        path = self.root / f'{session_id}.json'
        if path.is_symlink() or not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError('Conversation path escapes local data directory.')
        return path

    @staticmethod
    def _atomic_json(path: Path, data: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix='.session-', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def save_session(self, session: ConversationSession) -> Path:
        if not self.enabled:
            raise PermissionError(
                'Persistent conversation storage is disabled (SAVE_CONVERSATION_HISTORY=false).'
            )
        if not session.save_history_consent:
            raise PermissionError(
                'Explicit per-session save-history consent is required before saving conversation history.'
            )
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._file_path(session.session_id)
        existing_files = [
            f for f in self.root.iterdir() if f.is_file() and not f.is_symlink() and f.suffix == '.json'
        ]
        if not path.exists() and len(existing_files) >= self.max_saved_sessions:
            raise ValueError(
                f'Saved conversation limit reached ({self.max_saved_sessions} sessions). '
                'Delete an older session before saving a new one.'
            )
        bounded_messages = session.messages[-self.max_messages_per_session:]
        to_save = ConversationSession(
            session_id=session.session_id,
            persona_id=session.persona_id,
            profile_id=session.profile_id,
            messages=bounded_messages,
            lifecycle_state=session.lifecycle_state,
            save_history_consent=True,
            created_at=session.created_at,
            updated_at=now(),
            schema_version=SCHEMA_VERSION,
        )
        self._atomic_json(path, to_save.to_dict())
        return path

    def load_session(self, session_id: str) -> ConversationSession:
        if not self.root.exists():
            raise ValueError('Saved conversation session not found.')
        path = self._file_path(session_id)
        try:
            with path.open(encoding='utf-8') as f:
                raw = json.load(f)
        except (OSError, ValueError) as exc:
            raise ValueError('Conversation session is missing or corrupted.') from exc
        if not isinstance(raw, dict) or raw.get('session_id') != session_id:
            raise ValueError('Conversation session metadata is invalid.')
        version = int(raw.get('schema_version', 1))
        if version > SCHEMA_VERSION:
            raise ValueError(f'Unsupported conversation schema version {version}.')
        return ConversationSession.from_dict(raw)

    def list_sessions(self, *, persona_id: str | None = None) -> list[ConversationSession]:
        if not self.root.exists():
            return []
        if persona_id is not None:
            validate_identifier(persona_id, 'persona_id')
        sessions: list[ConversationSession] = []
        for entry in self.root.iterdir():
            if entry.is_file() and not entry.is_symlink() and entry.suffix == '.json':
                try:
                    sess = self.load_session(entry.stem)
                except ValueError:
                    continue
                if persona_id is not None and sess.persona_id != persona_id:
                    continue
                sessions.append(sess)
        return sorted(sessions, key=lambda s: s.updated_at, reverse=True)

    def export_session_json(self, session_id: str) -> bytes:
        session = self.load_session(session_id)
        return json.dumps(session.to_dict(), ensure_ascii=False, indent=2).encode('utf-8')

    def delete_session(self, session_id: str) -> bool:
        if not self.root.exists():
            return False
        path = self._file_path(session_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def delete_for_persona(self, persona_id: str) -> int:
        validate_identifier(persona_id, 'persona_id')
        deleted = 0
        for sess in self.list_sessions(persona_id=persona_id):
            if self.delete_session(sess.session_id):
                deleted += 1
        return deleted

    def delete_all(self) -> None:
        if not self.root.exists():
            return
        for entry in self.root.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)
