"""Conversation view: push-to-talk + typed multi-turn supportive dialogue with adaptive delivery."""
from __future__ import annotations

import hashlib
import json
import streamlit as st

from ..models import AI_SIMULATION_DISCLOSURE, DELIVERIES, uid
from ..services.orchestrator import TurnOrchestrator
from ..services.transcription import confirm_transcript


def _ensure_orchestrator(
    *,
    settings,
    profile_store,
    conversation_service,
    tts_backend,
    transcription_service,
    conversation_store,
    persona,
    profile_id,
) -> TurnOrchestrator:
    orch: TurnOrchestrator | None = st.session_state.get('orchestrator')
    if orch is None:
        orch = TurnOrchestrator(
            settings=settings,
            profile_store=profile_store,
            conversation_service=conversation_service,
            tts_backend=tts_backend,
            transcription_service=transcription_service,
            conversation_store=conversation_store,
            persona=persona,
            profile_id=profile_id,
        )
        st.session_state['orchestrator'] = orch
    else:
        # Keep active backend references synchronized when runtime mode changes
        orch.tts_backend = tts_backend
        orch.conversation_service = conversation_service
        orch.transcription_service = transcription_service
        orch.conversation_store = conversation_store
    return orch


def render_conversation_page(
    *,
    settings,
    mode: str,
    profile_store,
    persona_store,
    conversation_store,
    conversation_service,
    tts_backend,
    transcription_service,
) -> None:
    st.title('Conversation')
    st.info(AI_SIMULATION_DISCLOSURE)

    profiles = profile_store.list_profiles()
    personas = persona_store.list_personas()
    profile_map = {p['profile_id']: f"{p['display_name']} · {p['profile_id'][:7]}" for p in profiles}
    persona_map = {p.persona_id: f"{p.display_name} · {p.persona_id[:7]}" for p in personas}

    top_a, top_b, top_c = st.columns([2, 2, 1])
    with top_a:
        persona_options = [None] + list(persona_map.keys())
        current_persona_id = st.session_state.get('conv_persona_id')
        if current_persona_id not in persona_options:
            current_persona_id = persona_options[1] if len(persona_options) > 1 else None
        selected_persona_id = st.selectbox(
            'Active persona',
            persona_options,
            index=persona_options.index(current_persona_id),
            format_func=lambda x: 'None (default supportive assistant)' if x is None else persona_map.get(x, x),
            key='conv_persona_select',
        )
    selected_persona = persona_store.load(selected_persona_id) if selected_persona_id else None

    with top_b:
        profile_options = [None] + list(profile_map.keys())
        default_profile_id = st.session_state.get('conv_profile_id')
        if selected_persona and selected_persona.voice_profile_id in profile_map:
            default_profile_id = selected_persona.voice_profile_id
        elif default_profile_id not in profile_options:
            default_profile_id = profile_options[1] if len(profile_options) > 1 else None
        selected_profile_id = st.selectbox(
            'Active authorized voice profile',
            profile_options,
            index=profile_options.index(default_profile_id),
            format_func=lambda x: 'Text only (no voice profile linked)' if x is None else profile_map.get(x, x),
            key='conv_profile_select',
        )

    orch = _ensure_orchestrator(
        settings=settings,
        profile_store=profile_store,
        conversation_service=conversation_service,
        tts_backend=tts_backend,
        transcription_service=transcription_service,
        conversation_store=conversation_store,
        persona=selected_persona,
        profile_id=selected_profile_id,
    )

    # Detect persona/profile switch and reset session cleanly to prevent cross-context leakage
    if (
        st.session_state.get('conv_persona_id') != selected_persona_id
        or st.session_state.get('conv_profile_id') != selected_profile_id
    ):
        if orch.session.messages:
            st.warning('Persona or voice profile changed — started a fresh conversation session to prevent context bleed.')
        orch.switch_persona_or_profile(persona=selected_persona, profile_id=selected_profile_id)
        st.session_state['conv_persona_id'] = selected_persona_id
        st.session_state['conv_profile_id'] = selected_profile_id
        st.session_state['conv_turn_results'] = []
        st.session_state['conv_playing_turn_id'] = None
        st.session_state['conv_pending_raw'] = ''
        st.session_state['conv_pending_edit'] = ''

    with top_c:
        st.write('')
        if st.button('New conversation', use_container_width=True):
            orch.reset_session()
            st.session_state['conv_turn_results'] = []
            st.session_state['conv_playing_turn_id'] = None
            st.session_state['conv_pending_raw'] = ''
            st.session_state['conv_pending_edit'] = ''
            st.rerun()

    # Delivery & persistence controls
    with st.expander('Delivery, playback & session controls', expanded=False):
        ctrl_a, ctrl_b, ctrl_c = st.columns(3)
        with ctrl_a:
            override_choice = st.selectbox(
                'Manual delivery override',
                ['Auto (context-aware)'] + list(DELIVERIES),
                format_func=lambda x: x if x.startswith('Auto') else x.replace('_', ' ').title(),
                key='conv_manual_delivery',
            )
            manual_delivery = None if override_choice.startswith('Auto') else override_choice
        with ctrl_b:
            intensity = st.slider(
                'Expressiveness preference',
                0.0,
                1.0,
                0.5,
                0.05,
                key='conv_intensity',
                help='Bounded expressiveness target; policy and calmer mode may cap this.',
            )
        with ctrl_c:
            calmer_mode = st.checkbox(
                'Calmer delivery mode',
                value=False,
                key='conv_calmer_mode',
                help='Caps expressiveness to avoid exaggerated or jarring speech.',
            )
            save_consent = st.checkbox(
                'Save this session locally (opt-in)',
                value=False,
                disabled=not settings.save_conversation_history,
                key='conv_save_consent',
                help=(
                    'Disabled by default (SAVE_CONVERSATION_HISTORY=false).'
                    if not settings.save_conversation_history
                    else 'When checked, this session is stored locally in DATA_DIR/conversations/.'
                ),
            )
            orch.set_save_history_consent(save_consent)

    # Current session status strip
    s1, s2, s3, s4 = st.columns(4)
    s1.metric('Turns', len(orch.session.messages) // 2)
    s2.metric('Turn state', orch.turn_state)
    current_delivery = orch.conversation_state.provisional_delivery if orch.conversation_state else 'neutral'
    s3.metric('Current delivery', current_delivery.replace('_', ' ').title())
    s4.metric('Chat backend', settings.chat_backend)

    if mode == 'demo':
        st.caption('Demo mode: conversational replies and adaptive delivery plans run normally; speech audio synthesis is disabled.')
    elif mode == 'test':
        st.caption('Test mode: speech audio uses an artificial 440 Hz test tone, never human speech.')
    else:
        st.caption('Live local mode: uses the selected authorized voice profile locally. Use headphones during microphone testing to prevent playback feedback.')

    # --- Push-to-talk microphone input (with editable transcript review) ---
    st.subheader('Speak (push-to-talk) or type')
    mic_col, type_col = st.columns([1, 1])

    with mic_col:
        st.markdown('**Push-to-talk microphone**')
        st.caption('Allow browser microphone permission when prompted. If your microphone is unavailable, use the typed input on the right.')
        audio_input_fn = getattr(st, 'audio_input', None)
        if audio_input_fn is not None:
            recorded = audio_input_fn('Record a turn (English, up to 60s)', key='conv_mic_input')
            if recorded is not None:
                raw_bytes = recorded.getvalue()
                rec_hash = hashlib.sha256(raw_bytes).hexdigest()
                if st.session_state.get('conv_last_rec_hash') != rec_hash:
                    st.session_state['conv_last_rec_hash'] = rec_hash
                    with st.spinner('Validating recording and transcribing…'):
                        tr = orch.submit_voice_recording(raw_bytes, 'mic_turn.wav', recording_id=rec_hash)
                    st.session_state['conv_last_tr'] = tr
                    if tr.status == 'ok':
                        st.session_state['conv_pending_raw'] = tr.text
                        st.session_state['conv_pending_edit'] = tr.text
                    else:
                        st.session_state['conv_pending_raw'] = ''
                        st.session_state['conv_pending_edit'] = ''

            last_tr = st.session_state.get('conv_last_tr')
            if last_tr is not None:
                if last_tr.status != 'ok':
                    st.error(last_tr.error or 'Transcription failed. Retry recording or type your message.')
                else:
                    st.success(f'Recognized via {last_tr.backend} in {last_tr.elapsed_seconds:.2f}s. Review or edit before sending:')
                    for w in last_tr.warnings:
                        st.warning(w)
                    edited = st.text_area(
                        'Editable transcript',
                        value=st.session_state.get('conv_pending_edit', ''),
                        height=90,
                        key='conv_transcript_editor',
                    )
                    btn_send, btn_clear = st.columns(2)
                    if btn_send.button('Send confirmed transcript', type='primary', use_container_width=True):
                        try:
                            confirmed_text, input_src = confirm_transcript(
                                st.session_state.get('conv_pending_raw', ''), edited
                            )
                            with st.spinner('Generating reply and delivery plan…'):
                                result = orch.run_turn(
                                    confirmed_text,
                                    request_id=uid(),
                                    input_source=input_src,
                                    raw_transcript=st.session_state.get('conv_pending_raw', ''),
                                    mode=mode,
                                    intensity=intensity,
                                    manual_delivery=manual_delivery,
                                    calmer_mode=calmer_mode,
                                )
                            st.session_state.setdefault('conv_turn_results', []).append(result)
                            if result.audio_status in {'ready', 'test_fixture'}:
                                st.session_state['conv_playing_turn_id'] = result.turn_id
                            st.session_state['conv_last_tr'] = None
                            st.session_state['conv_pending_raw'] = ''
                            st.session_state['conv_pending_edit'] = ''
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
                    if btn_clear.button('Discard recording', use_container_width=True):
                        st.session_state['conv_last_tr'] = None
                        st.session_state['conv_pending_raw'] = ''
                        st.session_state['conv_pending_edit'] = ''
                        st.rerun()
        else:
            st.warning('This Streamlit version does not expose st.audio_input; use typed input on the right.')

    with type_col:
        st.markdown('**Typed message (always available)**')
        with st.form('conv_typed_form', clear_on_submit=True):
            typed_text = st.text_area(
                'Your message',
                height=110,
                max_chars=settings.max_text_chars,
                placeholder='Type a message… e.g. "We passed our milestone!" then "Enough celebrating; I am ready to work hard and make this happen."',
            )
            send_typed = st.form_submit_button('Send message', type='primary', use_container_width=True)
        if send_typed:
            if not typed_text.strip():
                st.error('Enter a non-empty message before sending.')
            else:
                try:
                    with st.spinner('Generating reply and delivery plan…'):
                        result = orch.run_turn(
                            typed_text,
                            request_id=uid(),
                            input_source='typed',
                            mode=mode,
                            intensity=intensity,
                            manual_delivery=manual_delivery,
                            calmer_mode=calmer_mode,
                        )
                    st.session_state.setdefault('conv_turn_results', []).append(result)
                    if result.audio_status in {'ready', 'test_fixture'}:
                        st.session_state['conv_playing_turn_id'] = result.turn_id
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    # --- Active audio playback slot (single active player + explicit Stop control, no autoplay) ---
    playing_id = st.session_state.get('conv_playing_turn_id')
    if playing_id:
        audio_bytes = orch.get_turn_audio(playing_id)
        if audio_bytes:
            st.divider()
            p_col1, p_col2 = st.columns([4, 1])
            with p_col1:
                st.markdown('**Active synthetic speech playback** (press Play; never auto-played unexpectedly)')
                st.audio(audio_bytes, format='audio/wav')
                st.caption('AI-generated synthetic speech; not an authentic recording.')
            with p_col2:
                st.write('')
                if st.button('Stop playback', type='secondary', use_container_width=True):
                    st.session_state['conv_playing_turn_id'] = None
                    st.rerun()
        else:
            st.session_state['conv_playing_turn_id'] = None

    # --- Conversation transcript ---
    turn_results = st.session_state.get('conv_turn_results', [])
    if turn_results:
        st.divider()
        st.subheader('Transcript')
        for idx, tr in enumerate(turn_results, start=1):
            if tr.user_message:
                src_label = tr.user_message.input_source.replace('_', ' ')
                with st.chat_message('user'):
                    st.write(tr.user_message.content)
                    st.caption(f'Turn {idx} · {src_label}')
            if tr.assistant_message:
                with st.chat_message('assistant'):
                    st.write(tr.assistant_message.content)
                    dp = tr.delivery_plan
                    if dp:
                        st.caption(
                            f'Delivery: **{dp.desired_delivery.replace("_", " ").title()}** '
                            f'({dp.delivery_intent.replace("_", " ")}) · '
                            f'Reference: `{dp.selected_reference_label}` · '
                            f'Audio status: `{tr.audio_status}` · '
                            f'Total: {tr.stage_timings.get("total_s", 0):.2f}s'
                        )
                    for err in tr.recoverable_errors:
                        st.error(err)
                    for warn in tr.warnings:
                        st.warning(warn)

                    act_a, act_b, act_c = st.columns([1, 1, 2])
                    if orch.get_turn_audio(tr.turn_id):
                        if act_a.button('Replay', key=f'replay_{tr.turn_id}', use_container_width=True):
                            st.session_state['conv_playing_turn_id'] = tr.turn_id
                            st.rerun()
                    if act_b.button(
                        'Retry audio',
                        key=f'retry_audio_{tr.turn_id}',
                        disabled=(mode == 'demo' or not selected_profile_id),
                        use_container_width=True,
                        help='Re-synthesizes the same spoken text without calling the conversation model again.',
                    ):
                        with st.spinner('Retrying audio synthesis…'):
                            updated = orch.retry_audio(
                                tr.turn_id,
                                mode=mode,
                                intensity=intensity,
                                manual_delivery=manual_delivery,
                                calmer_mode=calmer_mode,
                            )
                        if updated.audio_status in {'ready', 'test_fixture'}:
                            st.session_state['conv_playing_turn_id'] = updated.turn_id
                        st.rerun()
                    with act_c:
                        with st.expander('Turn diagnostics (privacy-safe)'):
                            st.json(tr.diagnostic_metadata())
                            if tr.spoken_text and tr.spoken_text != tr.assistant_message.content:
                                st.caption('Spoken text sent to TTS: ' + tr.spoken_text)
    else:
        st.caption('Start by speaking with push-to-talk or typing a message above.')
