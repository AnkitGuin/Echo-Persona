"""Explainable, conservative suggestions for intended speaking delivery.

Preserves single-message `plan()` for Speech Studio compatibility and adds
`plan_conversational_delivery()` for multi-turn, backend-aware, policy-bounded
conversational delivery planning.
"""
from __future__ import annotations

import re
from typing import Iterable

from ..backends.base import TTSCapabilities
from ..backends.chatterbox_backend import map_expressiveness
from ..models import (
    ConversationState,
    DELIVERIES,
    DeliveryPlan,
    EmotionPlan,
    PolicyDecision,
)

RULES = {
    'warm_reassuring': ('you can do this', 'i am here', 'we can work', 'you are not alone', 'take your time', 'proud of you'),
    'excited': ('congratulations', 'amazing news', 'so excited', 'can’t wait', 'cannot wait', 'woohoo'),
    'happy': ('happy', 'thank you', 'great job', 'wonderful', 'so glad', 'love this'),
    'motivating': ('make this happen', 'ready to work hard', 'let us focus', "let's focus", 'one concrete first step', 'keep pushing'),
    'concerned': ('are you okay', 'worried about', 'please be careful', 'is everything alright'),
    'sad_reflective': ('i miss', 'sorry for your loss', 'deeply sorry', 'heartbroken'),
    'calm': ('take a breath', 'slow down', 'one step at a time', 'stay calm'),
}

_GENTLE_REPLY_CUES = (
    'sorry to hear',
    'makes sense',
    'take your time',
    'one step at a time',
    'slow down',
    'here with you',
    'carry everything',
    'sit with those thoughts',
)

_NEGATION = re.compile(
    r"\b(?:not|never|no|hardly|isn't|aren't|wasn't|weren't|don't|doesn't|didn't|won't|can't|cannot)\b(?:\W+\w+){0,2}\W*$"
)


def _cue_is_present(text: str, phrase: str) -> bool:
    normalized = phrase.replace('’', "'").lower()
    match = re.search(r'(?<!\w)' + re.escape(normalized) + r'(?!\w)', text)
    if not match:
        return False
    return not _NEGATION.search(text[:match.start()])


def plan(text: str, intensity: float = 0.5, override: str | None = None, context: dict | None = None) -> EmotionPlan:
    if not text.strip():
        raise ValueError('Enter text to synthesize.')
    if not isinstance(intensity, (float, int)) or not 0 <= intensity <= 1:
        raise ValueError('Intensity must be between 0 and 1.')
    if override is not None:
        if override not in DELIVERIES:
            raise ValueError('Unsupported manual delivery')
        return EmotionPlan(
            override,
            float(intensity),
            'user selected',
            'Manual delivery choice takes precedence; model delivery remains best-effort.',
        )
    lower = re.sub(r'\s+', ' ', text.lower().replace('’', "'"))
    scores = {k: sum(1 for phrase in phrases if _cue_is_present(lower, phrase)) for k, phrases in RULES.items()}
    hits = sorted(scores, key=scores.get, reverse=True)
    if scores[hits[0]] == 0:
        preferred = context.get('tone') if isinstance(context, dict) else None
        if preferred in DELIVERIES and preferred != 'neutral':
            return EmotionPlan(
                preferred,
                float(intensity),
                'low',
                'No clear textual cue; using the delivery preference you explicitly approved. Please verify.',
            )
        return EmotionPlan(
            'neutral',
            float(intensity),
            'low',
            'No reliable textual delivery cue. Context is not treated as proof of emotion.',
        )
    if len(hits) > 1 and scores[hits[0]] == scores[hits[1]]:
        return EmotionPlan(
            'neutral',
            float(intensity),
            'low',
            'Conflicting delivery cues; please choose the intended tone yourself.',
        )
    return EmotionPlan(
        hits[0],
        float(intensity),
        'medium',
        f'Phrase-based cue suggests {hits[0].replace("_", " ")}; review this suggestion.',
    )


def plan_conversational_delivery(
    *,
    user_text: str,
    assistant_reply: str,
    conversation_state: ConversationState,
    policy_decision: PolicyDecision,
    available_references: Iterable[str],
    backend_capabilities: TTSCapabilities | None = None,
    backend_name: str = '',
    intensity: float = 0.5,
    manual_override: str | None = None,
    calmer_mode: bool = False,
    user_preferences: dict[str, str] | None = None,
    mode: str = 'live_local',
    previous_delivery: str | None = None,
) -> DeliveryPlan:
    """Derive a backend-aware, policy-bounded DeliveryPlan for an assistant reply.

    Separates desired delivery from actually applied backend controls and
    available authorized speaker references.
    """
    if not 0.0 <= intensity <= 1.0:
        raise ValueError('Delivery intensity must be between 0 and 1.')
    if manual_override is not None and manual_override not in DELIVERIES:
        raise ValueError(f'Unsupported manual delivery: {manual_override}')

    avail = set(available_references)
    if 'neutral' not in avail:
        avail.add('neutral')

    caps = backend_capabilities or TTSCapabilities()
    limitations: list[str] = list(caps.notes)
    policy_constrained = False
    override_applied = False
    reasons: list[str] = []

    desired = conversation_state.provisional_delivery
    intent = conversation_state.delivery_intent
    uncertainty = conversation_state.uncertainty
    effective_intensity = float(intensity)

    # Default intensity shaping by intent (bounded conservatively to prevent jarring output)
    intent_intensity_target = {
        'motivation': 0.65,
        'celebration': 0.65,
        'practical_planning': 0.45,
        'supportive_deescalation': 0.35,
        'reassurance': 0.4,
        'reflection': 0.35,
        'explanation': 0.45,
        'neutral_chat': 0.45,
    }
    if manual_override is None:
        effective_intensity = round((effective_intensity + intent_intensity_target.get(intent, 0.45)) / 2.0, 2)

    # 1. Explicit manual override or user in-conversation tone correction
    if manual_override is not None:
        desired = manual_override
        override_applied = True
        uncertainty = 'user selected'
        reasons.append(f'Manual delivery override ({manual_override.replace("_", " ")}) applied.')
    elif conversation_state.explicit_tone_override is not None:
        desired = conversation_state.explicit_tone_override
        override_applied = True
        uncertainty = 'low'
        reasons.append(f'In-conversation tone preference ({desired.replace("_", " ")}) applied.')
    else:
        reasons.append(conversation_state.last_transition_reason or f'Delivery derived from {intent.replace("_", " ")} intent.')
        # Fallback to approved persona preference only when current turn has no clear direction
        if desired == 'neutral' and intent == 'neutral_chat' and isinstance(user_preferences, dict):
            pref_tone = user_preferences.get('tone')
            if pref_tone in DELIVERIES and pref_tone != 'neutral':
                desired = pref_tone
                reasons.append(f'No strong turn shift; using approved persona preference ({pref_tone.replace("_", " ")}).')

    # 2. Text-audio consistency check against actual assistant reply wording
    reply_lower = assistant_reply.lower()
    if any(cue in reply_lower for cue in _GENTLE_REPLY_CUES) and desired in {'excited', 'happy'} and not override_applied:
        desired = 'warm_reassuring'
        effective_intensity = min(effective_intensity, 0.45)
        reasons.append('Adjusted delivery to stay consistent with gentle assistant wording.')

    # 3. Calmer-delivery mode bounds expressiveness and avoids excited peaks
    if calmer_mode:
        effective_intensity = min(effective_intensity, 0.35)
        if desired in {'excited', 'motivating'} and not override_applied:
            desired = 'calm' if desired == 'excited' else 'warm_reassuring'
        reasons.append('Calmer-delivery option active (expressiveness bounded).')

    # 4. Policy bounds ALWAYS win (never mirror distress/anger or over-excite escalation replies)
    if desired not in policy_decision.allowed_deliveries:
        desired = policy_decision.allowed_deliveries[0] if policy_decision.allowed_deliveries else 'calm'
        policy_constrained = True
        reasons.append(f'Delivery constrained to {desired.replace("_", " ")} by response policy.')
    if effective_intensity > policy_decision.max_delivery_intensity:
        effective_intensity = round(policy_decision.max_delivery_intensity, 2)
        policy_constrained = True
        reasons.append(f'Expressiveness capped at {effective_intensity:.2f} by response policy.')

    # Keep expressiveness strictly bounded against jarring extremes
    effective_intensity = max(0.0, min(effective_intensity, 0.85))

    # Determine transition type
    if override_applied:
        transition_type = 'user_override'
    elif policy_constrained:
        transition_type = 'policy_bounded'
    elif previous_delivery is None:
        transition_type = 'initial'
    elif previous_delivery != desired:
        transition_type = f'shift:{previous_delivery}->{desired}'
    else:
        transition_type = 'steady'

    # Select authorized speaker reference (never from another speaker!)
    if desired in avail:
        selected_ref = desired
    else:
        selected_ref = 'neutral'
        if desired != 'neutral':
            limitations.append(
                f'No authorized "{desired.replace("_", " ")}" reference clip on this profile; '
                'falling back visibly to the speaker\'s neutral reference clip.'
            )

    # Map only supported backend controls (explicitly separating desired delivery vs applied controls)
    applied_controls: dict[str, float] = {}
    if mode == 'live_local' and 'exaggeration' in caps.supported_controls:
        applied_controls = map_expressiveness(effective_intensity, neutral=(desired == 'neutral'))
        if not caps.categorical_emotion_control:
            limitations.append(
                'Backend applies an expressiveness scalar (exaggeration), which is not a guaranteed '
                f'"{desired.replace("_", " ")}" categorical selector.'
            )
    elif mode == 'test':
        limitations.append('Test mode emits a synthetic 440 Hz tone; delivery controls are not audible speech.')
    elif mode == 'demo':
        limitations.append('Demo mode previews delivery planning without synthesizing speech audio.')

    # Deduplicate limitation strings preserving order
    unique_limitations = list(dict.fromkeys(limitations))

    return DeliveryPlan(
        desired_delivery=desired,
        delivery_intent=intent,
        intensity=round(effective_intensity, 3),
        rationale=' '.join(reasons).strip(),
        transition_type=transition_type,
        selected_reference_label=selected_ref,
        applied_controls=applied_controls,
        supported_controls=caps.supported_controls,
        capability_limitations=unique_limitations,
        uncertainty=uncertainty,
        override_applied=override_applied,
        policy_constrained=policy_constrained,
        backend_name=backend_name,
    )
