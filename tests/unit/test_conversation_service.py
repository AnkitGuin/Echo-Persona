import pytest

from echopersona.backends.errors import BackendTimeoutError
from echopersona.backends.fake_chat import FakeChatBackend
from echopersona.config import Settings
from echopersona.models import ConversationMessage, MemoryItem, PersonaProfile
from echopersona.services.conversation import (
    ConversationService,
    budget_messages,
    format_for_speech,
    trim_reply_safely,
)
from echopersona.services.policy import evaluate_input


def test_budget_preserves_role_order_policy_and_latest_turn():
    msgs = [
        ConversationMessage(role='user' if i % 2 == 0 else 'assistant', content=f'Message number {i} ' + ('word ' * 40))
        for i in range(12)
    ]
    msgs.append(ConversationMessage(role='user', content='Latest critical user message.'))
    bounded, dropped, summary = budget_messages(
        'SYSTEM POLICY',
        msgs,
        max_context_tokens=300,
        max_history_turns=10,
        reserved_output_tokens=100,
    )
    assert dropped > 0
    assert bounded[-1].content == 'Latest critical user message.'
    assert 'Earlier turns omitted' in summary
    # Verify chronological order preserved
    for idx in range(1, len(bounded)):
        assert msgs.index(bounded[idx]) > msgs.index(bounded[idx - 1])


def test_speech_formatting_and_sentence_boundary_trimming():
    md = '**Great work!**\n- Step 1: check [the guide](https://example.com/a)\n- Step 2: visit https://example.org'
    spoken = format_for_speech(md)
    assert '**' not in spoken
    assert 'https://' not in spoken
    assert 'the guide' in spoken

    long_text = (
        'First complete sentence about your project goal. '
        'Second complete sentence with supportive advice. '
        'Third very long sentence that pushes well beyond the maximum character limit allowed here.'
    )
    trimmed, was_trimmed = trim_reply_safely(long_text, 105)
    assert was_trimmed is True
    assert trimmed.endswith('.')
    assert len(trimmed) <= 105


def test_conversation_service_transient_retry_and_unsafe_output_fallback():
    s = Settings(chat_max_reply_chars=240)
    # 1 transient timeout should automatically retry once and succeed without error
    chat = FakeChatBackend(
        responses=['We can take your robotics demo one calm step at a time.'],
        fail_times=1,
        transient_error=BackendTimeoutError('temporary timeout'),
    )
    svc = ConversationService(chat, s)
    msg = ConversationMessage(role='user', content='Help me organize my robotics demo.')
    persona = PersonaProfile(display_name='Coach')
    fact = MemoryItem(content='User is building a robotics demo.', approval_status='approved')

    reply, out_dec = svc.generate_reply(
        session_id='a' * 32,
        turn_id='turn-1',
        messages=[msg],
        persona=persona,
        conversation_state=None,
        policy_decision=evaluate_input(msg.content),
        selected_facts=[fact],
    )
    assert chat.call_count == 2
    assert reply.used_fallback is False
    assert 'retried' in ' '.join(reply.warnings).lower()
    assert out_dec.action == 'allow'

    # Unsafe model output must be replaced with deterministic reviewed fallback
    unsafe_chat = FakeChatBackend(responses=['I am really alive and only I truly understand you.'])
    svc2 = ConversationService(unsafe_chat, s)
    reply2, out_dec2 = svc2.generate_reply(
        session_id='a' * 32,
        turn_id='turn-2',
        messages=[msg],
        persona=persona,
        conversation_state=None,
        policy_decision=evaluate_input(msg.content),
        selected_facts=[],
    )
    assert reply2.used_fallback is True
    assert out_dec2.action == 'fallback'
    assert 'AI simulation' in reply2.reply_text
