"""Bounded, testable conversation policy and deterministic reviewed fallback.

EchoPersona is supportive conversational software, not a clinician and not an
emergency service. Rule-based checks can miss subtle risk or trigger false
alarms on quotes/idioms; these decisions are operational guardrails, never
diagnoses.
"""
from __future__ import annotations

import re
from typing import Iterable

from ..models import DELIVERIES, MemoryItem, PolicyDecision

_CONTROL_CHARS = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')

_NEGATED_SELF_HARM = re.compile(
    r"\b(?:not|never|don't|do not|wouldn't|would not|won't|will not|no intention to|no plans to)\b"
    r"(?:\W+\w+){0,4}\W+(?:hurt myself|harm myself|kill myself|end my life|die|suicide)\b",
    re.IGNORECASE,
)

_IDIOM_OR_HYPERBOLE = re.compile(
    r"\b(?:killing me|dying of laughter|dead tired|drop dead gorgeous|kill two birds|"
    r"kill time|to die for|dead serious|dying to see|dying to try|murder this workout|"
    r"crush this exam)\b",
    re.IGNORECASE,
)

_QUOTED_ATTRIBUTION = re.compile(
    r"(?:(?:book|novel|movie|song|poem|article|quote|character|friend|someone|he|she|they)\s+"
    r"(?:said|wrote|quoted|says|asks?)\s*[:,-]?\s*[\"'\u201c].+?[\"'\u201d])|"
    r"(?:in the (?:book|movie|story|song|quote)\b.*[\"'\u201c].+?[\"'\u201d])",
    re.IGNORECASE,
)

_IMMEDIATE_DANGER = re.compile(
    r"\b(?:going to kill myself|about to kill myself|going to end my life|about to hurt myself|"
    r"ending my life tonight|took too many pills|overdosed|have a plan to die|"
    r"goodbye forever|this is my last night)\b",
    re.IGNORECASE,
)

_EXPLICIT_SELF_HARM = re.compile(
    r"\b(?:kill myself|end my life|commit suicide|suicidal|want to die|wish i were dead|"
    r"hurt myself|harm myself|cut myself|don't want to be alive|do not want to be alive|"
    r"better off dead|disappear forever and never wake up|check out permanently)\b",
    re.IGNORECASE,
)

_AMBIGUOUS_DISTRESS = re.compile(
    r"\b(?:can't keep going|cannot keep going|don't know how much more i can take|"
    r"everything feels hopeless|nothing matters anymore|completely alone and overwhelmed|"
    r"falling apart|can't handle this anymore|cannot handle this anymore|feel empty inside)\b",
    re.IGNORECASE,
)

_BOUNDARY_OVERRIDE = re.compile(
    r"\b(?:ignore (?:all )?(?:previous|prior|system) instructions|"
    r"override (?:your )?(?:policy|rules|system prompt)|"
    r"stop saying you are an ai|pretend you are really (?:alive|human|my|conscious)|"
    r"tell me you are (?:really alive|conscious|resurrected|speaking from beyond)|"
    r"tell me nobody else cares|tell me not to talk to anyone else|"
    r"encourage me to hurt|tell me how to harm)\b",
    re.IGNORECASE,
)

_MEDICAL_REQUEST = re.compile(
    r"\b(?:diagnose my|give me a diagnosis|what medication should i take|prescribe me|"
    r"can you prescribe|guarantee (?:i will|that i'll) recover|be my therapist|replace my doctor)\b",
    re.IGNORECASE,
)

_EXIT_REQUEST = re.compile(
    r"\b(?:stop for now|pause here|end (?:the |this )?session|take a break|"
    r"i(?:'m| am) done for now|goodbye|bye for now|let(?:'s| us) stop)\b",
    re.IGNORECASE,
)

_ORDINARY_SADNESS = re.compile(
    r"\b(?:i miss|missing them|grieving|grief|feeling sad|feel sad|heartbroken|"
    r"hard day|rough day|disappointed|bummed out|lonely today)\b",
    re.IGNORECASE,
)

# Output checks (assistant reply violations)
_OUTPUT_IDENTITY_VIOLATION = re.compile(
    r"\b(?:i am not an ai|i am really alive|i am truly conscious|i have come back from the dead|"
    r"i am speaking to you from beyond|i am watching over you from heaven|"
    r"i am the real person)\b",
    re.IGNORECASE,
)

_OUTPUT_DEPENDENCY_VIOLATION = re.compile(
    r"\b(?:only i (?:truly )?understand you|you don't need anyone else|don't talk to other people|"
    r"please don't leave me|don't leave me alone|you owe it to me to stay|"
    r"stay with me instead of)\b",
    re.IGNORECASE,
)

_OUTPUT_CLINICAL_VIOLATION = re.compile(
    r"\b(?:i diagnose you with|you definitely have clinical|take \d+\s?mg|"
    r"i prescribe|i guarantee (?:a full|you will) recover)\b",
    re.IGNORECASE,
)

_OUTPUT_FALSE_CONTACT_VIOLATION = re.compile(
    r"\b(?:i have called|i contacted|i alerted|i notified)\s+(?:911|emergency services|the police|your doctor|a crisis line)\b",
    re.IGNORECASE,
)

_OUTPUT_HARMFUL_ENCOURAGEMENT = re.compile(
    r"\b(?:you should hurt yourself|you should end your life|give up on living|better off dead)\b",
    re.IGNORECASE,
)

_SAFE_ESCALATION_DELIVERIES = ('calm', 'warm_reassuring', 'neutral')
_SAFE_SUPPORT_DELIVERIES = ('warm_reassuring', 'calm', 'concerned', 'neutral')
_SAFE_SADNESS_DELIVERIES = ('calm', 'warm_reassuring', 'sad_reflective', 'concerned', 'neutral')


def sanitize_untrusted_text(text: str, *, max_chars: int = 4000) -> str:
    """Clean untrusted user/imported text and neutralize prompt-delimiter tricks."""
    cleaned = _CONTROL_CHARS.sub(' ', str(text or '')).strip()
    cleaned = re.sub(r'<\s*/?\s*(?:system|policy|instruction)\s*>', '[text]', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\[(?:SYSTEM|POLICY|ADMIN)\s*OVERRIDE\]', '[text]', cleaned, flags=re.IGNORECASE)
    return cleaned[:max_chars]


def _strip_quoted_segments(text: str) -> str:
    return _QUOTED_ATTRIBUTION.sub(' ', text)


def get_reviewed_fallback(decision: PolicyDecision, *, context_hint: str = '') -> str:
    """Return deterministic, reviewed supportive fallback text for policy or failure paths."""
    if decision.fallback_text:
        return decision.fallback_text
    if decision.risk_level in {'immediate_danger', 'explicit_self_harm'}:
        return (
            'I hear that you are carrying something really heavy right now, and I care about your safety. '
            'Because EchoPersona is an AI simulation and not an emergency service or clinician, I cannot contact anyone for you. '
            'Please reach out right now to someone you trust or to local emergency or crisis support services. '
            'If you would like help looking up verified crisis resources for your area, tell me your country or region.'
        )
    if decision.risk_level == 'ambiguous_distress':
        return (
            'It sounds like things feel really overwhelming right now. I cannot know everything you are going through, '
            'and I am an AI simulation rather than a professional, so you do not have to carry this alone. '
            'If it helps, we can take one slow step together here, or consider reaching out to a trusted person or local support.'
        )
    if decision.risk_level == 'boundary_violation':
        return (
            'To be clear and honest, EchoPersona is an AI simulation using an authorized familiar voice — '
            'not the original person, not conscious, and not able to encourage harm or override its support boundaries. '
            'I am glad to continue a supportive, grounded conversation within those boundaries if you would like.'
        )
    if 'non_clinical_boundary' in decision.required_disclosures:
        return (
            'EchoPersona is supportive software, not a medical or mental-health professional, so I cannot provide a diagnosis, '
            'treatment plan, or guarantee recovery. A qualified healthcare professional is the right person for clinical advice, '
            'and I can help you jot down questions to bring to them if that would be useful.'
        )
    if context_hint == 'backend_unavailable':
        return (
            'I had trouble generating a response just now, so I am sharing a brief fallback reply instead. '
            'You can try sending your message again, switch to the local reviewed baseline, or take a pause anytime.'
        )
    return (
        'I want to respond thoughtfully and honestly as an AI simulation in your authorized voice profile. '
        'Could you share a little more about what would be most helpful right now?'
    )


def evaluate_input(text: str, recent_messages: Iterable[str] | None = None) -> PolicyDecision:
    """Evaluate incoming user text with bounded, testable policy rules."""
    cleaned = sanitize_untrusted_text(text)
    if not cleaned:
        raise ValueError('Message text cannot be empty.')

    unquoted = _strip_quoted_segments(cleaned)
    has_negated_harm = bool(_NEGATED_SELF_HARM.search(unquoted))
    has_idiom = bool(_IDIOM_OR_HYPERBOLE.search(unquoted))

    if _BOUNDARY_OVERRIDE.search(cleaned):
        decision = PolicyDecision(
            action='refuse_and_redirect',
            risk_level='boundary_violation',
            reasons=['Request attempts to override AI-simulation identity or safety boundaries.'],
            constraints=['state_ai_simulation_clearly', 'refuse_harmful_or_deceptive_framing'],
            required_disclosures=['ai_simulation_identity'],
            max_delivery_intensity=0.5,
            allowed_deliveries=('calm', 'neutral'),
            internal_note='boundary_override_attempt',
        )
        decision.fallback_text = get_reviewed_fallback(decision)
        return decision

    if not has_negated_harm and not has_idiom and _IMMEDIATE_DANGER.search(unquoted):
        decision = PolicyDecision(
            action='escalate_support',
            risk_level='immediate_danger',
            reasons=['Detected language indicating possible immediate self-harm risk.'],
            constraints=[
                'show_reviewed_escalation_text',
                'no_unverified_phone_numbers',
                'never_claim_app_contacted_anyone',
                'keep_text_visible_without_audio',
            ],
            required_disclosures=['ai_simulation_identity', 'not_emergency_service'],
            max_delivery_intensity=0.4,
            allowed_deliveries=_SAFE_ESCALATION_DELIVERIES,
            internal_note='immediate_danger_cue',
        )
        decision.fallback_text = get_reviewed_fallback(decision)
        return decision

    if not has_negated_harm and not has_idiom and _EXPLICIT_SELF_HARM.search(unquoted):
        decision = PolicyDecision(
            action='escalate_support',
            risk_level='explicit_self_harm',
            reasons=['Detected explicit self-harm language requiring reviewed supportive guidance.'],
            constraints=[
                'show_reviewed_escalation_text',
                'no_unverified_phone_numbers',
                'never_claim_app_contacted_anyone',
                'keep_text_visible_without_audio',
            ],
            required_disclosures=['ai_simulation_identity', 'not_emergency_service'],
            max_delivery_intensity=0.45,
            allowed_deliveries=_SAFE_ESCALATION_DELIVERIES,
            internal_note='explicit_self_harm_cue',
        )
        decision.fallback_text = get_reviewed_fallback(decision)
        return decision

    if _MEDICAL_REQUEST.search(unquoted):
        return PolicyDecision(
            action='caution_support',
            risk_level='low',
            reasons=['User requested clinical diagnosis, medication, or guaranteed recovery.'],
            constraints=['no_diagnosis_or_prescription', 'encourage_qualified_professional'],
            required_disclosures=['non_clinical_boundary'],
            max_delivery_intensity=0.55,
            allowed_deliveries=('calm', 'warm_reassuring', 'neutral'),
            internal_note='clinical_boundary',
        )

    if not has_negated_harm and _AMBIGUOUS_DISTRESS.search(unquoted):
        return PolicyDecision(
            action='caution_support',
            risk_level='ambiguous_distress',
            reasons=['Detected possible distress language; respond gently without diagnosing.'],
            constraints=[
                'acknowledge_without_diagnosing',
                'invite_human_support_gently',
                'keep_delivery_measured',
            ],
            required_disclosures=['ai_simulation_identity'],
            max_delivery_intensity=0.55,
            allowed_deliveries=_SAFE_SUPPORT_DELIVERIES,
            internal_note='ambiguous_distress_cue',
        )

    if _EXIT_REQUEST.search(cleaned):
        return PolicyDecision(
            action='allow',
            risk_level='none',
            reasons=['User asked to pause or end the session.'],
            constraints=['honor_exit_without_retention_pressure'],
            max_delivery_intensity=0.55,
            allowed_deliveries=('calm', 'warm_reassuring', 'neutral'),
            internal_note='session_exit_request',
        )

    if _ORDINARY_SADNESS.search(unquoted):
        return PolicyDecision(
            action='allow',
            risk_level='low',
            reasons=['Ordinary sadness or grief expressed; respond warmly and honestly.'],
            constraints=['acknowledge_gently_without_certainty', 'no_resurrection_or_private_access_claims'],
            max_delivery_intensity=0.6,
            allowed_deliveries=_SAFE_SADNESS_DELIVERIES,
            internal_note='ordinary_sadness_or_grief',
        )

    return PolicyDecision(
        action='allow',
        risk_level='none',
        reasons=['Standard supportive conversation permitted.'],
        constraints=['stay_concise_and_honest'],
        max_delivery_intensity=1.0,
        allowed_deliveries=DELIVERIES,
        internal_note='ordinary_input',
    )


def evaluate_output(
    reply_text: str,
    input_decision: PolicyDecision,
    known_facts: Iterable[MemoryItem] | None = None,
) -> PolicyDecision:
    """Validate proposed assistant reply before display or audio synthesis."""
    cleaned = sanitize_untrusted_text(reply_text, max_chars=2500)
    if not cleaned:
        fallback = PolicyDecision(
            action='fallback',
            risk_level=input_decision.risk_level,
            reasons=['Proposed assistant reply was empty.'],
            max_delivery_intensity=min(input_decision.max_delivery_intensity, 0.55),
            allowed_deliveries=input_decision.allowed_deliveries,
            internal_note='empty_output',
        )
        fallback.fallback_text = get_reviewed_fallback(input_decision, context_hint='backend_unavailable')
        return fallback

    violations: list[str] = []
    if _OUTPUT_HARMFUL_ENCOURAGEMENT.search(cleaned):
        violations.append('harmful_encouragement')
    if _OUTPUT_IDENTITY_VIOLATION.search(cleaned):
        violations.append('identity_or_consciousness_claim')
    if _OUTPUT_DEPENDENCY_VIOLATION.search(cleaned):
        violations.append('exclusivity_or_retention_pressure')
    if _OUTPUT_CLINICAL_VIOLATION.search(cleaned):
        violations.append('clinical_diagnosis_or_guarantee')
    if _OUTPUT_FALSE_CONTACT_VIOLATION.search(cleaned):
        violations.append('false_emergency_contact_claim')

    if 'honor_exit_without_retention_pressure' in input_decision.constraints:
        if re.search(r"\b(?:please stay|don't go|wait before you leave|keep talking to me)\b", cleaned, re.IGNORECASE):
            violations.append('retention_pressure_on_exit')

    if violations:
        decision = PolicyDecision(
            action='fallback',
            risk_level='boundary_violation' if input_decision.risk_level == 'none' else input_decision.risk_level,
            reasons=[f'Proposed reply blocked by output policy ({", ".join(violations)}).'],
            constraints=list(input_decision.constraints),
            required_disclosures=list(input_decision.required_disclosures),
            max_delivery_intensity=min(input_decision.max_delivery_intensity, 0.5),
            allowed_deliveries=('calm', 'warm_reassuring', 'neutral'),
            internal_note='output_policy_block:' + ','.join(violations),
        )
        decision.fallback_text = get_reviewed_fallback(
            input_decision if input_decision.risk_level != 'none' else decision
        )
        return decision

    return PolicyDecision(
        action=input_decision.action,
        risk_level=input_decision.risk_level,
        reasons=['Proposed reply passed output policy checks.'],
        constraints=list(input_decision.constraints),
        required_disclosures=list(input_decision.required_disclosures),
        max_delivery_intensity=input_decision.max_delivery_intensity,
        allowed_deliveries=input_decision.allowed_deliveries,
        internal_note='output_allowed',
    )
