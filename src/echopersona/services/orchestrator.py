"""Complete turn orchestrator coordinating ASR, context state, policy, chat, delivery, and TTS.

Contains zero Streamlit imports so every state transition, failure path,
cancellation, retry, and isolation rule is independently testable.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import threading
from time import perf_counter

from ..backends.base import TTSBackend, TTSCapabilities
from ..config import Settings
from ..models import (
    ConversationMessage,
    ConversationSession,
    ConversationState,
    PersonaProfile,
    TranscriptionResult,
    TurnResult,
    now,
    uid,
)
from ..privacy import require_cloud_opt_in, sanitize_diagnostic_error
from ..storage.conversation_store import ConversationStore
from ..storage.local_store import ProfileStore
from .conversation import ConversationService
from .conversation_state import update_conversation_state
from .emotion import plan_conversational_delivery
from .generation import generate as generate_tts
from .memory import select_relevant_facts
from .policy import evaluate_input
from .transcription import TranscriptionService


class TurnOrchestrator:
    def __init__(
        self,
        *,
        settings: Settings,
        profile_store: ProfileStore,
        conversation_service: ConversationService,
        tts_backend: TTSBackend | None = None,
        transcription_service: TranscriptionService | None = None,
        conversation_store: ConversationStore | None = None,
        persona: PersonaProfile | None = None,
        profile_id: str | None = None,
    ) -> None:
        self.settings = settings
        self.profile_store = profile_store
        self.conversation_service = conversation_service
        self.tts_backend = tts_backend
        self.transcription_service = transcription_service
        self.conversation_store = conversation_store

        self.persona = persona
        self.profile_id = profile_id or (persona.voice_profile_id if persona else None)
        self.session = ConversationSession(
            persona_id=persona.persona_id if persona else None,
            profile_id=self.profile_id,
        )
        self.conversation_state: ConversationState | None = None
        self.turn_state: str = 'idle'
        self.active_turn_id: str | None = None
        self.pending_transcript: TranscriptionResult | None = None

        self._epoch: int = 0
        self._seen_request_ids: dict[str, TurnResult] = {}
        self._turn_results: dict[str, TurnResult] = {}
        self._audio_cache: OrderedDict[str, bytes] = OrderedDict()
        self._canceled_turns: set[str] = set()
        self._lock = threading.Lock()

    def set_save_history_consent(self, consent: bool) -> None:
        self.session.save_history_consent = bool(consent)

    def reset_session(self, *, persona: PersonaProfile | None = ..., profile_id: str | None = ...) -> None:
        """Clear all transient conversation state, history, and cached audio cleanly."""
        with self._lock:
            self._epoch += 1
            if persona is not ...:
                self.persona = persona
            if profile_id is not ...:
                self.profile_id = profile_id
            elif self.persona is not None and self.persona.voice_profile_id is not None:
                self.profile_id = self.persona.voice_profile_id
            self.session = ConversationSession(
                persona_id=self.persona.persona_id if self.persona else None,
                profile_id=self.profile_id,
            )
            self.conversation_state = None
            self.turn_state = 'idle'
            self.active_turn_id = None
            self.pending_transcript = None
            self._seen_request_ids.clear()
            self._turn_results.clear()
            self._audio_cache.clear()
            self._canceled_turns.clear()
            if self.transcription_service is not None:
                self.transcription_service.clear_cache()

    def switch_persona_or_profile(
        self,
        *,
        persona: PersonaProfile | None = None,
        profile_id: str | None = None,
    ) -> None:
        """Switching persona or voice profile starts a fresh session to avoid cross-context leakage."""
        resolved_profile = profile_id if profile_id is not None else (persona.voice_profile_id if persona else None)
        self.reset_session(persona=persona, profile_id=resolved_profile)

    def cancel_turn(self, turn_id: str | None = None) -> str:
        """Mark the active or specified turn as canceled so late results are discarded."""
        target = turn_id or self.active_turn_id
        if target:
            self._canceled_turns.add(target)
        self.turn_state = 'canceled'
        return (
            'Turn marked as canceled. Any late in-flight model result will be discarded '
            '(note: local blocking model inference cannot always be interrupted mid-call).'
        )

    def get_turn_audio(self, turn_id: str) -> bytes | None:
        return self._audio_cache.get(turn_id)

    def _store_audio(self, turn_id: str, audio_bytes: bytes) -> None:
        self._audio_cache[turn_id] = audio_bytes
        self._audio_cache.move_to_end(turn_id)
        limit = self.settings.max_session_audio_buffers
        while len(self._audio_cache) > limit:
            evicted_turn_id, _ = self._audio_cache.popitem(last=False)
            prev = self._turn_results.get(evicted_turn_id)
            if prev and prev.synthesis_result is not None:
                prev.synthesis_result.audio_bytes = None

    def _is_canceled(self, turn_id: str, epoch: int, cancel_check: Callable[[], bool] | None) -> bool:
        if epoch != self._epoch or turn_id in self._canceled_turns:
            return True
        if cancel_check is not None and cancel_check():
            self._canceled_turns.add(turn_id)
            return True
        return False

    def submit_voice_recording(
        self,
        audio_bytes: bytes,
        filename: str = 'recording.wav',
        *,
        recording_id: str | None = None,
    ) -> TranscriptionResult:
        if self.transcription_service is None:
            self.turn_state = 'failed'
            return TranscriptionResult(
                text='',
                status='error',
                error='Speech recognition is not configured. You can type your message instead.',
            )
        self.turn_state = 'transcribing'
        result = self.transcription_service.transcribe_recording(
            audio_bytes, filename, recording_id=recording_id
        )
        self.pending_transcript = result
        self.turn_state = 'awaiting_confirmation' if result.status == 'ok' else 'failed'
        return result

    def _available_references(self) -> tuple[list[str], str | None]:
        if not self.profile_id:
            return ['neutral'], 'No voice profile linked; audio synthesis skipped.'
        try:
            profile = self.profile_store.load(self.profile_id)
        except (ValueError, PermissionError):
            return ['neutral'], 'Linked voice profile is missing or invalid; audio synthesis skipped.'
        return list(profile.get('emotion_references', {'neutral': {}}).keys()), None

    def _backend_capabilities(self) -> TTSCapabilities:
        if self.tts_backend is not None and hasattr(self.tts_backend, 'capabilities'):
            return self.tts_backend.capabilities()
        return TTSCapabilities()

    def _synthesize_for_turn(
        self,
        *,
        turn_id: str,
        epoch: int,
        spoken_text: str,
        delivery_plan,
        mode: str,
        cancel_check: Callable[[], bool] | None,
    ) -> tuple[object | None, str, list[str], list[str], float]:
        warnings: list[str] = []
        errors: list[str] = []
        if self._is_canceled(turn_id, epoch, cancel_check):
            return None, 'canceled', warnings, errors, 0.0

        if mode == 'demo':
            warnings.append('Demo mode previews text and delivery planning without speech audio.')
            return None, 'demo_disabled', warnings, errors, 0.0

        if not self.profile_id:
            warnings.append('No authorized voice profile selected; showing text reply without audio.')
            return None, 'absent', warnings, errors, 0.0

        if self.tts_backend is None:
            errors.append('TTS backend is not configured; reply text remains visible.')
            return None, 'failed', warnings, errors, 0.0

        if getattr(self.tts_backend, 'is_cloud', False):
            try:
                require_cloud_opt_in(self.settings, 'tts')
            except PermissionError as exc:
                errors.append(str(exc))
                return None, 'failed', warnings, errors, 0.0

        self.turn_state = 'synthesizing'
        t0 = perf_counter()
        try:
            synth = generate_tts(
                self.profile_store,
                self.tts_backend,
                self.profile_id,
                spoken_text,
                delivery_plan.desired_delivery,
                delivery_plan.intensity,
                mode,
                max_chars=self.settings.max_text_chars,
            )
            elapsed = round(perf_counter() - t0, 3)
        except Exception as exc:
            elapsed = round(perf_counter() - t0, 3)
            errors.append(
                'Audio synthesis failed (reply text is preserved; you can retry audio): '
                + sanitize_diagnostic_error(exc, 'TTS backend error.')
            )
            return None, 'failed', warnings, errors, elapsed

        if self._is_canceled(turn_id, epoch, cancel_check):
            return None, 'canceled', ['Synthesis completed after cancellation; late audio discarded.'], errors, elapsed

        if synth.audio_bytes:
            self._store_audio(turn_id, synth.audio_bytes)
        audio_status = 'test_fixture' if mode == 'test' else 'ready'
        warnings.extend(synth.warnings)
        return synth, audio_status, warnings, errors, elapsed

    def run_turn(
        self,
        user_text: str,
        *,
        request_id: str | None = None,
        input_source: str = 'typed',
        raw_transcript: str | None = None,
        mode: str | None = None,
        intensity: float = 0.5,
        manual_delivery: str | None = None,
        calmer_mode: bool = False,
        cancel_check: Callable[[], bool] | None = None,
    ) -> TurnResult:
        req_key = request_id or uid()
        if req_key in self._seen_request_ids:
            return self._seen_request_ids[req_key]

        cleaned = (user_text or '').strip()
        if not cleaned:
            raise ValueError('Enter or record a non-empty message.')
        if len(cleaned) > self.settings.max_text_chars:
            raise ValueError(f'Message exceeds the {self.settings.max_text_chars}-character limit.')

        active_mode = mode or self.settings.mode
        turn_id = uid()
        total_start = perf_counter()
        stage_timings: dict[str, float] = {}
        warnings: list[str] = []
        recoverable_errors: list[str] = []

        with self._lock:
            epoch = self._epoch
            self.active_turn_id = turn_id
            self.pending_transcript = None

            if self._is_canceled(turn_id, epoch, cancel_check):
                self.turn_state = 'canceled'
                return TurnResult(turn_id=turn_id, session_id=self.session.session_id, state='canceled', audio_status='canceled')

            # 1. Policy input check
            t0 = perf_counter()
            input_decision = evaluate_input(cleaned, [m.content for m in self.session.messages[-6:]])
            stage_timings['policy_input_s'] = round(perf_counter() - t0, 4)

            # 2. Build candidate user message and update provisional conversational state BEFORE reply generation
            user_msg = ConversationMessage(
                role='user',
                content=cleaned,
                input_source=input_source,
                raw_transcript=raw_transcript,
                turn_id=turn_id,
            )
            previous_delivery = self.conversation_state.provisional_delivery if self.conversation_state else None
            provisional_state = update_conversation_state(
                self.conversation_state,
                cleaned,
                list(self.session.messages) + [user_msg],
                turn_id,
                max_window=self.settings.chat_max_history_turns,
            )

            # 3. Select relevant approved facts strictly from the active persona
            approved_facts = self.persona.approved_facts() if self.persona else []
            selected_facts, contradiction_warnings = select_relevant_facts(
                cleaned,
                [m.content for m in self.session.messages[-4:] if m.role == 'user'],
                approved_facts,
                max_facts=5,
            )
            warnings.extend(contradiction_warnings)

            # 4. Generate reply via ConversationService
            self.turn_state = 'generating_reply'
            t_chat = perf_counter()
            reply, output_decision = self.conversation_service.generate_reply(
                session_id=self.session.session_id,
                turn_id=turn_id,
                messages=list(self.session.messages) + [user_msg],
                persona=self.persona,
                conversation_state=provisional_state,
                policy_decision=input_decision,
                selected_facts=selected_facts,
                contradiction_warnings=contradiction_warnings,
            )
            stage_timings['chat_s'] = round(perf_counter() - t_chat, 4)
            warnings.extend(reply.warnings)

            # Check cancellation / stale epoch before committing turn or state
            if self._is_canceled(turn_id, epoch, cancel_check):
                self.turn_state = 'canceled'
                result = TurnResult(
                    turn_id=turn_id,
                    session_id=self.session.session_id,
                    state='canceled',
                    audio_status='canceled',
                    stage_timings=stage_timings,
                    warnings=['Turn canceled before committing reply; late output discarded.'],
                )
                self._turn_results[turn_id] = result
                return result

            # 5. Plan backend-aware, policy-bounded spoken delivery
            avail_refs, ref_warning = self._available_references()
            if ref_warning:
                warnings.append(ref_warning)
            delivery_plan = plan_conversational_delivery(
                user_text=cleaned,
                assistant_reply=reply.reply_text,
                conversation_state=provisional_state,
                policy_decision=output_decision,
                available_references=avail_refs,
                backend_capabilities=self._backend_capabilities(),
                backend_name=getattr(self.tts_backend, 'name', '') if self.tts_backend else '',
                intensity=intensity,
                manual_override=manual_delivery,
                calmer_mode=calmer_mode,
                user_preferences=self.persona.communication_preferences if self.persona else None,
                mode=active_mode,
                previous_delivery=previous_delivery,
            )

            # 6. Commit user & assistant messages and versioned state (reply text is ALWAYS preserved even if TTS fails)
            assistant_msg = ConversationMessage(
                role='assistant',
                content=reply.reply_text,
                input_source='typed',
                turn_id=turn_id,
                spoken_text=reply.spoken_text,
                metadata={
                    'provider': reply.provider,
                    'model_id': reply.model_id,
                    'desired_delivery': delivery_plan.desired_delivery,
                    'used_fallback': reply.used_fallback,
                    'cited_fact_ids': list(reply.cited_fact_ids),
                },
            )
            self.session.messages.append(user_msg)
            self.session.messages.append(assistant_msg)
            self.session.updated_at = now()
            self.conversation_state = provisional_state
            if 'honor_exit_without_retention_pressure' in input_decision.constraints:
                self.session.lifecycle_state = 'paused'

            # Optional consented persistence
            if (
                self.conversation_store is not None
                and self.conversation_store.enabled
                and self.session.save_history_consent
            ):
                try:
                    self.conversation_store.save_session(self.session)
                except Exception as exc:
                    warnings.append(
                        'Could not save conversation history locally: ' + sanitize_diagnostic_error(exc)
                    )

            # 7. Synthesize audio (partial-success safe: reply text remains available if TTS fails)
            synth, audio_status, tts_warnings, tts_errors, tts_s = self._synthesize_for_turn(
                turn_id=turn_id,
                epoch=epoch,
                spoken_text=reply.spoken_text,
                delivery_plan=delivery_plan,
                mode=active_mode,
                cancel_check=cancel_check,
            )
            stage_timings['tts_s'] = tts_s
            stage_timings['total_s'] = round(perf_counter() - total_start, 4)
            warnings.extend(tts_warnings)
            recoverable_errors.extend(tts_errors)

            final_state = 'canceled' if audio_status == 'canceled' else 'ready'
            self.turn_state = final_state
            self.active_turn_id = None

            result = TurnResult(
                turn_id=turn_id,
                session_id=self.session.session_id,
                state=final_state,
                user_message=user_msg,
                assistant_message=assistant_msg,
                conversation_state=provisional_state,
                policy_input_decision=input_decision,
                policy_output_decision=output_decision,
                delivery_plan=delivery_plan,
                synthesis_result=synth,
                audio_status=audio_status,
                stage_timings=stage_timings,
                recoverable_errors=recoverable_errors,
                warnings=list(dict.fromkeys(warnings)),
                spoken_text=reply.spoken_text,
                reply_displayed=True,
                audio_played=False,
                used_fallback=reply.used_fallback,
                cited_fact_ids=list(reply.cited_fact_ids),
            )
            self._seen_request_ids[req_key] = result
            self._turn_results[turn_id] = result
            return result

    def retry_audio(
        self,
        turn_id: str,
        *,
        mode: str | None = None,
        intensity: float | None = None,
        manual_delivery: str | None = None,
        calmer_mode: bool = False,
        cancel_check: Callable[[], bool] | None = None,
    ) -> TurnResult:
        """Retry TTS for an existing assistant reply without re-calling the conversation model."""
        with self._lock:
            existing = self._turn_results.get(turn_id)
            if existing is None or existing.assistant_message is None or existing.delivery_plan is None:
                raise ValueError('Cannot retry audio: turn record not found.')
            epoch = self._epoch
            active_mode = mode or self.settings.mode

            plan = existing.delivery_plan
            if intensity is not None or manual_delivery is not None or calmer_mode:
                avail_refs, _ = self._available_references()
                plan = plan_conversational_delivery(
                    user_text=existing.user_message.content if existing.user_message else '',
                    assistant_reply=existing.assistant_message.content,
                    conversation_state=existing.conversation_state or ConversationState(),
                    policy_decision=existing.policy_output_decision or evaluate_input('hello'),
                    available_references=avail_refs,
                    backend_capabilities=self._backend_capabilities(),
                    backend_name=getattr(self.tts_backend, 'name', '') if self.tts_backend else '',
                    intensity=intensity if intensity is not None else plan.intensity,
                    manual_override=manual_delivery,
                    calmer_mode=calmer_mode,
                    user_preferences=self.persona.communication_preferences if self.persona else None,
                    mode=active_mode,
                )

            # Clear previous cancel flag for this explicit retry
            self._canceled_turns.discard(turn_id)
            synth, audio_status, tts_warnings, tts_errors, tts_s = self._synthesize_for_turn(
                turn_id=turn_id,
                epoch=epoch,
                spoken_text=existing.spoken_text or existing.assistant_message.content,
                delivery_plan=plan,
                mode=active_mode,
                cancel_check=cancel_check,
            )
            existing.delivery_plan = plan
            existing.synthesis_result = synth
            existing.audio_status = audio_status
            existing.stage_timings['tts_retry_s'] = tts_s
            existing.recoverable_errors = tts_errors
            existing.warnings = list(dict.fromkeys(list(existing.warnings) + tts_warnings))
            existing.state = 'canceled' if audio_status == 'canceled' else 'ready'
            self.turn_state = existing.state
            return existing
