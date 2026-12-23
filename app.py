"""EchoPersona — localhost-only, consent-centered expressive TTS and supportive speech-to-speech app."""
from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))

import streamlit as st

from echopersona.audio.validation import check_reference
from echopersona.backends.chat_backend import build_chat_backend
from echopersona.backends.chatterbox_backend import ChatterboxBackend
from echopersona.backends.fake_asr import FakeASRBackend
from echopersona.backends.fake_backend import FakeBackend
from echopersona.backends.local_asr import LocalWhisperASRBackend
from echopersona.config import Settings
from echopersona.models import AI_SIMULATION_DISCLOSURE, CONSENT_PHRASE, DELIVERIES
from echopersona.privacy import data_flow_inventory, redact_secrets
from echopersona.services.context import extract_context, summarize
from echopersona.services.conversation import ConversationService
from echopersona.services.emotion import plan
from echopersona.services.generation import generate
from echopersona.services.transcription import TranscriptionService
from echopersona.storage.conversation_store import ConversationStore
from echopersona.storage.local_store import ProfileStore
from echopersona.storage.persona_store import PersonaStore
from echopersona.ui.conversation_view import render_conversation_page
from echopersona.ui.evaluation_view import render_compare_evaluate_page
from echopersona.ui.persona_view import render_persona_page

st.set_page_config(
    page_title='EchoPersona · Private expressive speech',
    page_icon='🔊',
    layout='wide',
    initial_sidebar_state='expanded',
)
st.markdown(
    '''<style>
.block-container {max-width:1180px;padding-top:2rem;} h1,h2,h3 {letter-spacing:-.03em;}
[data-testid="stSidebar"] {background:#f3f6fa;} .subtle {color:#54647a;font-size:0.96rem;}
.banner {padding:1rem 1.3rem; background:#f1f5fb;border:1px solid #e1e7f0;border-radius:12px;margin:1rem 0;}
</style>''',
    unsafe_allow_html=True,
)

try:
    settings = Settings.from_env()
    store = ProfileStore(settings.data_dir)
    persona_store = PersonaStore(settings.data_dir, max_memory_items=settings.max_memory_items_per_persona)
    conversation_store = ConversationStore(
        settings.data_dir,
        enabled=settings.save_conversation_history,
        max_saved_sessions=settings.max_saved_sessions,
        max_messages_per_session=settings.max_saved_messages_per_session,
    )
except Exception as exc:
    st.error(
        f'Cannot start EchoPersona: {type(exc).__name__} ({redact_secrets(str(exc))}). '
        'Check .env values and local data directory permissions.'
    )
    st.stop()

for key, default in {
    'mode': settings.mode,
    'active_profile': None,
    'context_summary': None,
    'comparison': {},
    'ratings': [],
    'context_approved': False,
    'conv_turn_results': [],
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

PAGES = [
    'Start here',
    'Conversation',
    'Voice profiles',
    'Personas & memory',
    'Conversation context',
    'Speech studio',
    'Compare & evaluate',
    'Privacy & data',
]

with st.sidebar:
    st.title('EchoPersona')
    st.caption('Local • consent-first • experimental')
    page = st.radio('Navigation', PAGES, label_visibility='collapsed')
    available_modes = ['demo', 'live_local'] + (['test'] if settings.mode == 'test' else [])
    mode = st.selectbox(
        'Runtime mode',
        available_modes,
        index=available_modes.index(st.session_state['mode']) if st.session_state['mode'] in available_modes else 0,
        help='Live loads local models only on demand; test mode uses deterministic non-speech fixtures.',
    )
    st.session_state['mode'] = mode
    st.caption(
        'Mode: '
        + {
            'demo': 'Interface & text conversation preview (no speech audio)',
            'live_local': 'Real local TTS/ASR (optional packages & weights)',
            'test': 'Artificial test tone & deterministic fixtures only',
        }[mode]
    )
    st.divider()
    st.caption('Voice cloning requires the speaker’s permission. Generated speech is synthetic.')

profiles = store.list_profiles()
personas = persona_store.list_personas()
profile_choices = {p['profile_id']: p['display_name'] + ' · ' + p['profile_id'][:7] for p in profiles}
if st.session_state['active_profile'] not in profile_choices:
    st.session_state['active_profile'] = next(iter(profile_choices), None)


def choose_profile():
    if not profile_choices:
        return None
    ids = list(profile_choices)
    pid = st.selectbox(
        'Active voice profile',
        ids,
        index=ids.index(st.session_state['active_profile']),
        format_func=profile_choices.get,
    )
    st.session_state['active_profile'] = pid
    return pid


def notice():
    st.info(
        AI_SIMULATION_DISCLOSURE
        + ' Generated audio is synthetic and may not reliably match a voice or emotion. '
        'Use only your own voice or an adult speaker’s explicitly authorized voice.'
    )


@st.cache_resource(show_spinner=False)
def cached_local_backend(device: str) -> ChatterboxBackend:
    # Local single-user cache holds only model weights, never private turn context.
    return ChatterboxBackend(device)


@st.cache_resource(show_spinner=False)
def cached_local_asr(model_size: str, device: str) -> LocalWhisperASRBackend:
    return LocalWhisperASRBackend(model_size=model_size, device=device)


def get_active_tts_backend(active_mode: str):
    if active_mode == 'test' or settings.tts_backend == 'fake':
        return FakeBackend()
    return cached_local_backend(settings.device)


def get_active_asr_backend(active_mode: str):
    if settings.asr_backend == 'none':
        return None
    if active_mode == 'test' or settings.asr_backend == 'fake':
        return FakeASRBackend()
    return cached_local_asr(settings.asr_model, settings.asr_device)


def get_active_chat_service() -> ConversationService:
    chat_backend = build_chat_backend(settings)
    return ConversationService(chat_backend, settings)


def check_upload(upload):
    return check_reference(upload.getvalue(), upload.name, settings.max_upload_mb, settings.max_reference_seconds)


def show_result(key, result):
    st.markdown(f'**{key} — {result.delivery.replace("_", " ").title()}**')
    st.audio(result.audio_bytes, format='audio/wav')
    st.download_button(
        'Download ' + key + ' WAV',
        result.audio_bytes,
        file_name=f'echopersona_{key.lower()}.wav',
        mime='audio/wav',
        key=f'dl_{key}',
    )
    st.download_button(
        'Download ' + key + ' provenance JSON',
        json.dumps(result.metadata(), indent=2).encode(),
        file_name=f'echopersona_{key.lower()}_provenance.json',
        mime='application/json',
        key=f'meta_{key}',
    )
    with st.expander('Generation details'):
        st.json(result.metadata())
    for warning in result.warnings:
        st.warning(warning)
    st.caption('AI-generated speech. Synthetic audio—review before sharing; never represent as an authentic recording.')


if page == 'Start here':
    st.title('A voice, guided by your conversation.')
    st.markdown(
        '<p class="subtle">Private, local-first supportive speech-to-speech and expressive TTS using your own or explicitly authorized voice reference.</p>',
        unsafe_allow_html=True,
    )
    notice()
    a, b, c, d = st.columns(4)
    a.metric('Saved voice profiles', len(profiles))
    b.metric('Saved personas', len(personas))
    c.metric('Current runtime', mode)
    d.metric(
        'Cloud transfers',
        'Disabled (local only)'
        if not (settings.allow_cloud_asr or settings.allow_cloud_chat or settings.allow_cloud_tts)
        else 'Opt-in active',
    )

    st.subheader('Workflow overview')
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown('#### 01 · Enroll voice')
        st.write('Confirm permission and save 5–30 seconds of clean speech locally.')
    with c2:
        st.markdown('#### 02 · Persona & facts')
        st.write('Link a persona with editable style preferences and explicitly approved facts.')
    with c3:
        st.markdown('#### 03 · Converse')
        st.write('Use push-to-talk (with editable transcript) or typed messages with turn-by-turn delivery adaptation.')
    with c4:
        st.markdown('#### 04 · Evaluate & clear')
        st.write('Compare neutral vs. context-aware delivery in Speech studio, export ratings, or delete data anytime.')

    st.divider()
    st.subheader('Runtime readiness')
    st.write('**TTS:**', ChatterboxBackend(settings.device).health_check())
    asr_backend_preview = get_active_asr_backend(mode)
    st.write('**ASR:**', asr_backend_preview.health_check() if asr_backend_preview else 'Disabled (ASR_BACKEND=none).')
    st.write('**Chat:**', build_chat_backend(settings).health_check())
    if mode == 'demo':
        st.success('Demo mode is ready. You can test profiles, personas, policy checks, and multi-turn text conversation without downloading speech weights.')
    elif mode == 'test':
        st.warning('Test mode emits an artificial 440 Hz tone and deterministic fixtures, never human speech.')
    st.caption('Data stays in your local folder. App binds to 127.0.0.1 only; do not expose publicly without a separate security design.')

elif page == 'Conversation':
    tts_backend = get_active_tts_backend(mode)
    asr_backend = get_active_asr_backend(mode)
    tx_service = st.session_state.get('transcription_service')
    if tx_service is None or tx_service.backend is not asr_backend:
        tx_service = TranscriptionService(asr_backend, settings)
        st.session_state['transcription_service'] = tx_service
    chat_service = get_active_chat_service()
    render_conversation_page(
        settings=settings,
        mode=mode,
        profile_store=store,
        persona_store=persona_store,
        conversation_store=conversation_store,
        conversation_service=chat_service,
        tts_backend=tts_backend,
        transcription_service=tx_service,
    )

elif page == 'Voice profiles':
    st.title('Voice profiles')
    notice()
    with st.expander('Create a new voice profile', expanded=not profiles):
        st.markdown(
            '**Speaker consent is required.** Do not use minors’ voices or third-party recordings without explicit adult permission. '
            'A typed statement is an acknowledgement, **not identity verification**.'
        )
        with st.form('create_form', clear_on_submit=False):
            name = st.text_input('Profile display name', max_chars=80, placeholder='My voice')
            consent = st.radio(
                'Who is the recording from?',
                ('Not selected', 'My own voice', 'An adult speaker who explicitly granted permission'),
            )
            confirmation = st.text_input('Type the exact permission statement', placeholder=CONSENT_PHRASE)
            upload = st.file_uploader(
                'Voice reference (WAV, FLAC, OGG, supported MP3; 1–30 seconds)',
                type=['wav', 'flac', 'ogg', 'mp3'],
            )
            transcript = st.text_area('Reference transcript (optional metadata only)', max_chars=400)
            submitted = st.form_submit_button('Validate and save voice profile', type='primary')
        if upload:
            st.audio(upload)
            st.caption('Preview your recording before saving. Level and silence checks cannot certify that intelligible speech is present.')
        if submitted:
            try:
                scope = {
                    'My own voice': 'own_voice',
                    'An adult speaker who explicitly granted permission': 'authorized_adult_voice',
                }.get(consent)
                if not scope or confirmation != CONSENT_PHRASE:
                    raise PermissionError('Choose an authorization statement and type the complete confirmation exactly.')
                if upload is None:
                    raise ValueError('Choose a valid reference file first.')
                check = check_upload(upload)
                p = store.create(name, scope, confirmation, check.wav_bytes, check, transcript)
                st.session_state['active_profile'] = p['profile_id']
                st.success('Profile saved locally. No audio was uploaded to a remote service.')
                for w in check.warnings:
                    st.warning(w)
                st.rerun()
            except (ValueError, PermissionError, OSError) as exc:
                st.error(str(exc))
    if profiles:
        st.subheader('Manage a saved profile')
        pid = choose_profile()
        p = store.load(pid)
        st.write('**Consent scope:**', p['consent_scope'].replace('_', ' '), ' | **Created:**', p['created_at'][:10])
        with st.expander('Recording details and references', expanded=True):
            for label, ref in p['emotion_references'].items():
                st.markdown(f'**{label.replace("_", " ").title()}** · {ref["duration_seconds"]:.1f}s · {ref["sample_rate_hz"]}Hz')
                try:
                    f, _ = store.reference(pid, label)
                    st.audio(Path(f).read_bytes(), format='audio/wav')
                except (OSError, ValueError):
                    st.warning('Reference file is unavailable.')
                if label != 'neutral' and st.button('Delete ' + label + ' reference', key='del_' + label):
                    try:
                        store.remove_reference(pid, label)
                        st.rerun()
                    except (OSError, ValueError) as exc:
                        st.error(str(exc))
        with st.form('additional_clip'):
            label = st.selectbox(
                'New emotional reference label',
                [e for e in DELIVERIES if e != 'neutral'],
                format_func=lambda x: x.replace('_', ' ').title(),
            )
            add = st.file_uploader(
                'Additional recording from same consenting speaker',
                type=['wav', 'flac', 'ogg', 'mp3'],
                key='extra_audio',
            )
            ref_transcript = st.text_input('Reference transcript (optional metadata only)', max_chars=400)
            submit = st.form_submit_button('Save / replace this reference')
        if add:
            st.audio(add)
        if submit:
            try:
                if add is None:
                    raise ValueError('Select the reference audio before saving.')
                checked = check_upload(add)
                store.add_reference(pid, label, checked.wav_bytes, checked, ref_transcript)
                st.success('Reference saved locally.')
                st.rerun()
            except (OSError, ValueError) as exc:
                st.error(str(exc))

elif page == 'Personas & memory':
    render_persona_page(
        settings=settings,
        profile_store=store,
        persona_store=persona_store,
        conversation_store=conversation_store,
    )

elif page == 'Conversation context':
    st.title('Conversation context')
    st.caption('Review approximate writing-style observations (heuristic baseline). This is not factual memory or psychological profiling.')
    st.warning('Import only text you have permission to use. Raw conversation history stays in this browser session and is not saved to a voice profile by default.')
    source = st.radio('Choose context input', ('Paste text', 'Upload .txt', 'Upload .json'), horizontal=True)
    payload = ''
    kind = 'manual'
    if source == 'Paste text':
        payload = st.text_area('Conversation excerpt', height=180, placeholder='Hello! Thanks for checking in. Please take your time…')
    else:
        file = st.file_uploader('Conversation export', type=['txt'] if source == 'Upload .txt' else ['json'])
        kind = 'txt' if source == 'Upload .txt' else 'json'
        if file:
            try:
                if file.size > 800_000:
                    raise ValueError('Context upload exceeds the 100,000-character limit.')
                payload = file.getvalue().decode('utf-8-sig')
            except UnicodeDecodeError:
                st.error('File must be UTF-8 encoded.')
            except ValueError as exc:
                st.error(str(exc))
    if st.button('Analyze this context', type='primary', disabled=not bool(payload.strip())):
        try:
            extracted = extract_context(payload, kind)
            st.session_state['context_summary'] = summarize(extracted)
            st.session_state['context_approved'] = False
            st.success('Generated a local heuristic summary. Review and edit before using.')
        except ValueError as exc:
            st.error(str(exc))
    if st.session_state['context_summary']:
        st.subheader('Review and edit observations')
        current = st.session_state['context_summary']
        with st.form('edit_context'):
            edited = {
                k: st.text_input(k.replace('_', ' ').title(), value=str(current.get(k, '')), key='context_edit_' + k)
                for k in ('language', 'sentence_length', 'formality', 'punctuation', 'greetings')
            }
            tone = st.selectbox(
                'My preferred delivery (explicit user preference)',
                DELIVERIES,
                index=DELIVERIES.index(current['tone']) if current.get('tone') in DELIVERIES else 0,
                format_func=lambda x: x.replace('_', ' ').title(),
            )
            edited['tone'] = tone
            accept = st.form_submit_button('Approve summary for this session')
        if accept:
            st.session_state['context_summary'] = edited
            st.session_state['context_approved'] = True
            st.success('Approved for this session; you can choose whether to save it to a profile.')
        if profiles:
            pid = choose_profile()
            if st.button('Save only this approved summary to selected profile', disabled=not st.session_state['context_approved']):
                store.save_preferences(pid, st.session_state['context_summary'])
                st.success('Saved compact summary only. Original conversation messages were not stored.')
        if st.button('Clear context from this session'):
            st.session_state['context_summary'] = None
            st.session_state['context_approved'] = False
            st.success('Context summary cleared. Clear input widgets or refresh to clear pasted text.')

elif page == 'Speech studio':
    st.title('Speech studio')
    st.caption('Direct synthesis and A/B delivery diagnostic tool.')
    notice()
    pid = choose_profile()
    if not pid:
        st.warning('Create a consenting voice profile first in Voice profiles.')
    current_profile = store.load(pid) if pid else None
    text = st.text_area(
        'Message to speak',
        height=145,
        max_chars=settings.max_text_chars,
        placeholder='You worked hard on this. Let’s celebrate your progress.',
    )
    st.caption(f'{len(text)} / {settings.max_text_chars} characters · English for Chatterbox original')
    session_summary = st.session_state.get('context_summary') if st.session_state.get('context_approved') else None
    saved_preferences = (current_profile or {}).get('communication_preferences') or None
    summary = session_summary or saved_preferences
    use_context = st.checkbox('Use my approved communication preferences', value=False, disabled=not bool(summary))
    if use_context and summary:
        st.caption('Approved context is used for a fallback delivery preference; it is not sent to the model as a prompt.')
    suggested = None
    if text.strip():
        try:
            suggested = plan(text, context=summary if use_context else None)
            st.info(
                'Suggested delivery: **'
                + suggested.label.replace('_', ' ').title()
                + '** · '
                + suggested.confidence
                + ' confidence. '
                + suggested.explanation
            )
        except ValueError as exc:
            st.error(str(exc))
    manual = st.checkbox('Override the suggested delivery', value=False)
    choices = list(DELIVERIES)
    manual_selection = st.selectbox(
        'Chosen delivery',
        choices,
        format_func=lambda x: x.replace('_', ' ').title(),
        disabled=not manual,
    )
    intended = manual_selection if manual else suggested.label if suggested else 'neutral'
    intensity = st.slider('Expressiveness preference (not guaranteed emotion strength)', 0.0, 1.0, 0.5, 0.05)
    st.caption('Chatterbox original exposes an expressiveness/exaggeration parameter, not reliable categorical emotion control. Matched reference clips are used when available.')
    if mode == 'demo':
        st.info('Demo mode: speech synthesis is disabled. No licensed demo speaker assets were bundled. Choose live_local to generate with your own recorded voice.')
    elif mode == 'test':
        st.warning('Test mode generates only artificial tones, not speech. Use to verify orchestration.')
    else:
        live_status = ChatterboxBackend(settings.device).health_check()
        if 'not installed' in live_status:
            st.error(live_status + ' Install the optional backend with `pip install -r requirements-live.txt`.')
        else:
            st.warning(
                'First generation may download significant model weights. Live inference requires an appropriate Python/PyTorch setup, hardware, and internet for first-time model download. No reference recordings are sent to a hosted TTS service.'
            )
    live_missing = mode == 'live_local' and 'not installed' in ChatterboxBackend(settings.device).health_check()
    disabled = not pid or not text.strip() or mode == 'demo' or live_missing
    a, b, c = st.columns(3)

    def do_generate(which):
        try:
            backend = FakeBackend() if mode == 'test' else cached_local_backend(settings.device)
            with st.spinner('Loading local model and synthesizing…' if mode == 'live_local' else 'Generating test tone…'):
                return generate(store, backend, pid, text, which, intensity, mode, settings.max_text_chars)
        except Exception as exc:
            st.error(f'Generation unavailable: {redact_secrets(str(exc))}')
            return None

    if a.button('Generate neutral', disabled=disabled, use_container_width=True):
        x = do_generate('neutral')
        if x:
            st.session_state['comparison'] = {'text': text, 'profile_id': pid, 'A': x}
    if b.button('Generate context-aware', disabled=disabled, use_container_width=True):
        x = do_generate(intended)
        if x:
            st.session_state['comparison'] = {'text': text, 'profile_id': pid, 'B': x}
    if c.button('Compare both', disabled=disabled, use_container_width=True, type='primary'):
        x = do_generate('neutral')
        if x:
            y = do_generate(intended)
            if y:
                st.session_state['comparison'] = {'text': text, 'profile_id': pid, 'A': x, 'B': y}

    history = st.session_state.get('comparison', {})
    if history.get('text') == text and history.get('profile_id') == pid:
        for key in ('A', 'B'):
            if key in history:
                st.divider()
                show_result(key, history[key])
    elif history:
        st.caption('Prior result belongs to a different text or profile; open Compare & evaluate to review it.')

elif page == 'Compare & evaluate':
    render_compare_evaluate_page(mode=mode, show_result_fn=show_result)

elif page == 'Privacy & data':
    st.title('Privacy & data controls')
    notice()
    st.subheader('Data-flow and default retention map')
    st.table(data_flow_inventory(settings))

    st.write('**Profiles stored:**', len(profiles), ' | **Personas stored:**', len(personas), ' | **Saved sessions:**', len(conversation_store.list_sessions()))

    c1, c2, c3 = st.columns(3)
    if c1.button('Clear active conversation & audio cache', use_container_width=True):
        orch = st.session_state.get('orchestrator')
        if orch is not None:
            orch.reset_session()
        st.session_state['conv_turn_results'] = []
        st.session_state['conv_playing_turn_id'] = None
        st.session_state['conv_last_tr'] = None
        st.success('Active conversation session, transient state, and audio buffers cleared.')
    if c2.button('Clear imported context summary', use_container_width=True):
        st.session_state['context_summary'] = None
        st.session_state['context_approved'] = False
        st.success('Session summary cleared.')
    if c3.button('Clear session generations & ratings', use_container_width=True):
        st.session_state['comparison'] = {}
        st.session_state['ratings'] = []
        st.success('Session generations and ratings cleared.')

    if profiles:
        st.divider()
        pid = choose_profile()
        typed = st.text_input('Type DELETE to confirm deletion of the selected voice profile')
        if st.button('Delete selected voice profile', disabled=typed != 'DELETE'):
            try:
                store.delete(pid)
                unlinked = persona_store.unlink_voice_profile(pid)
                st.session_state['active_profile'] = None
                st.session_state['comparison'] = {}
                msg = 'Deleted selected voice profile and its references.'
                if unlinked:
                    msg += f' Unlinked {len(unlinked)} persona(s) gracefully.'
                st.success(msg)
                st.rerun()
            except OSError:
                st.error('Deletion failed due to file permissions. Check local storage.')

    if personas:
        st.divider()
        pmap = {p.persona_id: f'{p.display_name} · {p.persona_id[:7]}' for p in personas}
        del_persona_id = st.selectbox('Select persona to delete', list(pmap.keys()), format_func=pmap.get)
        typed_p = st.text_input('Type DELETE PERSONA to remove this persona and its saved sessions')
        if st.button('Delete selected persona', disabled=typed_p != 'DELETE PERSONA'):
            persona_store.delete(del_persona_id)
            conversation_store.delete_for_persona(del_persona_id)
            st.success('Deleted selected persona and any linked saved conversation sessions.')
            st.rerun()

    st.divider()
    confirm_all = st.text_input('Type DELETE ALL to remove every local profile, persona, and saved session')
    if st.button('Delete all local EchoPersona data', disabled=confirm_all != 'DELETE ALL'):
        try:
            store.delete_all()
            persona_store.delete_all()
            conversation_store.delete_all()
            orch = st.session_state.get('orchestrator')
            if orch is not None:
                orch.reset_session(persona=None, profile_id=None)
            st.session_state['active_profile'] = None
            st.session_state['comparison'] = {}
            st.session_state['context_summary'] = None
            st.session_state['ratings'] = []
            st.session_state['conv_turn_results'] = []
            st.success('All local profiles, personas, and saved conversations removed.')
            st.rerun()
        except OSError:
            st.error('Some files could not be removed. Check local storage permissions.')

    with st.expander('Local runtime diagnostics (redacted)'):
        st.write('Python:', platform.python_version(), ' | OS:', platform.system())
        st.json(settings.safe_diagnostics())
        st.write('TTS:', ChatterboxBackend(settings.device).health_check())
        asr_b = get_active_asr_backend(mode)
        st.write('ASR:', asr_b.health_check() if asr_b else 'Disabled')
        st.write('Chat:', build_chat_backend(settings).health_check())

    st.caption(
        'App deletion is not a forensic secure erase of SSD blocks, system backups, temporary operating-system caches, or copies exported elsewhere. '
        'Run only on a trusted device. Do not expose this unauthenticated localhost application publicly.'
    )
