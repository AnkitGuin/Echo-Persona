"""Local reviewed persona and structured memory persistence with atomic versioned JSON."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from ..models import (
    AI_SIMULATION_DISCLOSURE,
    APPROVAL_STATUSES,
    MEMORY_SCOPES,
    MemoryItem,
    PersonaProfile,
    SCHEMA_VERSION,
    now,
    uid,
    validate_identifier,
)


class PersonaStore:
    def __init__(self, data_dir: str | Path, *, max_memory_items: int = 50) -> None:
        self.root = Path(data_dir).expanduser().resolve() / 'personas'
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_memory_items = max(1, int(max_memory_items))

    def _file_path(self, persona_id: str) -> Path:
        validate_identifier(persona_id, 'persona_id')
        path = self.root / f'{persona_id}.json'
        if path.is_symlink() or not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError('Persona path escapes local data directory.')
        return path

    @staticmethod
    def _atomic_json(path: Path, data: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix='.persona-', dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @staticmethod
    def _migrate(raw: dict[str, Any]) -> dict[str, Any]:
        version = int(raw.get('schema_version', 1))
        if version > SCHEMA_VERSION:
            raise ValueError(f'Unsupported persona schema version {version}.')
        raw.setdefault('schema_version', SCHEMA_VERSION)
        raw.setdefault('simulation_disclosure', AI_SIMULATION_DISCLOSURE)
        raw.setdefault('communication_preferences', {})
        raw.setdefault('facts', [])
        return raw

    def create(
        self,
        display_name: str,
        *,
        voice_profile_id: str | None = None,
        communication_preferences: dict[str, str] | None = None,
        simulation_disclosure: str = AI_SIMULATION_DISCLOSURE,
    ) -> PersonaProfile:
        allowed_pref_keys = {'language', 'sentence_length', 'formality', 'tone', 'greetings', 'punctuation', 'notes'}
        clean_prefs = {
            k: str(v)[:140]
            for k, v in (communication_preferences or {}).items()
            if k in allowed_pref_keys
        }
        persona = PersonaProfile(
            persona_id=uid(),
            display_name=display_name,
            voice_profile_id=voice_profile_id,
            simulation_disclosure=simulation_disclosure or AI_SIMULATION_DISCLOSURE,
            communication_preferences=clean_prefs,
            facts=[],
        )
        self._atomic_json(self._file_path(persona.persona_id), persona.to_dict())
        return persona

    def load(self, persona_id: str) -> PersonaProfile:
        path = self._file_path(persona_id)
        try:
            with path.open(encoding='utf-8') as f:
                raw = json.load(f)
        except (OSError, ValueError) as exc:
            raise ValueError('Persona profile is missing or its metadata is corrupted.') from exc
        if not isinstance(raw, dict) or raw.get('persona_id') != persona_id:
            raise ValueError('Persona metadata is invalid.')
        migrated = self._migrate(raw)
        try:
            return PersonaProfile.from_dict(migrated)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('Persona metadata failed schema validation.') from exc

    def list_personas(self) -> list[PersonaProfile]:
        result: list[PersonaProfile] = []
        for entry in self.root.iterdir():
            if entry.is_file() and not entry.is_symlink() and entry.suffix == '.json':
                pid = entry.stem
                try:
                    result.append(self.load(pid))
                except ValueError:
                    continue
        return sorted(result, key=lambda p: p.updated_at, reverse=True)

    def save(self, persona: PersonaProfile) -> PersonaProfile:
        if len(persona.facts) > self.max_memory_items:
            raise ValueError(
                f'Persona memory limit reached ({self.max_memory_items} items). '
                'Delete older items before adding new ones.'
            )
        persona.updated_at = now()
        self._atomic_json(self._file_path(persona.persona_id), persona.to_dict())
        return persona

    def update(
        self,
        persona_id: str,
        *,
        display_name: str | None = None,
        voice_profile_id: str | None = ...,
        communication_preferences: dict[str, str] | None = None,
        simulation_disclosure: str | None = None,
    ) -> PersonaProfile:
        persona = self.load(persona_id)
        if display_name is not None:
            persona.display_name = str(display_name).strip()[:80] or persona.display_name
        if voice_profile_id is not ...:
            if voice_profile_id is not None:
                validate_identifier(voice_profile_id, 'voice_profile_id')
            persona.voice_profile_id = voice_profile_id
        if communication_preferences is not None:
            allowed_pref_keys = {'language', 'sentence_length', 'formality', 'tone', 'greetings', 'punctuation', 'notes'}
            persona.communication_preferences = {
                k: str(v)[:140] for k, v in communication_preferences.items() if k in allowed_pref_keys
            }
        if simulation_disclosure is not None and simulation_disclosure.strip():
            persona.simulation_disclosure = simulation_disclosure.strip()[:300]
        return self.save(persona)

    def add_fact(
        self,
        persona_id: str,
        content: str,
        *,
        subject_scope: str = 'shared_context',
        source: str = 'manual_entry',
        approval_status: str = 'pending',
        session_id: str | None = None,
    ) -> MemoryItem:
        persona = self.load(persona_id)
        if len(persona.facts) >= self.max_memory_items:
            raise ValueError(
                f'Persona memory limit reached ({self.max_memory_items} items). '
                'Delete an existing fact before adding another.'
            )
        item = MemoryItem(
            content=content.strip(),
            subject_scope=subject_scope,
            source=source,
            approval_status=approval_status,
            persona_id=persona_id,
            session_id=session_id,
        )
        persona.facts.append(item)
        self.save(persona)
        return item

    def set_fact_approval(self, persona_id: str, memory_id: str, approval_status: str) -> PersonaProfile:
        if approval_status not in APPROVAL_STATUSES:
            raise ValueError(f'Unsupported approval status: {approval_status}')
        persona = self.load(persona_id)
        for item in persona.facts:
            if item.memory_id == memory_id:
                item.approval_status = approval_status
                item.updated_at = now()
                return self.save(persona)
        raise ValueError('Memory item not found in persona.')

    def update_fact(
        self,
        persona_id: str,
        memory_id: str,
        *,
        content: str | None = None,
        subject_scope: str | None = None,
    ) -> PersonaProfile:
        persona = self.load(persona_id)
        for item in persona.facts:
            if item.memory_id == memory_id:
                if content is not None:
                    cleaned = content.strip()
                    if not cleaned or len(cleaned) > 400:
                        raise ValueError('Fact content must be 1–400 characters.')
                    item.content = cleaned
                if subject_scope is not None:
                    if subject_scope not in MEMORY_SCOPES:
                        raise ValueError(f'Unsupported memory scope: {subject_scope}')
                    item.subject_scope = subject_scope
                item.updated_at = now()
                return self.save(persona)
        raise ValueError('Memory item not found in persona.')

    def delete_fact(self, persona_id: str, memory_id: str) -> bool:
        persona = self.load(persona_id)
        before = len(persona.facts)
        persona.facts = [item for item in persona.facts if item.memory_id != memory_id]
        if len(persona.facts) == before:
            return False
        self.save(persona)
        return True

    def unlink_voice_profile(self, voice_profile_id: str) -> list[str]:
        """Gracefully clear voice_profile_id on personas when a voice profile is deleted."""
        validate_identifier(voice_profile_id, 'voice_profile_id')
        affected: list[str] = []
        for persona in self.list_personas():
            if persona.voice_profile_id == voice_profile_id:
                persona.voice_profile_id = None
                self.save(persona)
                affected.append(persona.persona_id)
        return affected

    def delete(self, persona_id: str) -> bool:
        path = self._file_path(persona_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    def delete_all(self) -> None:
        for entry in self.root.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)
