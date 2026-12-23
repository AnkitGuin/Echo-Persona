"""Conversation-aware import parser and bounded approved-fact retrieval."""
from __future__ import annotations

import json
import re
from typing import Any

from ..models import IMPORTED_ROLES, MemoryItem
from .policy import sanitize_untrusted_text

_SENSITIVE_PATTERN = re.compile(
    r"(?:\b\d{3}-\d{2}-\d{4}\b|\b(?:\d[ -]*?){13,16}\b|"
    r"\b(?:password|passcode|pin number|ssn|social security|credit card|bank account|routing number)\b)",
    re.IGNORECASE,
)

_STOPWORDS = {
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'been', 'but', 'by', 'can', 'did',
    'do', 'for', 'from', 'had', 'has', 'have', 'he', 'her', 'his', 'i', 'if', 'in',
    'is', 'it', 'its', 'just', 'me', 'my', 'not', 'of', 'on', 'or', 'our', 'she',
    'so', 'that', 'the', 'their', 'them', 'there', 'they', 'this', 'to', 'us', 'was',
    'we', 'were', 'what', 'when', 'where', 'which', 'who', 'will', 'with', 'you', 'your',
}

_FACT_CUE = re.compile(
    r"\b(?:i love|i enjoy|i prefer|i like|my favorite|i work on|i am studying|"
    r"my goal is|i live in|we usually|remember that|i always)\b",
    re.IGNORECASE,
)


def _check_depth(obj: Any, max_depth: int, current: int = 0) -> None:
    if current > max_depth:
        raise ValueError(f'Imported JSON exceeds maximum nesting depth ({max_depth}).')
    if isinstance(obj, dict):
        for v in obj.values():
            _check_depth(v, max_depth, current + 1)
    elif isinstance(obj, list):
        for v in obj:
            _check_depth(v, max_depth, current + 1)


def parse_conversation_import(
    payload: str,
    *,
    max_bytes: int = 500_000,
    max_chars: int = 100_000,
    max_messages: int = 500,
    max_message_chars: int = 4000,
    max_depth: int = 8,
) -> list[dict[str, Any]]:
    """Parse a documented conversation JSON schema while isolating untrusted data.

    Supported schema:
        {"schema_version": 1, "source": "optional", "messages": [
            {"role": "user"|"assistant"|"system"|"other", "speaker": "optional",
             "content": "...", "timestamp": "optional", "source_id": "optional"}
        ]}
    or a bare JSON list of message objects.

    Any imported "system" role is demoted to "imported_system_data" so imported
    files can NEVER inject executable system instructions.
    """
    if not isinstance(payload, str) or not payload.strip():
        raise ValueError('Provide a non-empty JSON conversation export.')
    raw_bytes = payload.encode('utf-8')
    if len(raw_bytes) > max_bytes:
        raise ValueError(f'Imported conversation exceeds {max_bytes:,} byte limit.')
    if len(payload) > max_chars:
        raise ValueError(f'Imported conversation exceeds {max_chars:,} character limit.')
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError('Malformed JSON conversation import.') from exc

    _check_depth(parsed, max_depth)

    source_default = 'json_import'
    if isinstance(parsed, dict):
        version = parsed.get('schema_version', 1)
        if not isinstance(version, int) or version < 1 or version > 1:
            raise ValueError('Unsupported conversation import schema_version (expected 1).')
        source_default = sanitize_untrusted_text(str(parsed.get('source') or source_default), max_chars=80)
        messages = parsed.get('messages')
    else:
        messages = parsed

    if not isinstance(messages, list):
        raise ValueError('Import must be a list of messages or {"schema_version": 1, "messages": [...]}.')
    if len(messages) > max_messages:
        raise ValueError(f'Imported conversation exceeds {max_messages} message limit.')

    records: list[dict[str, Any]] = []
    for idx, item in enumerate(messages):
        if not isinstance(item, dict):
            raise ValueError(f'Message #{idx + 1} must be a JSON object.')
        role = item.get('role')
        content = item.get('content')
        if not isinstance(role, str) or role not in IMPORTED_ROLES:
            raise ValueError(f'Message #{idx + 1} has unsupported role.')
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f'Message #{idx + 1} requires non-empty string "content".')
        if len(content) > max_message_chars:
            raise ValueError(f'Message #{idx + 1} exceeds {max_message_chars} character limit.')

        # Crucial safety invariant: imported "system" strings are untrusted data, never system prompts.
        safe_role = 'imported_system_data' if role == 'system' else role
        speaker = sanitize_untrusted_text(str(item.get('speaker') or safe_role), max_chars=60)
        timestamp = sanitize_untrusted_text(str(item.get('timestamp') or ''), max_chars=60) or None
        source_id = sanitize_untrusted_text(str(item.get('source_id') or f'{source_default}#{idx + 1}'), max_chars=120)
        records.append(
            {
                'turn_index': idx,
                'role': safe_role,
                'speaker': speaker,
                'content': sanitize_untrusted_text(content, max_chars=max_message_chars),
                'timestamp': timestamp,
                'source_id': source_id,
                'is_untrusted_data': True,
            }
        )
    return records


def extract_candidate_facts(
    imported_messages: list[dict[str, Any]],
    *,
    persona_id: str = '',
    max_candidates: int = 12,
) -> tuple[list[MemoryItem], list[str]]:
    """Extract compact pending candidate facts for explicit user review and approval."""
    candidates: list[MemoryItem] = []
    warnings: list[str] = []
    seen_lower: set[str] = set()

    for msg in imported_messages:
        if msg.get('role') == 'imported_system_data':
            warnings.append('Skipped imported "system" role content; system strings are treated as untrusted data.')
            continue
        content = str(msg.get('content') or '')
        if _SENSITIVE_PATTERN.search(content):
            warnings.append('Skipped a message containing potentially sensitive credential/financial/ID information.')
            continue
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', content) if s.strip()]
        for sentence in sentences:
            if not _FACT_CUE.search(sentence):
                continue
            compact = sentence[:240].strip()
            key = compact.lower()
            if key in seen_lower:
                continue
            seen_lower.add(key)
            scope = 'user' if msg.get('role') == 'user' else 'represented_speaker'
            candidates.append(
                MemoryItem(
                    content=compact,
                    subject_scope=scope,
                    source=str(msg.get('source_id') or 'conversation_import'),
                    approval_status='pending',
                    persona_id=persona_id,
                )
            )
            if len(candidates) >= max_candidates:
                return candidates, sorted(set(warnings))

    return candidates, sorted(set(warnings))


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z0-9']{3,}", text.lower())
    return {w for w in words if w not in _STOPWORDS}


def detect_fact_contradictions(facts: list[MemoryItem]) -> list[str]:
    """Detect simple contradictory statements among approved facts (e.g., 'likes X' vs 'dislikes X')."""
    warnings: list[str] = []
    positive: dict[str, str] = {}
    negative: dict[str, str] = {}
    for item in facts:
        lower = item.content.lower()
        pos_match = re.search(r"\b(?:likes?|loves?|enjoys?|prefers?)\s+([a-z0-9 ]{2,30})", lower)
        neg_match = re.search(r"\b(?:dislikes?|hates?|does not like|doesn't like|never drinks?|avoids?)\s+([a-z0-9 ]{2,30})", lower)
        if pos_match:
            target = pos_match.group(1).strip().rstrip('.!?,;')
            positive[target] = item.memory_id
        if neg_match:
            target = neg_match.group(1).strip().rstrip('.!?,;')
            negative[target] = item.memory_id
    for target in set(positive) & set(negative):
        warnings.append(
            f'Approved persona notes contain potentially conflicting details about "{target}". '
            'Acknowledge uncertainty rather than guessing.'
        )
    return warnings


def select_relevant_facts(
    query: str,
    recent_messages: list[str],
    approved_facts: list[MemoryItem],
    *,
    max_facts: int = 5,
) -> tuple[list[MemoryItem], list[str]]:
    """Select only relevant explicitly approved facts using bounded lexical overlap."""
    only_approved = [f for f in approved_facts if f.approval_status == 'approved']
    if not only_approved:
        return [], []

    query_tokens = _tokens(query)
    context_tokens = _tokens(' '.join(recent_messages[-4:]))

    scored: list[tuple[float, int, MemoryItem]] = []
    for idx, fact in enumerate(only_approved):
        f_tokens = _tokens(fact.content)
        direct_overlap = len(query_tokens & f_tokens)
        context_overlap = len(context_tokens & f_tokens)
        score = direct_overlap * 2.0 + context_overlap * 0.5
        if score > 0:
            scored.append((score, -idx, fact))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected = [item[2] for item in scored[:max_facts]]
    contradictions = detect_fact_contradictions(selected or only_approved)
    return selected, contradictions
