"""Privacy, redaction, cloud opt-in guards, and data-flow inventory."""
from __future__ import annotations

import re
from typing import Any

from .config import Settings

_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;\"']+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[:=]\s*)[^\s,;\"']+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{12,}\b"),
)

_PATH_PATTERNS = (
    re.compile(r"(?i)[a-z]:\\(?:[^\\\s\"'<>|]+\\)+[^\\\s\"'<>|]*"),
    re.compile(r"/(?:Users|home|var|tmp|opt|etc)/[^\s\"'<>|]+"),
)


def redact_secrets(text: str, *, redact_paths: bool = True) -> str:
    """Remove credentials, bearer headers, and optionally local filesystem paths."""
    if not isinstance(text, str):
        return ""
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(lambda m: (m.group(1) + "[REDACTED]") if m.lastindex else "[REDACTED]", cleaned)
    if redact_paths:
        for pattern in _PATH_PATTERNS:
            cleaned = pattern.sub("[LOCAL_PATH]", cleaned)
    return cleaned


def sanitize_diagnostic_error(exc: Exception, fallback_message: str = "Operation failed.") -> str:
    """Return a user-safe error string without secrets, raw transcripts, or private paths."""
    raw = str(exc).strip()
    if not raw:
        return fallback_message
    sanitized = redact_secrets(raw, redact_paths=True)
    if len(sanitized) > 260:
        sanitized = sanitized[:257].rstrip() + "..."
    return sanitized


def require_cloud_opt_in(settings: Settings, stage: str) -> None:
    """Enforce explicit per-stage cloud opt-in before any hosted inference transfer."""
    stage_key = stage.strip().lower()
    mapping = {
        "asr": getattr(settings, "allow_cloud_asr", False),
        "chat": getattr(settings, "allow_cloud_chat", False),
        "tts": getattr(settings, "allow_cloud_tts", False),
    }
    if stage_key not in mapping:
        raise ValueError(f"Unknown inference stage for cloud opt-in check: {stage!r}")
    if not mapping[stage_key]:
        env_var = f"ALLOW_CLOUD_{stage_key.upper()}"
        raise PermissionError(
            f"Hosted {stage_key.upper()} inference is disabled by default. "
            f"Set {env_var}=true and confirm privacy terms to opt in."
        )


def data_flow_inventory(settings: Settings) -> list[dict[str, Any]]:
    """Structured data-flow and default-retention inventory for UI disclosure."""
    return [
        {
            "category": "Microphone recordings",
            "storage": "Temporary in-memory buffer / deleted temporary file",
            "default_retention": "Discarded immediately after transcription (success, failure, or cancellation)",
            "cloud_transfer": "Allowed only if ALLOW_CLOUD_ASR=true" if getattr(settings, "allow_cloud_asr", False) else "None (local only)",
        },
        {
            "category": "Voice reference recordings",
            "storage": "DATA_DIR/profiles/<profile_id>/references/*.wav",
            "default_retention": "Stored locally until explicitly deleted",
            "cloud_transfer": "None (used locally for reference-conditioned TTS)",
        },
        {
            "category": "Conversation transcript & recent state",
            "storage": "In-memory session state by default; optional DATA_DIR/conversations/ only with config + explicit session consent",
            "default_retention": "Session-only by default (cleared on New Conversation or browser reload)",
            "cloud_transfer": "Allowed only if ALLOW_CLOUD_CHAT=true" if getattr(settings, "allow_cloud_chat", False) else "None (local only)",
        },
        {
            "category": "Persona preferences & approved facts",
            "storage": "DATA_DIR/personas/<persona_id>.json",
            "default_retention": "Stored locally only after explicit user approval; editable and deletable",
            "cloud_transfer": "Included in chat prompt only when hosted chat is explicitly enabled" if getattr(settings, "allow_cloud_chat", False) else "None (local only)",
        },
        {
            "category": "Generated synthetic speech audio",
            "storage": "Bounded in-memory session cache only",
            "default_retention": "Session-only (not persisted to disk unless user clicks Download)",
            "cloud_transfer": "Allowed only if ALLOW_CLOUD_TTS=true" if getattr(settings, "allow_cloud_tts", False) else "None (local only)",
        },
        {
            "category": "Listening & conversation ratings",
            "storage": "In-memory session state only",
            "default_retention": "Session-only unless explicitly exported as CSV by the user",
            "cloud_transfer": "None",
        },
        {
            "category": "Model weights & caches",
            "storage": "Local Hugging Face / PyTorch / Ollama cache directories outside Git",
            "default_retention": "Managed by local model runtime cache",
            "cloud_transfer": "Model downloads fetch public weights only; private user inputs are not sent during download",
        },
        {
            "category": "Diagnostics & logs",
            "storage": "Standard error / UI diagnostics expander",
            "default_retention": "Ephemeral; transcripts, audio, approved facts, secrets, and paths are redacted",
            "cloud_transfer": "None",
        },
    ]
