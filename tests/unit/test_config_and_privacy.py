import pytest
from echopersona.backends.chat_backend import HostedOpenAICompatibleChatBackend, build_chat_backend
from echopersona.config import Settings
from echopersona.privacy import data_flow_inventory, redact_secrets, require_cloud_opt_in, sanitize_diagnostic_error


def test_settings_defaults_are_local_and_ephemeral(monkeypatch):
    for var in (
        'APP_MODE', 'ALLOW_CLOUD_ASR', 'ALLOW_CLOUD_CHAT', 'ALLOW_CLOUD_TTS',
        'ALLOW_CLOUD_LLM', 'SAVE_CONVERSATION_HISTORY', 'SAVE_MEMORY_PERSISTENTLY',
        'CHAT_BACKEND', 'CHAT_BASE_URL', 'ASR_BACKEND',
    ):
        monkeypatch.delenv(var, raising=False)
    s = Settings.from_env()
    assert s.mode == 'demo'
    assert s.allow_cloud_asr is False
    assert s.allow_cloud_chat is False
    assert s.allow_cloud_tts is False
    assert s.save_conversation_history is False
    assert s.save_memory_persistently is False
    assert s.chat_backend == 'fallback'


def test_legacy_allow_cloud_llm_rejected_without_explicit_chat_opt_in(monkeypatch):
    monkeypatch.setenv('ALLOW_CLOUD_LLM', 'true')
    monkeypatch.delenv('ALLOW_CLOUD_CHAT', raising=False)
    with pytest.raises(ValueError, match='ALLOW_CLOUD_CHAT'):
        Settings.from_env()


def test_remote_chat_url_blocked_when_cloud_opt_in_false(monkeypatch):
    monkeypatch.setenv('ALLOW_CLOUD_CHAT', 'false')
    monkeypatch.setenv('CHAT_BASE_URL', 'https://api.example.com/v1')
    with pytest.raises(ValueError, match='non-localhost'):
        Settings.from_env()


def test_hosted_chat_blocked_by_cloud_opt_out(monkeypatch):
    monkeypatch.setenv('ALLOW_CLOUD_CHAT', 'false')
    monkeypatch.setenv('CHAT_BACKEND', 'hosted_openai')
    monkeypatch.setenv('CHAT_BASE_URL', 'http://127.0.0.1:8080/v1')
    s = Settings.from_env()
    with pytest.raises(PermissionError, match='ALLOW_CLOUD_CHAT'):
        build_chat_backend(s)
    backend = HostedOpenAICompatibleChatBackend(s)
    with pytest.raises(PermissionError):
        backend.load()


def test_require_cloud_opt_in_per_stage():
    s = Settings()
    for stage in ('asr', 'chat', 'tts'):
        with pytest.raises(PermissionError):
            require_cloud_opt_in(s, stage)


def test_redaction_strips_secrets_and_local_paths():
    raw = 'Authorization: Bearer sk-abc1234567890xyz failed at C:\\Users\\Private\\secret.wav with api_key=mysecret99'
    cleaned = redact_secrets(raw)
    assert 'sk-abc1234567890xyz' not in cleaned
    assert 'mysecret99' not in cleaned
    assert 'C:\\Users\\Private' not in cleaned
    assert '[REDACTED]' in cleaned
    assert '[LOCAL_PATH]' in cleaned

    err = sanitize_diagnostic_error(RuntimeError('token=hf_1234567890abcdef at /home/alice/notes.txt'))
    assert 'hf_1234567890abcdef' not in err
    assert '/home/alice' not in err


def test_safe_diagnostics_and_data_flow_inventory():
    s = Settings()
    diag = s.safe_diagnostics()
    assert 'api_key' not in str(diag).lower()
    assert 'data_dir' not in diag
    rows = data_flow_inventory(s)
    assert any(r['category'] == 'Microphone recordings' for r in rows)
    assert all('None' in r['cloud_transfer'] or 'Model downloads' in r['cloud_transfer'] for r in rows)
