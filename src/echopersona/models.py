"""Pure domain contracts; no Streamlit and no model dependencies."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import re
from typing import Any
from uuid import uuid4

DELIVERIES = (
    'neutral',
    'calm',
    'warm_reassuring',
    'happy',
    'motivating',
    'sad_reflective',
    'concerned',
    'excited',
)
REF_LABELS = (
    'neutral',
    'calm',
    'happy',
    'motivating',
    'sad_reflective',
    'concerned',
    'warm_reassuring',
    'excited',
)
CONSENT_PHRASE = 'I HAVE PERMISSION TO USE THIS VOICE'

ALLOWED_ROLES = ('user', 'assistant')
IMPORTED_ROLES = ('user', 'assistant', 'system', 'other')
INPUT_SOURCES = ('typed', 'voice_transcript', 'voice_edited_transcript')
SUPPORTED_LANGUAGES = ('en',)
DELIVERY_INTENTS = (
    'neutral_chat',
    'celebration',
    'motivation',
    'reassurance',
    'reflection',
    'explanation',
    'practical_planning',
    'supportive_deescalation',
)
TURN_STATES = (
    'idle',
    'recording',
    'transcribing',
    'awaiting_confirmation',
    'generating_reply',
    'synthesizing',
    'ready',
    'playing',
    'canceled',
    'failed',
)
AUDIO_STATUSES = (
    'absent',
    'ready',
    'failed',
    'canceled',
    'demo_disabled',
    'test_fixture',
)
SESSION_STATES = ('active', 'paused', 'ended')
MEMORY_SCOPES = ('user', 'represented_speaker', 'shared_context')
APPROVAL_STATUSES = ('pending', 'approved', 'rejected')
POLICY_ACTIONS = (
    'allow',
    'caution_support',
    'escalate_support',
    'refuse_and_redirect',
    'fallback',
)
RISK_LEVELS = (
    'none',
    'low',
    'ambiguous_distress',
    'explicit_self_harm',
    'immediate_danger',
    'boundary_violation',
)
SCHEMA_VERSION = 1
AI_SIMULATION_DISCLOSURE = (
    'AI simulation using an authorized familiar voice — not the original person, '
    'not a clinician, and not an emergency service.'
)
SYNTHETIC_AUDIO_PROVENANCE = 'AI-generated synthetic speech; not an authentic recording.'
ID_PATTERN = re.compile(r'^[0-9a-f]{32}$')


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def uid() -> str:
    return uuid4().hex


def validate_identifier(value: str, label: str = 'identifier') -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError(f'Invalid {label}.')
    return value


@dataclass
class EmotionPlan:
    label: str
    intensity: float
    confidence: str
    explanation: str
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.label not in DELIVERIES:
            raise ValueError('Unsupported delivery')
        if not 0 <= self.intensity <= 1:
            raise ValueError('Intensity must be between 0 and 1')


@dataclass
class SynthesisRequest:
    text: str
    reference_path: str
    language: str = 'en'
    controls: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f'Unsupported language: {self.language}')


@dataclass
class SynthesisResult:
    audio_bytes: bytes | None
    sample_rate: int | None
    duration_seconds: float | None
    backend: str
    mode: str
    delivery: str
    reference_label: str
    controls: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    generated_at: str = field(default_factory=now)
    generation_id: str = field(default_factory=uid)
    provenance: str = SYNTHETIC_AUDIO_PROVENANCE

    def metadata(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop('audio_bytes', None)
        return d


@dataclass
class ConversationMessage:
    role: str
    content: str
    input_source: str = 'typed'
    message_id: str = field(default_factory=uid)
    timestamp: str = field(default_factory=now)
    raw_transcript: str | None = None
    turn_id: str | None = None
    spoken_text: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.role not in ALLOWED_ROLES:
            raise ValueError(f'Unsupported conversation role: {self.role}')
        if self.input_source not in INPUT_SOURCES:
            raise ValueError(f'Unsupported input source: {self.input_source}')
        if not isinstance(self.content, str) or not self.content.strip():
            raise ValueError('Message content must be non-empty text.')

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'ConversationMessage':
        return cls(
            message_id=str(data.get('message_id') or uid()),
            role=str(data['role']),
            content=str(data['content']),
            timestamp=str(data.get('timestamp') or now()),
            input_source=str(data.get('input_source') or 'typed'),
            raw_transcript=data.get('raw_transcript'),
            turn_id=data.get('turn_id'),
            spoken_text=data.get('spoken_text'),
            metadata=dict(data.get('metadata') or {}),
        )


@dataclass
class ConversationSession:
    persona_id: str | None = None
    profile_id: str | None = None
    messages: list[ConversationMessage] = field(default_factory=list)
    lifecycle_state: str = 'active'
    save_history_consent: bool = False
    session_id: str = field(default_factory=uid)
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        validate_identifier(self.session_id, 'session_id')
        if self.lifecycle_state not in SESSION_STATES:
            raise ValueError(f'Unsupported session lifecycle state: {self.lifecycle_state}')
        if self.persona_id is not None:
            validate_identifier(self.persona_id, 'persona_id')
        if self.profile_id is not None:
            validate_identifier(self.profile_id, 'profile_id')

    def to_dict(self) -> dict[str, Any]:
        return {
            'schema_version': self.schema_version,
            'session_id': self.session_id,
            'persona_id': self.persona_id,
            'profile_id': self.profile_id,
            'lifecycle_state': self.lifecycle_state,
            'save_history_consent': self.save_history_consent,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
            'messages': [m.to_dict() for m in self.messages],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'ConversationSession':
        return cls(
            schema_version=int(data.get('schema_version', SCHEMA_VERSION)),
            session_id=str(data['session_id']),
            persona_id=data.get('persona_id'),
            profile_id=data.get('profile_id'),
            lifecycle_state=str(data.get('lifecycle_state', 'active')),
            save_history_consent=bool(data.get('save_history_consent', False)),
            created_at=str(data.get('created_at') or now()),
            updated_at=str(data.get('updated_at') or now()),
            messages=[ConversationMessage.from_dict(m) for m in data.get('messages', [])],
        )


@dataclass
class ConversationState:
    active_topic: str = ''
    active_goal: str = ''
    unresolved_references: list[str] = field(default_factory=list)
    recent_summary: str = ''
    provisional_delivery: str = 'neutral'
    delivery_intent: str = 'neutral_chat'
    uncertainty: str = 'high'
    source_turn_id: str = ''
    updated_at: str = field(default_factory=now)
    summary_is_derived: bool = True
    explicit_tone_override: str | None = None
    recent_turn_ids: list[str] = field(default_factory=list)
    last_transition_reason: str = ''

    def __post_init__(self) -> None:
        if self.provisional_delivery not in DELIVERIES:
            raise ValueError(f'Unsupported provisional delivery: {self.provisional_delivery}')
        if self.delivery_intent not in DELIVERY_INTENTS:
            raise ValueError(f'Unsupported delivery intent: {self.delivery_intent}')
        if self.explicit_tone_override is not None and self.explicit_tone_override not in DELIVERIES:
            raise ValueError(f'Unsupported explicit tone override: {self.explicit_tone_override}')

    def diagnostic_summary(self) -> dict[str, Any]:
        """Privacy-safe state diagnostics (no raw user message content)."""
        return {
            'provisional_delivery': self.provisional_delivery,
            'delivery_intent': self.delivery_intent,
            'uncertainty': self.uncertainty,
            'source_turn_id': self.source_turn_id,
            'explicit_tone_override': self.explicit_tone_override,
            'summary_is_derived': self.summary_is_derived,
            'last_transition_reason': self.last_transition_reason,
            'updated_at': self.updated_at,
        }


@dataclass
class DeliveryPlan:
    desired_delivery: str
    delivery_intent: str
    intensity: float
    rationale: str
    transition_type: str = 'steady'
    selected_reference_label: str = 'neutral'
    applied_controls: dict[str, Any] = field(default_factory=dict)
    supported_controls: tuple[str, ...] = ()
    capability_limitations: list[str] = field(default_factory=list)
    uncertainty: str = 'medium'
    override_applied: bool = False
    policy_constrained: bool = False
    backend_name: str = ''

    def __post_init__(self) -> None:
        if self.desired_delivery not in DELIVERIES:
            raise ValueError(f'Unsupported desired delivery: {self.desired_delivery}')
        if self.delivery_intent not in DELIVERY_INTENTS:
            raise ValueError(f'Unsupported delivery intent: {self.delivery_intent}')
        if self.selected_reference_label not in REF_LABELS:
            raise ValueError(f'Unsupported reference label: {self.selected_reference_label}')
        if not 0.0 <= self.intensity <= 1.0:
            raise ValueError('Delivery intensity must be between 0 and 1.')

    def diagnostic_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TranscriptionRequest:
    audio_bytes: bytes
    filename: str = 'recording.wav'
    language: str = 'en'
    sample_rate_hz: int = 16000
    recording_id: str = field(default_factory=uid)

    def __post_init__(self) -> None:
        if self.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f'Unsupported ASR language: {self.language}')
        if not self.audio_bytes:
            raise ValueError('Audio bytes are required for transcription.')


@dataclass
class TranscriptionResult:
    text: str
    language: str = 'en'
    backend: str = ''
    elapsed_seconds: float = 0.0
    confidence: float | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    status: str = 'ok'
    recording_id: str = ''
    audio_duration_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError('Optional ASR confidence must be between 0 and 1 when supplied.')


@dataclass
class MemoryItem:
    content: str
    subject_scope: str = 'shared_context'
    source: str = 'manual_entry'
    approval_status: str = 'pending'
    memory_id: str = field(default_factory=uid)
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)
    persona_id: str = ''
    session_id: str | None = None

    def __post_init__(self) -> None:
        validate_identifier(self.memory_id, 'memory_id')
        if not isinstance(self.content, str) or not self.content.strip():
            raise ValueError('Memory item content must be non-empty.')
        if len(self.content) > 400:
            raise ValueError('Memory item content exceeds 400-character limit.')
        if self.subject_scope not in MEMORY_SCOPES:
            raise ValueError(f'Unsupported memory scope: {self.subject_scope}')
        if self.approval_status not in APPROVAL_STATUSES:
            raise ValueError(f'Unsupported approval status: {self.approval_status}')

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'MemoryItem':
        return cls(
            memory_id=str(data.get('memory_id') or uid()),
            content=str(data['content']),
            subject_scope=str(data.get('subject_scope', 'shared_context')),
            source=str(data.get('source', 'manual_entry')),
            approval_status=str(data.get('approval_status', 'pending')),
            created_at=str(data.get('created_at') or now()),
            updated_at=str(data.get('updated_at') or now()),
            persona_id=str(data.get('persona_id') or ''),
            session_id=data.get('session_id'),
        )


@dataclass
class PersonaProfile:
    display_name: str
    voice_profile_id: str | None = None
    simulation_disclosure: str = AI_SIMULATION_DISCLOSURE
    communication_preferences: dict[str, str] = field(default_factory=dict)
    facts: list[MemoryItem] = field(default_factory=list)
    persona_id: str = field(default_factory=uid)
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        validate_identifier(self.persona_id, 'persona_id')
        if self.voice_profile_id is not None:
            validate_identifier(self.voice_profile_id, 'voice_profile_id')
        self.display_name = str(self.display_name).strip()[:80] or 'Supportive companion'

    def approved_facts(self) -> list[MemoryItem]:
        return [item for item in self.facts if item.approval_status == 'approved']

    def to_dict(self) -> dict[str, Any]:
        return {
            'schema_version': self.schema_version,
            'persona_id': self.persona_id,
            'display_name': self.display_name,
            'voice_profile_id': self.voice_profile_id,
            'simulation_disclosure': self.simulation_disclosure,
            'communication_preferences': dict(self.communication_preferences),
            'facts': [f.to_dict() for f in self.facts],
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'PersonaProfile':
        return cls(
            schema_version=int(data.get('schema_version', SCHEMA_VERSION)),
            persona_id=str(data['persona_id']),
            display_name=str(data.get('display_name') or 'Supportive companion'),
            voice_profile_id=data.get('voice_profile_id'),
            simulation_disclosure=str(data.get('simulation_disclosure') or AI_SIMULATION_DISCLOSURE),
            communication_preferences=dict(data.get('communication_preferences') or {}),
            facts=[MemoryItem.from_dict(item) for item in data.get('facts', [])],
            created_at=str(data.get('created_at') or now()),
            updated_at=str(data.get('updated_at') or now()),
        )


@dataclass
class ConversationRequest:
    session_id: str
    turn_id: str
    system_prompt: str
    messages: list[ConversationMessage]
    approved_facts: list[MemoryItem] = field(default_factory=list)
    conversation_state: ConversationState | None = None
    max_reply_chars: int = 600
    max_context_tokens: int = 2048
    language: str = 'en'

    def __post_init__(self) -> None:
        if self.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f'Unsupported language: {self.language}')
        if self.max_reply_chars < 50:
            raise ValueError('max_reply_chars must be at least 50.')


@dataclass
class ConversationReply:
    reply_text: str
    spoken_text: str
    finish_reason: str = 'stop'
    provider: str = ''
    model_id: str = ''
    elapsed_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    used_fallback: bool = False
    cited_fact_ids: list[str] = field(default_factory=list)
    truncated_history_count: int = 0
    token_estimate: int = 0


@dataclass
class PolicyDecision:
    action: str
    risk_level: str
    reasons: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    required_disclosures: list[str] = field(default_factory=list)
    max_delivery_intensity: float = 1.0
    allowed_deliveries: tuple[str, ...] = DELIVERIES
    fallback_text: str | None = None
    internal_note: str = ''

    def __post_init__(self) -> None:
        if self.action not in POLICY_ACTIONS:
            raise ValueError(f'Unsupported policy action: {self.action}')
        if self.risk_level not in RISK_LEVELS:
            raise ValueError(f'Unsupported policy risk level: {self.risk_level}')
        if not 0.0 <= self.max_delivery_intensity <= 1.0:
            raise ValueError('max_delivery_intensity must be in [0, 1].')

    def public_summary(self) -> dict[str, Any]:
        """Structured decision summary without diagnostic labels or raw user text."""
        return {
            'action': self.action,
            'constraints': list(self.constraints),
            'required_disclosures': list(self.required_disclosures),
            'max_delivery_intensity': self.max_delivery_intensity,
            'allowed_deliveries': list(self.allowed_deliveries),
        }


@dataclass
class ResponsePlan:
    policy_decision: PolicyDecision
    conversation_state: ConversationState
    selected_facts: list[MemoryItem] = field(default_factory=list)
    delivery_intent: str = 'neutral_chat'
    suggested_delivery: str = 'neutral'
    max_reply_chars: int = 600
    require_fallback: bool = False


@dataclass
class TurnResult:
    turn_id: str
    session_id: str
    state: str
    user_message: ConversationMessage | None = None
    assistant_message: ConversationMessage | None = None
    conversation_state: ConversationState | None = None
    policy_input_decision: PolicyDecision | None = None
    policy_output_decision: PolicyDecision | None = None
    delivery_plan: DeliveryPlan | None = None
    synthesis_result: SynthesisResult | None = None
    audio_status: str = 'absent'
    stage_timings: dict[str, float] = field(default_factory=dict)
    recoverable_errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    spoken_text: str = ''
    reply_displayed: bool = False
    audio_played: bool = False
    used_fallback: bool = False
    cited_fact_ids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.state not in TURN_STATES:
            raise ValueError(f'Unsupported turn state: {self.state}')
        if self.audio_status not in AUDIO_STATUSES:
            raise ValueError(f'Unsupported audio status: {self.audio_status}')

    def diagnostic_metadata(self) -> dict[str, Any]:
        """Privacy-safe per-turn telemetry excluding private conversation text and audio."""
        return {
            'turn_id': self.turn_id,
            'session_id': self.session_id,
            'state': self.state,
            'audio_status': self.audio_status,
            'used_fallback': self.used_fallback,
            'cited_fact_ids': list(self.cited_fact_ids),
            'stage_timings': dict(self.stage_timings),
            'delivery_plan': self.delivery_plan.diagnostic_dict() if self.delivery_plan else None,
            'conversation_state': self.conversation_state.diagnostic_summary() if self.conversation_state else None,
            'policy_input': self.policy_input_decision.public_summary() if self.policy_input_decision else None,
            'policy_output': self.policy_output_decision.public_summary() if self.policy_output_decision else None,
            'warnings': list(self.warnings),
            'recoverable_errors': list(self.recoverable_errors),
        }
