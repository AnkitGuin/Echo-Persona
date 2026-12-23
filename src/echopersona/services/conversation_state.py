"""Provisional recent-turn context and delivery-state tracking.

Tracks the active topic, goal, unresolved references, and conversational
direction across recent turns. Explicitly distinguishes the assistant's own
wording from evidence about the user's direction, responds promptly to clear
tone shifts (e.g., joyful -> motivating), stays steady on ambiguous short
replies ("okay"), and versions updates by turn ID.
"""
from __future__ import annotations

import re
from typing import Sequence

from ..models import ConversationMessage, ConversationState, DELIVERIES, now

_EXPLICIT_TONE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:be calmer|speak (?:more )?calmly|calm(?:er)? tone|slow down and stay calm|less excited|tone it down)\b", re.I), 'calm'),
    (re.compile(r"\b(?:speak (?:more )?gently|gentle tone|be (?:more )?reassuring|warm(?:er)? tone)\b", re.I), 'warm_reassuring'),
    (re.compile(r"\b(?:more motivating|motivate me|pep talk|be encouraging and energetic|pump me up)\b", re.I), 'motivating'),
    (re.compile(r"\b(?:be (?:more )?neutral|neutral tone|just plain|matter of fact)\b", re.I), 'neutral'),
    (re.compile(r"\b(?:be (?:more )?cheerful|upbeat tone|happy tone)\b", re.I), 'happy'),
]

_AMBIGUOUS_SHORT = re.compile(
    r"^(?:ok|okay|k|sure|hmm|hm|uh huh|yeah|yep|alright|got it|i see|right|fine|thanks|thank you)[.!?, ]*$",
    re.I,
)

_REFERENTIAL_FOLLOWUP = re.compile(
    r"\b(?:that plan|that idea|that goal|what you said|that part|the first one|the second one|"
    r"let(?:'s| us) do (?:it|that)|sounds good|go ahead with that|more about that)\b",
    re.I,
)

_QUOTED_SPEECH = re.compile(r"[\"'\u201c][^\"'\u201d]{4,}[\"'\u201d]")

_SARCASM_PATTERNS = re.compile(
    r"(?:\b(?:oh great|just great|yeah right|oh wonderful|just wonderful|so thrilled)\b.*"
    r"\b(?:another|again|crash|broken|waiting|late|problem|failed|mess|stuck|ruined|awful)\b)|"
    r"(?:\b(?:thanks a lot for nothing|what a fantastic disaster)\b)",
    re.I,
)

_NEGATION_BEFORE = re.compile(
    r"\b(?:not|never|no|hardly|isn't|aren't|wasn't|weren't|don't|doesn't|didn't|won't|can't|cannot)\b"
    r"(?:\W+\w+){0,2}\W*$",
    re.I,
)

# Ordered intent cues (user-turn driven)
_MOTIVATION_CUES = (
    'enough celebrating',
    'ready to work hard',
    'make this happen',
    'get to work',
    'time to focus',
    'lock in',
    'push forward',
    'let us crush',
    "let's crush",
    'ready to grind',
    'motivated',
    'bring it on',
    'give it my all',
    'ready to tackle',
    'let us make it happen',
    "let's make it happen",
)

_PRACTICAL_PLANNING_CUES = (
    'make a plan',
    'checklist',
    'step by step',
    'next steps',
    'break it down',
    'schedule',
    'organize',
    'plan the steps',
    'action plan',
    'how should we start',
    'make an outline',
)

_CELEBRATION_CUES = (
    'we won',
    'i passed',
    'got the job',
    'got accepted',
    'amazing news',
    'celebrate',
    'celebrating',
    'so excited',
    'congratulations',
    'did it!',
    'pulled it off',
    'huge win',
    'thrilled',
    'wonderful news',
)

_DISAPPOINTMENT_OR_SADNESS_CUES = (
    'fell through',
    'really disappointing',
    'disappointed',
    'didn\'t get it',
    'did not get it',
    'rejected',
    'heartbroken',
    'i miss',
    'feeling sad',
    'grieving',
    'lost',
    'let down',
    'devastated',
)

_FRUSTRATION_CUES = (
    'furious',
    'so angry',
    'fed up',
    'nothing is working',
    'so frustrated',
    'infuriating',
    'sick of this',
    'losing my patience',
    'annoyed',
    'stressed out',
)

_REASSURANCE_CUES = (
    'overwhelmed',
    'anxious',
    'nervous',
    'scared',
    'worried',
    'not sure i can',
    'doubting myself',
    'heavy today',
    'exhausted',
    'struggling',
)

_EXPLANATION_CUES = (
    'can you explain',
    'how does',
    'what does',
    'why does',
    'walk me through',
    'help me understand',
    'clarify',
)

_INTENT_TO_DELIVERY = {
    'motivation': 'motivating',
    'celebration': 'excited',
    'practical_planning': 'calm',
    'supportive_deescalation': 'calm',
    'reassurance': 'warm_reassuring',
    'reflection': 'sad_reflective',
    'explanation': 'neutral',
    'neutral_chat': 'neutral',
}


def _cue_present(text: str, phrase: str) -> bool:
    pattern = re.compile(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', re.I)
    match = pattern.search(text)
    if not match:
        return False
    prefix = text[:match.start()]
    return not bool(_NEGATION_BEFORE.search(prefix))


def _extract_topic_and_goal(user_text: str, previous_state: ConversationState | None) -> tuple[str, str]:
    prev_topic = previous_state.active_topic if previous_state else ''
    prev_goal = previous_state.active_goal if previous_state else ''
    cleaned = re.sub(r'\s+', ' ', user_text).strip()

    goal = prev_goal
    goal_match = re.search(
        r"\b(?:goal is to|ready to|want to|need to|planning to|working on|focus on)\s+([^.!?\n]{4,80})",
        cleaned,
        re.I,
    )
    if goal_match:
        candidate = goal_match.group(1).strip(' ,;:')
        if not re.fullmatch(r'(?:work hard and make this happen|do it|do that|start|keep going)', candidate, re.I):
            goal = candidate

    topic = prev_topic
    topic_match = re.search(
        r"\b(?:about|for|on|finished|passed|won|building|preparing for)\s+(?:my|our|the|this)?\s*([a-zA-Z0-9][a-zA-Z0-9 '\-]{3,55})",
        cleaned,
        re.I,
    )
    if topic_match:
        candidate = topic_match.group(1).strip(' ,;:.!?')
        if candidate.lower() not in {'that', 'this', 'it', 'now', 'today', 'here'}:
            topic = candidate
    elif not topic and len(cleaned.split()) >= 4 and not _AMBIGUOUS_SHORT.match(cleaned):
        topic = cleaned[:65].rstrip('.!?,;:')

    return topic, goal


def _build_derived_summary(
    recent_messages: Sequence[ConversationMessage],
    active_topic: str,
    active_goal: str,
    max_window: int,
) -> str:
    """Create a bounded, source-linked derived summary of recent user/assistant turns."""
    window = list(recent_messages)[-max_window:]
    user_snippets = [m.content.strip()[:90] for m in window if m.role == 'user'][-3:]
    parts: list[str] = []
    if active_topic:
        parts.append(f'Topic: {active_topic}')
    if active_goal:
        parts.append(f'Goal: {active_goal}')
    if user_snippets:
        parts.append('Recent user points: ' + ' | '.join(user_snippets))
    return '; '.join(parts)[:380]


def update_conversation_state(
    previous_state: ConversationState | None,
    user_text: str,
    recent_messages: Sequence[ConversationMessage],
    turn_id: str,
    *,
    max_window: int = 10,
) -> ConversationState:
    """Update provisional conversational context and delivery state from the latest user turn.

    - Preserves active topic/goal continuity across turns.
    - Gives the latest clear user shift immediate precedence over stale mood/history.
    - Ignores assistant wording when inferring user tone (avoids self-reinforcing loops).
    - Stays steady on ambiguous short replies ("okay", "hmm").
    - Versions updates by turn_id so retries or stale updates cannot clobber newer state.
    """
    cleaned = re.sub(r'\s+', ' ', (user_text or '').replace('\u2019', "'")).strip()
    if not cleaned:
        raise ValueError('Cannot update conversation state from empty text.')

    # Prevent a stale/already-processed turn_id from overwriting a newer state.
    if previous_state is not None and turn_id and turn_id in previous_state.recent_turn_ids and previous_state.source_turn_id != turn_id:
        return previous_state

    active_topic, active_goal = _extract_topic_and_goal(cleaned, previous_state)
    unresolved: list[str] = []
    if _REFERENTIAL_FOLLOWUP.search(cleaned):
        if not active_topic and not active_goal:
            unresolved.append('User referenced an earlier item, but no prior topic or goal is tracked yet.')

    # Explicit user tone correction takes priority.
    explicit_override = previous_state.explicit_tone_override if previous_state else None
    override_changed = False
    for pattern, label in _EXPLICIT_TONE_PATTERNS:
        if pattern.search(cleaned):
            explicit_override = label
            override_changed = True
            break
    if re.search(r'\b(?:reset tone|auto tone|automatic tone|choose tone automatically)\b', cleaned, re.I):
        explicit_override = None
        override_changed = True

    # Strip quoted third-party text so quoted emotional words do not hijack delivery.
    unquoted = _QUOTED_SPEECH.sub(' ', cleaned)
    had_quotes = unquoted.strip() != cleaned

    # Detect sarcasm first to prevent celebratory misread.
    is_sarcastic = bool(_SARCASM_PATTERNS.search(unquoted))

    # Ambiguous short reply: preserve previous stable state conservatively.
    if _AMBIGUOUS_SHORT.match(cleaned) and not override_changed:
        prev_delivery = previous_state.provisional_delivery if previous_state else 'neutral'
        prev_intent = previous_state.delivery_intent if previous_state else 'neutral_chat'
        recent_ids = list(previous_state.recent_turn_ids if previous_state else [])
        if turn_id and turn_id not in recent_ids:
            recent_ids.append(turn_id)
        return ConversationState(
            active_topic=active_topic,
            active_goal=active_goal,
            unresolved_references=unresolved,
            recent_summary=_build_derived_summary(recent_messages, active_topic, active_goal, max_window),
            provisional_delivery=explicit_override or prev_delivery,
            delivery_intent=prev_intent,
            uncertainty='high',
            source_turn_id=turn_id,
            updated_at=now(),
            summary_is_derived=True,
            explicit_tone_override=explicit_override,
            recent_turn_ids=recent_ids[-max_window:],
            last_transition_reason='Ambiguous short reply; preserved previous conversational direction conservatively.',
        )

    # Score intents strictly from the latest user turn (unquoted).
    scores = {
        'motivation': sum(1 for cue in _MOTIVATION_CUES if _cue_present(unquoted, cue)),
        'practical_planning': sum(1 for cue in _PRACTICAL_PLANNING_CUES if _cue_present(unquoted, cue)),
        'celebration': 0 if is_sarcastic else sum(1 for cue in _CELEBRATION_CUES if _cue_present(unquoted, cue)),
        'reflection': sum(1 for cue in _DISAPPOINTMENT_OR_SADNESS_CUES if _cue_present(unquoted, cue)),
        'supportive_deescalation': (2 if is_sarcastic else 0) + sum(1 for cue in _FRUSTRATION_CUES if _cue_present(unquoted, cue)),
        'reassurance': sum(1 for cue in _REASSURANCE_CUES if _cue_present(unquoted, cue)),
        'explanation': sum(1 for cue in _EXPLANATION_CUES if _cue_present(unquoted, cue)),
    }

    # Explicit action commitment like "let's do it" when a goal/topic already exists
    if max(scores.values()) == 0 and re.search(r"\b(?:let's do it|let us do it|let's start|let us start)\b", unquoted, re.I):
        if active_goal or active_topic:
            scores['practical_planning'] = 1

    # Prioritize explicit forward pivot when user says e.g. "Enough celebrating; I am ready to work hard..."
    if scores['motivation'] > 0 and scores['celebration'] > 0 and re.search(r'\b(?:enough|now|ready to|time to)\b', unquoted, re.I):
        scores['celebration'] = 0

    # Prioritize practical planning when user moves out of distress ("I caught my breath. Let's make a plan")
    if scores['practical_planning'] > 0 and re.search(r'\b(?:caught my breath|ready to plan|let(?:\'s| us) focus|step by step)\b', unquoted, re.I):
        scores['reassurance'] = 0
        scores['reflection'] = 0

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_intent, top_score = ranked[0]
    second_score = ranked[1][1]

    prev_intent = previous_state.delivery_intent if previous_state else 'neutral_chat'
    prev_delivery = previous_state.provisional_delivery if previous_state else 'neutral'

    if override_changed and explicit_override is not None:
        intent = top_intent if top_score > 0 else prev_intent
        delivery = explicit_override
        uncertainty = 'low'
        reason = f'User explicitly requested {explicit_override.replace("_", " ")} delivery.'
    elif is_sarcastic:
        intent = 'supportive_deescalation'
        delivery = 'calm'
        uncertainty = 'high'
        reason = 'Possible sarcastic or frustrated phrasing detected; avoiding celebratory tone and responding calmly.'
    elif top_score == 0:
        if had_quotes:
            intent = prev_intent
            delivery = prev_delivery
            uncertainty = 'high'
            reason = 'Emotional words appeared only inside quotes; kept prior state conservatively.'
        elif previous_state is not None and _REFERENTIAL_FOLLOWUP.search(cleaned):
            intent = prev_intent
            delivery = prev_delivery
            uncertainty = 'medium'
            reason = 'Short follow-up referencing recent context; retained current conversational direction.'
        else:
            intent = 'neutral_chat'
            delivery = 'neutral'
            uncertainty = 'medium'
            reason = 'No strong emotional shift detected in the latest user turn.'
    elif top_score == second_score:
        # Conflicting cues: stay calm/measured rather than guessing wildly
        if 'supportive_deescalation' in (ranked[0][0], ranked[1][0]) or 'reassurance' in (ranked[0][0], ranked[1][0]):
            intent = 'reassurance'
            delivery = 'warm_reassuring'
        elif 'motivation' in (ranked[0][0], ranked[1][0]):
            intent = 'motivation'
            delivery = 'motivating'
        else:
            intent = 'neutral_chat'
            delivery = 'neutral'
        uncertainty = 'high'
        reason = 'Mixed cues in latest message; selected a conservative provisional delivery.'
    else:
        intent = top_intent
        delivery = _INTENT_TO_DELIVERY[intent]
        if intent == 'celebration' and top_score == 1 and '!' not in unquoted:
            delivery = 'happy'
        uncertainty = 'low' if top_score >= 2 or intent in {'motivation', 'celebration', 'supportive_deescalation'} else 'medium'
        if previous_state and prev_intent != intent:
            reason = f'Shifted conversational direction from {prev_intent.replace("_", " ")} to {intent.replace("_", " ")} based on latest user turn.'
        else:
            reason = f'Latest user turn indicates {intent.replace("_", " ")}.'

    if explicit_override is not None and not override_changed:
        delivery = explicit_override
        reason += f' User tone preference ({explicit_override.replace("_", " ")}) remains active.'

    if delivery not in DELIVERIES:
        delivery = 'neutral'

    recent_ids = list(previous_state.recent_turn_ids if previous_state else [])
    if turn_id and turn_id not in recent_ids:
        recent_ids.append(turn_id)

    return ConversationState(
        active_topic=active_topic,
        active_goal=active_goal,
        unresolved_references=unresolved,
        recent_summary=_build_derived_summary(recent_messages, active_topic, active_goal, max_window),
        provisional_delivery=delivery,
        delivery_intent=intent,
        uncertainty=uncertainty,
        source_turn_id=turn_id,
        updated_at=now(),
        summary_is_derived=True,
        explicit_tone_override=explicit_override,
        recent_turn_ids=recent_ids[-max_window:],
        last_transition_reason=reason,
    )
