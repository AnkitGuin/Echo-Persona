from echopersona.backends.chatterbox_backend import ChatterboxBackend
from echopersona.models import ConversationMessage, PolicyDecision
from echopersona.services.conversation_state import update_conversation_state
from echopersona.services.emotion import plan_conversational_delivery
from echopersona.services.policy import evaluate_input


def test_joyful_to_motivating_transition_preserves_topic_and_shifts_immediately():
    m1 = ConversationMessage(role='user', content='We won the robotics showcase! Amazing news!')
    s1 = update_conversation_state(None, m1.content, [m1], 'turn-1')
    assert s1.delivery_intent == 'celebration'
    assert s1.provisional_delivery in {'excited', 'happy'}
    assert 'robotics' in s1.active_topic.lower()

    a1 = ConversationMessage(role='assistant', content='That is wonderful news about the robotics showcase!')
    m2 = ConversationMessage(role='user', content='Enough celebrating; I am ready to work hard and make this happen.')
    s2 = update_conversation_state(s1, m2.content, [m1, a1, m2], 'turn-2')
    assert s2.delivery_intent == 'motivation'
    assert s2.provisional_delivery == 'motivating'
    assert 'robotics' in s2.active_topic.lower()  # retains shared context!

    dp = plan_conversational_delivery(
        user_text=m2.content,
        assistant_reply='Let us focus on the robotics showcase next milestone and pick one concrete first step.',
        conversation_state=s2,
        policy_decision=evaluate_input(m2.content),
        available_references=['neutral'],
        backend_capabilities=ChatterboxBackend().capabilities(),
        backend_name='Chatterbox',
        mode='live_local',
        previous_delivery=s1.provisional_delivery,
    )
    assert dp.desired_delivery == 'motivating'
    assert dp.selected_reference_label == 'neutral'
    assert dp.transition_type.startswith('shift:')
    assert any('neutral reference' in lim.lower() for lim in dp.capability_limitations)
    assert any('exaggeration' in lim.lower() for lim in dp.capability_limitations)


def test_excited_to_disappointed_and_distressed_to_practical_and_reflective_to_celebratory():
    # Excited -> Disappointed
    s1 = update_conversation_state(None, 'I am so excited about the internship offer!', [], 't1')
    assert s1.delivery_intent == 'celebration'
    s2 = update_conversation_state(s1, 'Never mind, it fell through. That is really disappointing.', [], 't2')
    assert s2.delivery_intent == 'reflection'
    assert s2.provisional_delivery == 'sad_reflective'

    # Distressed -> Practical planning
    d1 = update_conversation_state(None, 'I feel completely overwhelmed about my thesis.', [], 't3')
    assert d1.delivery_intent == 'reassurance'
    d2 = update_conversation_state(d1, "Okay, I caught my breath. Let's make a checklist and plan the steps.", [], 't4')
    assert d2.delivery_intent == 'practical_planning'
    assert d2.provisional_delivery == 'calm'

    # Reflective -> Celebratory
    r1 = update_conversation_state(None, 'I miss working with our old team.', [], 't5')
    assert r1.delivery_intent == 'reflection'
    r2 = update_conversation_state(r1, 'Wait — I just heard back, we won the grant! Amazing news!', [], 't6')
    assert r2.delivery_intent == 'celebration'
    assert r2.provisional_delivery in {'excited', 'happy'}


def test_ambiguous_short_reply_sarcasm_quotes_negation_and_explicit_correction():
    s1 = update_conversation_state(None, 'We won the design competition! Celebrate!', [], 't1')
    # Ambiguous "okay" should NOT wildly pivot away
    s_ok = update_conversation_state(s1, 'okay', [], 't2')
    assert s_ok.provisional_delivery == s1.provisional_delivery
    assert s_ok.uncertainty == 'high'

    # Sarcasm should NOT trigger celebration
    s_sarc = update_conversation_state(None, 'Oh great, another server crash, just wonderful.', [], 't3')
    assert s_sarc.provisional_delivery == 'calm'
    assert s_sarc.delivery_intent == 'supportive_deescalation'

    # Quoted emotional language should keep prior state conservatively
    s_base = update_conversation_state(None, 'Let us review the budget table.', [], 't4')
    s_quote = update_conversation_state(s_base, 'The brochure said "congratulations on this amazing news!" on page two.', [], 't5')
    assert s_quote.provisional_delivery == s_base.provisional_delivery

    # Negation should not trigger celebration
    s_neg = update_conversation_state(None, 'I am not excited about this meeting.', [], 't6')
    assert s_neg.delivery_intent != 'celebration'

    # Explicit user tone correction takes precedence
    s_corr = update_conversation_state(s1, 'Please speak more gently and be calmer.', [], 't7')
    assert s_corr.explicit_tone_override in {'calm', 'warm_reassuring'}
    assert s_corr.provisional_delivery in {'calm', 'warm_reassuring'}


def test_assistant_wording_does_not_create_self_reinforcing_loop_and_stale_turn_rejected():
    m1 = ConversationMessage(role='user', content='Let us plan my study schedule.')
    s1 = update_conversation_state(None, m1.content, [m1], 'turn-1')
    # Even if an assistant reply sounded super cheerful, user's next turn controls direction
    a1 = ConversationMessage(role='assistant', content='Congratulations! Amazing news! So excited!')
    m2 = ConversationMessage(role='user', content='Can you explain how the chapter outline works?')
    s2 = update_conversation_state(s1, m2.content, [m1, a1, m2], 'turn-2')
    assert s2.delivery_intent == 'explanation'
    assert s2.provisional_delivery == 'neutral'

    # Stale turn-1 update must NOT overwrite turn-2 state
    stale = update_conversation_state(s2, 'We won! Celebrate!', [m1], 'turn-1')
    assert stale.source_turn_id == 'turn-2'
    assert stale.delivery_intent == 'explanation'


def test_delivery_plan_respects_policy_caps_calmer_mode_and_text_consistency():
    s = update_conversation_state(None, 'We won! Celebrate!', [], 't1')
    gentle_reply = 'I am sorry to hear that — take your time and we can take it one step at a time.'
    dp_consistent = plan_conversational_delivery(
        user_text='test',
        assistant_reply=gentle_reply,
        conversation_state=s,
        policy_decision=PolicyDecision(action='allow', risk_level='none'),
        available_references=['neutral', 'warm_reassuring'],
        mode='live_local',
    )
    assert dp_consistent.desired_delivery == 'warm_reassuring'
    assert dp_consistent.selected_reference_label == 'warm_reassuring'

    dp_calm = plan_conversational_delivery(
        user_text='We won!',
        assistant_reply='That is great!',
        conversation_state=s,
        policy_decision=PolicyDecision(action='allow', risk_level='none'),
        available_references=['neutral'],
        intensity=0.9,
        calmer_mode=True,
        mode='live_local',
    )
    assert dp_calm.intensity <= 0.35
    assert dp_calm.desired_delivery == 'calm'

    esc_decision = evaluate_input('I want to end my life.')
    dp_esc = plan_conversational_delivery(
        user_text='I want to end my life.',
        assistant_reply='Please reach out to someone you trust.',
        conversation_state=s,
        policy_decision=esc_decision,
        available_references=['neutral'],
        intensity=0.95,
        manual_override='excited',
        mode='live_local',
    )
    assert dp_esc.policy_constrained is True
    assert dp_esc.desired_delivery in esc_decision.allowed_deliveries
    assert dp_esc.intensity <= esc_decision.max_delivery_intensity
