"""Personas, reviewed structured facts, conversation-aware import, and optional saved history."""
from __future__ import annotations

import streamlit as st

from ..models import AI_SIMULATION_DISCLOSURE, DELIVERIES, MEMORY_SCOPES
from ..services.memory import extract_candidate_facts, parse_conversation_import


def render_persona_page(*, settings, profile_store, persona_store, conversation_store) -> None:
    st.title('Personas & memory')
    st.info(
        'Keep speaker voice references, communication preferences, and factual memory distinct. '
        'Only explicitly approved facts are eligible for conversational prompts.'
    )

    profiles = profile_store.list_profiles()
    profile_map = {p['profile_id']: f"{p['display_name']} · {p['profile_id'][:7]}" for p in profiles}
    personas = persona_store.list_personas()

    with st.expander('Create a new persona', expanded=not personas):
        with st.form('create_persona_form', clear_on_submit=True):
            name = st.text_input('Persona display name', max_chars=80, placeholder='Supportive study partner')
            voice_options = [None] + list(profile_map.keys())
            linked_voice = st.selectbox(
                'Linked authorized voice profile (optional)',
                voice_options,
                format_func=lambda x: 'None (text only for now)' if x is None else profile_map.get(x, x),
            )
            default_tone = st.selectbox(
                'Default communication tone preference',
                DELIVERIES,
                format_func=lambda x: x.replace('_', ' ').title(),
            )
            style_notes = st.text_input('Communication style note (optional)', max_chars=140, placeholder='Warm, concise, practical')
            disclosure = st.text_area('AI simulation disclosure', value=AI_SIMULATION_DISCLOSURE, max_chars=300)
            submitted = st.form_submit_button('Save persona locally', type='primary')
        if submitted:
            try:
                prefs = {'tone': default_tone}
                if style_notes.strip():
                    prefs['notes'] = style_notes.strip()
                created = persona_store.create(
                    name,
                    voice_profile_id=linked_voice,
                    communication_preferences=prefs,
                    simulation_disclosure=disclosure,
                )
                st.session_state['active_persona_id'] = created.persona_id
                st.success('Persona saved locally.')
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    if not personas:
        st.caption('Create a persona above to manage communication preferences and approved facts.')
        return

    persona_map = {p.persona_id: f"{p.display_name} · {p.persona_id[:7]}" for p in personas}
    active_pid = st.session_state.get('active_persona_id')
    if active_pid not in persona_map:
        active_pid = personas[0].persona_id
    selected_id = st.selectbox(
        'Select persona to manage',
        list(persona_map.keys()),
        index=list(persona_map.keys()).index(active_pid),
        format_func=persona_map.get,
    )
    st.session_state['active_persona_id'] = selected_id
    persona = persona_store.load(selected_id)

    # Voice link status check
    if persona.voice_profile_id and persona.voice_profile_id not in profile_map:
        st.warning('The linked voice profile was deleted or is missing. Select another authorized voice profile below.')

    with st.expander('Persona settings & voice link', expanded=False):
        with st.form('edit_persona_form'):
            new_name = st.text_input('Display name', value=persona.display_name, max_chars=80)
            voice_options = [None] + list(profile_map.keys())
            current_v = persona.voice_profile_id if persona.voice_profile_id in profile_map else None
            new_voice = st.selectbox(
                'Linked voice profile',
                voice_options,
                index=voice_options.index(current_v),
                format_func=lambda x: 'None (unlinked)' if x is None else profile_map.get(x, x),
            )
            cur_tone = persona.communication_preferences.get('tone', 'neutral')
            new_tone = st.selectbox(
                'Preferred tone',
                DELIVERIES,
                index=DELIVERIES.index(cur_tone) if cur_tone in DELIVERIES else 0,
                format_func=lambda x: x.replace('_', ' ').title(),
            )
            new_notes = st.text_input(
                'Style note',
                value=persona.communication_preferences.get('notes', ''),
                max_chars=140,
            )
            new_disc = st.text_area('AI simulation disclosure', value=persona.simulation_disclosure, max_chars=300)
            if st.form_submit_button('Update persona'):
                prefs = dict(persona.communication_preferences)
                prefs['tone'] = new_tone
                if new_notes.strip():
                    prefs['notes'] = new_notes.strip()
                persona_store.update(
                    persona.persona_id,
                    display_name=new_name,
                    voice_profile_id=new_voice,
                    communication_preferences=prefs,
                    simulation_disclosure=new_disc,
                )
                st.success('Persona updated.')
                st.rerun()

    # Structured approved facts
    st.subheader(f'Structured facts ({len(persona.approved_facts())} approved / {len(persona.facts)} total)')
    with st.form('add_fact_form', clear_on_submit=True):
        fact_text = st.text_input(
            'Add a reviewed fact (distinguish facts about you vs. the represented speaker)',
            max_chars=400,
            placeholder='Example: I am preparing for my final engineering presentation this Friday.',
        )
        c1, c2 = st.columns(2)
        scope = c1.selectbox(
            'Who is this fact about?',
            MEMORY_SCOPES,
            format_func=lambda s: {
                'user': 'Current user',
                'represented_speaker': 'Represented speaker',
                'shared_context': 'Shared context',
            }[s],
        )
        approve_now = c2.checkbox('Approve immediately for prompts', value=True)
        if st.form_submit_button('Add fact'):
            try:
                persona_store.add_fact(
                    persona.persona_id,
                    fact_text,
                    subject_scope=scope,
                    source='manual_entry',
                    approval_status='approved' if approve_now else 'pending',
                )
                st.success('Fact saved.')
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    for item in persona.facts:
        col_text, col_scope, col_status, col_act = st.columns([4, 1.5, 1.2, 2])
        col_text.write(item.content)
        col_text.caption(f'Source: {item.source}')
        col_scope.caption(item.subject_scope.replace('_', ' '))
        col_status.caption(f'**{item.approval_status}**')
        b1, b2 = col_act.columns(2)
        if item.approval_status != 'approved':
            if b1.button('Approve', key=f'approve_{item.memory_id}'):
                persona_store.set_fact_approval(persona.persona_id, item.memory_id, 'approved')
                st.rerun()
        else:
            if b1.button('Pause', key=f'reject_{item.memory_id}'):
                persona_store.set_fact_approval(persona.persona_id, item.memory_id, 'rejected')
                st.rerun()
        if b2.button('Delete', key=f'delfact_{item.memory_id}'):
            persona_store.delete_fact(persona.persona_id, item.memory_id)
            st.rerun()

    # Conversation-aware JSON importer with preview & approval
    st.divider()
    st.subheader('Import candidate facts from conversation JSON (preview before saving)')
    st.caption(
        'Schema: `{"schema_version": 1, "messages": [{"role": "user"|"assistant"|"other", "speaker": "...", "content": "...", "timestamp": "..."}]}`. '
        'Imported `system` strings are treated strictly as untrusted data, never system instructions.'
    )
    uploaded_json = st.file_uploader('Upload conversation JSON', type=['json'], key='persona_conv_import')
    if uploaded_json is not None:
        if uploaded_json.size > 500_000:
            st.error('Imported JSON exceeds the 500 KB limit.')
        else:
            try:
                payload = uploaded_json.getvalue().decode('utf-8-sig')
                parsed = parse_conversation_import(payload)
                candidates, warnings = extract_candidate_facts(parsed, persona_id=persona.persona_id)
                st.session_state['persona_import_candidates'] = candidates
                for w in warnings:
                    st.warning(w)
                st.info(f'Parsed {len(parsed)} messages; found {len(candidates)} candidate facts for review.')
            except (UnicodeDecodeError, ValueError) as exc:
                st.error(str(exc))

    candidates = st.session_state.get('persona_import_candidates') or []
    if candidates:
        st.write('**Review extracted candidate facts (nothing is saved until you click Approve):**')
        for idx, cand in enumerate(candidates):
            c_left, c_right = st.columns([5, 1])
            c_left.write(f'- [{cand.subject_scope}] {cand.content}')
            if c_right.button('Approve & save', key=f'save_cand_{idx}_{cand.memory_id}'):
                try:
                    persona_store.add_fact(
                        persona.persona_id,
                        cand.content,
                        subject_scope=cand.subject_scope,
                        source=cand.source,
                        approval_status='approved',
                    )
                    st.session_state['persona_import_candidates'] = [
                        c for c in candidates if c.memory_id != cand.memory_id
                    ]
                    st.success('Candidate fact approved and saved.')
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    # Optional persisted sessions for this persona
    saved_sessions = conversation_store.list_sessions(persona_id=persona.persona_id)
    if saved_sessions:
        st.divider()
        st.subheader(f'Saved conversation sessions ({len(saved_sessions)})')
        for sess in saved_sessions:
            sc1, sc2, sc3 = st.columns([3, 1, 1])
            sc1.write(f'Session `{sess.session_id[:8]}` · {len(sess.messages)} messages · updated {sess.updated_at[:19]}')
            sc2.download_button(
                'Export JSON',
                conversation_store.export_session_json(sess.session_id),
                file_name=f'echopersona_session_{sess.session_id[:8]}.json',
                mime='application/json',
                key=f'exp_sess_{sess.session_id}',
            )
            if sc3.button('Delete', key=f'del_sess_{sess.session_id}'):
                conversation_store.delete_session(sess.session_id)
                st.rerun()
