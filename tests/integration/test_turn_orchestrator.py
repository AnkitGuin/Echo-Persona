from io import BytesIO
import numpy as np
import pytest
import soundfile as sf

from echopersona.backends.chat_backend import RuleBasedFallbackChatBackend
from echopersona.backends.errors import BackendTimeoutError
from echopersona.backends.fake_asr import FakeASRBackend
from echopersona.backends.fake_backend import FakeBackend
from echopersona.backends.fake_chat import FakeChatBackend
from echopersona.config import Settings
from echopersona.models import CONSENT_PHRASE
from echopersona.services.conversation import ConversationService
from echopersona.services.orchestrator import TurnOrchestrator
from echopersona.services.transcription import TranscriptionService, confirm_transcript
from echopersona.storage.conversation_store import ConversationStore
from echopersona.storage.local_store import ProfileStore
from echopersona.storage.persona_store import PersonaStore


def _speech_wav(seconds: float = 1.0) -> bytes:
    sr = 16000
    t = np.arange(int(sr * seconds), dtype=np.float32) / sr
    buf = BytesIO()
    sf.write(buf, 0.1 * np.sin(2 * np.pi * 300 * t), sr, format='WAV', subtype='PCM_16')
    return buf.getvalue()


def test_full_voice_and_typed_multiturn_with_tone_shift_and_retry_idempotency(tmp_path, sample_check):
    settings = Settings(mode='test', data_dir=tmp_path, max_session_audio_buffers=3)
    profiles = ProfileStore(tmp_path)
    personas = PersonaStore(tmp_path)
    conv_store = ConversationStore(tmp_path, enabled=False)

    vp = profiles.create('My Voice', 'own_voice', CONSENT_PHRASE, sample_check.wav_bytes, sample_check)
    persona = personas.create('Study Buddy', voice_profile_id=vp['profile_id'])
    personas.add_fact(persona.persona_id, 'I am preparing my capstone robotics presentation.', approval_status='approved')
    persona = personas.load(persona.persona_id)

    asr = FakeASRBackend(responses=['We passed the capstone robotics milestone! Amazing news!'])
    chat_backend = RuleBasedFallbackChatBackend()
    tts = FakeBackend()

    orch = TurnOrchestrator(
        settings=settings,
        profile_store=profiles,
        conversation_service=ConversationService(chat_backend, settings),
        tts_backend=tts,
        transcription_service=TranscriptionService(asr, settings),
        conversation_store=conv_store,
        persona=persona,
        profile_id=vp['profile_id'],
    )

    # Voice turn 1 (celebration)
    tr = orch.submit_voice_recording(_speech_wav(), 'turn1.wav')
    assert tr.status == 'ok'
    assert orch.turn_state == 'awaiting_confirmation'
    confirmed, src = confirm_transcript(tr.text, tr.text)
    r1 = orch.run_turn(confirmed, request_id='req-1', input_source=src, raw_transcript=tr.text, mode='test')
    assert r1.state == 'ready'
    assert r1.audio_status == 'test_fixture'
    assert r1.delivery_plan.desired_delivery in {'excited', 'happy'}
    assert tts.call_count == 1

    # Duplicate submit with same request_id must be idempotent
    r1_dup = orch.run_turn(confirmed, request_id='req-1', input_source=src, mode='test')
    assert r1_dup.turn_id == r1.turn_id
    assert len(orch.session.messages) == 2

    # Typed turn 2 (joyful -> motivating shift!)
    r2 = orch.run_turn(
        'Enough celebrating; I am ready to work hard and make this happen.',
        request_id='req-2',
        mode='test',
    )
    assert r2.delivery_plan.desired_delivery == 'motivating'
    assert r2.conversation_state.delivery_intent == 'motivation'
    assert 'capstone' in (r2.conversation_state.active_topic or '').lower()

    # 10 consecutive turns verifying bounded audio cache & diagnostics privacy
    for idx in range(10):
        res = orch.run_turn(f'Follow-up step {idx + 1} for our robotics presentation plan.', mode='test')
        assert res.state == 'ready'
        diag_str = str(res.diagnostic_metadata())
        assert f'Follow-up step {idx + 1}' not in diag_str  # no raw private user text in diagnostics

    # Audio buffer cache stays bounded to max_session_audio_buffers=3
    assert len(orch._audio_cache) == 3

    # Retry audio reuses exact spoken text without adding duplicate assistant turns
    msg_count_before = len(orch.session.messages)
    tts_calls_before = tts.call_count
    retried = orch.retry_audio(r2.turn_id, mode='test')
    assert retried.turn_id == r2.turn_id
    assert len(orch.session.messages) == msg_count_before
    assert tts.call_count == tts_calls_before + 1


def test_partial_success_tts_failure_cancellation_and_profile_switch_isolation(tmp_path, sample_check):
    settings = Settings(mode='test', data_dir=tmp_path)
    profiles = ProfileStore(tmp_path)
    vp = profiles.create('Voice', 'own_voice', CONSENT_PHRASE, sample_check.wav_bytes, sample_check)

    failing_tts = FakeBackend(fail_with=RuntimeError('GPU OOM during synthesis'))
    chat = FakeChatBackend(responses=['Here is a helpful reply that must stay visible.', 'Second reply'])
    orch = TurnOrchestrator(
        settings=settings,
        profile_store=profiles,
        conversation_service=ConversationService(chat, settings),
        tts_backend=failing_tts,
        profile_id=vp['profile_id'],
    )

    # TTS fails, but reply text is preserved and recoverable via retry_audio!
    res = orch.run_turn('Can we plan my week?', mode='test')
    assert res.audio_status == 'failed'
    assert res.reply_displayed is True
    assert 'must stay visible' in res.assistant_message.content
    assert res.recoverable_errors

    # Fix TTS backend and retry audio WITHOUT calling chat again
    orch.tts_backend = FakeBackend()
    calls_before = chat.call_count
    retried = orch.retry_audio(res.turn_id, mode='test')
    assert retried.audio_status == 'test_fixture'
    assert chat.call_count == calls_before

    # Cancellation discards late output cleanly
    canceled = orch.run_turn('Please cancel this turn', mode='test', cancel_check=lambda: True)
    assert canceled.state == 'canceled'
    assert canceled.audio_status == 'canceled'

    # Switching profile/persona resets session cleanly so old context never leaks
    orch.switch_persona_or_profile(persona=None, profile_id=None)
    assert orch.session.messages == []
    assert orch.conversation_state is None


def test_chat_timeout_falls_back_cleanly_without_losing_turn(tmp_path, sample_check):
    settings = Settings(mode='demo', data_dir=tmp_path)
    profiles = ProfileStore(tmp_path)
    vp = profiles.create('Voice', 'own_voice', CONSENT_PHRASE, sample_check.wav_bytes, sample_check)
    timeout_chat = FakeChatBackend(fail_with=BackendTimeoutError('timed out'))

    orch = TurnOrchestrator(
        settings=settings,
        profile_store=profiles,
        conversation_service=ConversationService(timeout_chat, settings),
        tts_backend=FakeBackend(),
        profile_id=vp['profile_id'],
    )
    res = orch.run_turn('Are you there?', mode='demo')
    assert res.used_fallback is True
    assert res.audio_status == 'demo_disabled'
    assert res.assistant_message is not None and res.assistant_message.content
