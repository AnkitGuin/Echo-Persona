"""Typed, privacy-preserving local application configuration."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

_VALID_MODES = {'demo', 'live_local', 'test'}
_VALID_DEVICES = {'auto', 'cuda', 'cpu', 'mps'}
_VALID_TTS_BACKENDS = {'chatterbox', 'fake'}
_VALID_ASR_BACKENDS = {'local_whisper', 'fake', 'none'}
_VALID_CHAT_BACKENDS = {'fallback', 'ollama', 'transformers', 'hosted_openai', 'fake'}
_VALID_LOG_LEVELS = {'DEBUG', 'INFO', 'WARNING', 'ERROR'}


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in {'true', '1', 'yes', 'on'}:
        return True
    if lowered in {'false', '0', 'no', 'off', ''}:
        return False
    raise ValueError(f'{name} must be true or false.')


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    val = default if raw is None or not raw.strip() else int(raw)
    if val < minimum:
        raise ValueError(f'{name} must be >= {minimum}.')
    return val


def _env_float(name: str, default: float, *, minimum: float = 0.01) -> float:
    raw = os.getenv(name)
    val = default if raw is None or not raw.strip() else float(raw)
    if val < minimum:
        raise ValueError(f'{name} must be >= {minimum}.')
    return val


def _validate_base_url(url: str, *, allow_remote: bool) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        raise ValueError('CHAT_BASE_URL must be a valid http(s) URL.')
    host = (parsed.hostname or '').lower()
    if not allow_remote and host not in {'127.0.0.1', 'localhost', '::1'}:
        raise ValueError(
            'CHAT_BASE_URL points to a non-localhost host while ALLOW_CLOUD_CHAT is false.'
        )
    return url.rstrip('/')


@dataclass(frozen=True)
class Settings:
    app_name: str = 'EchoPersona'
    mode: str = 'demo'
    data_dir: Path = Path('./data')
    device: str = 'auto'
    tts_backend: str = 'chatterbox'
    tts_timeout_seconds: int = 60
    max_upload_mb: int = 25
    max_reference_seconds: int = 30
    max_text_chars: int = 1500

    # ASR settings
    asr_backend: str = 'local_whisper'
    asr_model: str = 'base.en'
    asr_device: str = 'auto'
    asr_language: str = 'en'
    asr_timeout_seconds: int = 30
    max_recording_mb: int = 15
    max_recording_seconds: int = 60
    min_recording_seconds: float = 0.4

    # Conversation / chat settings
    chat_backend: str = 'fallback'
    chat_model: str = 'llama3.2:3b'
    chat_device: str = 'auto'
    chat_base_url: str = 'http://127.0.0.1:11434'
    chat_timeout_seconds: int = 45
    chat_max_context_tokens: int = 2048
    chat_max_reply_chars: int = 600
    chat_max_history_turns: int = 12

    # Explicit per-stage cloud transfer opt-ins (all disabled by default)
    allow_cloud_asr: bool = False
    allow_cloud_chat: bool = False
    allow_cloud_tts: bool = False

    # Optional local persistence (disabled by default)
    save_history: bool = False
    save_conversation_history: bool = False
    save_memory_persistently: bool = False
    max_saved_sessions: int = 25
    max_saved_messages_per_session: int = 200
    max_memory_items_per_persona: int = 50
    max_session_audio_buffers: int = 8

    log_level: str = 'INFO'

    @classmethod
    def from_env(cls) -> 'Settings':
        mode = os.getenv('APP_MODE', 'demo').strip().lower()
        if mode not in _VALID_MODES:
            raise ValueError('APP_MODE must be demo, live_local, or test')

        device = os.getenv('TTS_DEVICE', 'auto').strip().lower()
        if device not in _VALID_DEVICES:
            raise ValueError('TTS_DEVICE must be auto, cuda, cpu, or mps')

        tts_backend = os.getenv('TTS_BACKEND', 'chatterbox').strip().lower()
        if tts_backend not in _VALID_TTS_BACKENDS:
            raise ValueError('TTS_BACKEND must be chatterbox or fake')

        asr_backend = os.getenv('ASR_BACKEND', 'local_whisper').strip().lower()
        if asr_backend not in _VALID_ASR_BACKENDS:
            raise ValueError('ASR_BACKEND must be local_whisper, fake, or none')

        asr_device = os.getenv('ASR_DEVICE', 'auto').strip().lower()
        if asr_device not in _VALID_DEVICES:
            raise ValueError('ASR_DEVICE must be auto, cuda, cpu, or mps')

        asr_language = os.getenv('ASR_LANGUAGE', 'en').strip().lower()
        if asr_language != 'en':
            raise ValueError('ASR_LANGUAGE currently supports English ("en") only.')

        chat_backend = os.getenv('CHAT_BACKEND', 'fallback').strip().lower()
        if chat_backend not in _VALID_CHAT_BACKENDS:
            raise ValueError('CHAT_BACKEND must be fallback, ollama, transformers, hosted_openai, or fake')

        chat_device = os.getenv('CHAT_DEVICE', 'auto').strip().lower()
        if chat_device not in _VALID_DEVICES:
            raise ValueError('CHAT_DEVICE must be auto, cuda, cpu, or mps')

        log_level = os.getenv('LOG_LEVEL', 'INFO').strip().upper()
        if log_level not in _VALID_LOG_LEVELS:
            raise ValueError('LOG_LEVEL must be DEBUG, INFO, WARNING, or ERROR')

        max_upload_mb = _env_int('MAX_UPLOAD_MB', 25, minimum=1)
        max_reference_seconds = _env_int('MAX_REFERENCE_SECONDS', 30, minimum=1)
        max_text_chars = _env_int('MAX_TEXT_CHARS', 1500, minimum=1)
        tts_timeout_seconds = _env_int('TTS_TIMEOUT_SECONDS', 60, minimum=1)

        asr_timeout_seconds = _env_int('ASR_TIMEOUT_SECONDS', 30, minimum=1)
        max_recording_mb = _env_int('MAX_RECORDING_MB', 15, minimum=1)
        max_recording_seconds = _env_int('MAX_RECORDING_SECONDS', 60, minimum=2)
        min_recording_seconds = _env_float('MIN_RECORDING_SECONDS', 0.4, minimum=0.1)
        if min_recording_seconds >= max_recording_seconds:
            raise ValueError('MIN_RECORDING_SECONDS must be smaller than MAX_RECORDING_SECONDS.')

        chat_timeout_seconds = _env_int('CHAT_TIMEOUT_SECONDS', 45, minimum=1)
        chat_max_context_tokens = _env_int('CHAT_MAX_CONTEXT_TOKENS', 2048, minimum=256)
        chat_max_reply_chars = _env_int('CHAT_MAX_REPLY_CHARS', 600, minimum=80)
        chat_max_history_turns = _env_int('CHAT_MAX_HISTORY_TURNS', 12, minimum=1)

        allow_cloud_asr = _env_bool('ALLOW_CLOUD_ASR', False)
        allow_cloud_chat = _env_bool('ALLOW_CLOUD_CHAT', False)
        allow_cloud_tts = _env_bool('ALLOW_CLOUD_TTS', False)

        # Reject ambiguous legacy placeholder when set to true without explicit opt-in.
        if _env_bool('ALLOW_CLOUD_LLM', False) and not allow_cloud_chat:
            raise ValueError(
                'Legacy ALLOW_CLOUD_LLM=true is replaced by explicit per-stage opt-ins. '
                'Set ALLOW_CLOUD_CHAT=true if you intentionally want hosted chat inference.'
            )

        chat_base_url_default = (
            'https://api.openai.com/v1' if chat_backend == 'hosted_openai' else 'http://127.0.0.1:11434'
        )
        raw_base_url = os.getenv('CHAT_BASE_URL', chat_base_url_default).strip() or chat_base_url_default
        chat_base_url = _validate_base_url(raw_base_url, allow_remote=allow_cloud_chat)

        save_conversation_history = _env_bool('SAVE_CONVERSATION_HISTORY', False)
        save_memory_persistently = _env_bool('SAVE_MEMORY_PERSISTENTLY', False)

        max_saved_sessions = _env_int('MAX_SAVED_SESSIONS', 25, minimum=1)
        max_saved_messages_per_session = _env_int('MAX_SAVED_MESSAGES_PER_SESSION', 200, minimum=2)
        max_memory_items_per_persona = _env_int('MAX_MEMORY_ITEMS_PER_PERSONA', 50, minimum=1)
        max_session_audio_buffers = _env_int('MAX_SESSION_AUDIO_BUFFERS', 8, minimum=1)

        return cls(
            app_name=os.getenv('APP_NAME', 'EchoPersona'),
            mode=mode,
            data_dir=Path(os.getenv('DATA_DIR', './data')).expanduser().resolve(),
            device=device,
            tts_backend=tts_backend,
            tts_timeout_seconds=tts_timeout_seconds,
            max_upload_mb=max_upload_mb,
            max_reference_seconds=max_reference_seconds,
            max_text_chars=max_text_chars,
            asr_backend=asr_backend,
            asr_model=os.getenv('ASR_MODEL', 'base.en').strip() or 'base.en',
            asr_device=asr_device,
            asr_language=asr_language,
            asr_timeout_seconds=asr_timeout_seconds,
            max_recording_mb=max_recording_mb,
            max_recording_seconds=max_recording_seconds,
            min_recording_seconds=min_recording_seconds,
            chat_backend=chat_backend,
            chat_model=os.getenv('CHAT_MODEL', 'llama3.2:3b').strip() or 'llama3.2:3b',
            chat_device=chat_device,
            chat_base_url=chat_base_url,
            chat_timeout_seconds=chat_timeout_seconds,
            chat_max_context_tokens=chat_max_context_tokens,
            chat_max_reply_chars=chat_max_reply_chars,
            chat_max_history_turns=chat_max_history_turns,
            allow_cloud_asr=allow_cloud_asr,
            allow_cloud_chat=allow_cloud_chat,
            allow_cloud_tts=allow_cloud_tts,
            save_history=save_conversation_history,
            save_conversation_history=save_conversation_history,
            save_memory_persistently=save_memory_persistently,
            max_saved_sessions=max_saved_sessions,
            max_saved_messages_per_session=max_saved_messages_per_session,
            max_memory_items_per_persona=max_memory_items_per_persona,
            max_session_audio_buffers=max_session_audio_buffers,
            log_level=log_level,
        )

    def safe_diagnostics(self) -> dict[str, Any]:
        """Return non-sensitive settings for UI diagnostics (no API keys or full local paths)."""
        return {
            'app_name': self.app_name,
            'mode': self.mode,
            'tts_backend': self.tts_backend,
            'tts_device': self.device,
            'asr_backend': self.asr_backend,
            'asr_model': self.asr_model,
            'asr_device': self.asr_device,
            'chat_backend': self.chat_backend,
            'chat_model': self.chat_model,
            'chat_device': self.chat_device,
            'allow_cloud_asr': self.allow_cloud_asr,
            'allow_cloud_chat': self.allow_cloud_chat,
            'allow_cloud_tts': self.allow_cloud_tts,
            'save_conversation_history': self.save_conversation_history,
            'save_memory_persistently': self.save_memory_persistently,
            'max_recording_seconds': self.max_recording_seconds,
            'chat_max_reply_chars': self.chat_max_reply_chars,
            'chat_max_history_turns': self.chat_max_history_turns,
        }
