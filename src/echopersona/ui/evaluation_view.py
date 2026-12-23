"""Compare & evaluate view with explicit CSV export and extended conversational evaluation fields."""
from __future__ import annotations

import csv
from io import StringIO
import streamlit as st

from ..models import now, uid

EVAL_CSV_COLUMNS = [
    'trial_id',
    'session_id',
    'participant_pseudonym',
    'condition',
    'output_id',
    'model_revision',
    'reference_label',
    'settings_summary',
    'intelligibility',
    'naturalness',
    'voice_similarity',
    'tone_match',
    'overall_preference',
    'contextual_continuity',
    'tone_transition_match',
    'speaker_consistency',
    'latency_seconds',
    'audio_duration_seconds',
    'asr_seconds',
    'chat_seconds',
    'tts_seconds',
    'failed',
    'comments',
    'recorded_at',
]


def export_ratings_csv(entries: list[dict]) -> bytes:
    buf = StringIO()
    writer = csv.DictWriter(buf, fieldnames=EVAL_CSV_COLUMNS, extrasaction='ignore')
    writer.writeheader()
    for row in entries:
        writer.writerow(row)
    return buf.getvalue().encode('utf-8')


def render_compare_evaluate_page(*, mode: str, show_result_fn) -> None:
    st.title('Compare & evaluate')
    history = st.session_state.get('comparison', {})
    if not history:
        st.info('No A/B comparison results yet. Generate the neutral baseline and selected delivery in Speech studio, or record conversational ratings below.')
    else:
        st.write('**Text used for this comparison:**', history['text'])
        left, right = st.columns(2)
        for col, key in ((left, 'A'), (right, 'B')):
            with col:
                if key in history:
                    show_result_fn(key, history[key])
                else:
                    st.caption('Generate this variant in Speech studio to complete the comparison.')

    st.divider()
    st.subheader('Session-only listening & conversation ratings')
    st.caption(
        'Exploratory self-report only — never a fabricated benchmark or proof of speaker identity. '
        'Ratings remain in session memory until you explicitly export CSV.'
    )

    default_out_b = history.get('B') or history.get('A')
    with st.form('extended_ratings'):
        m1, m2, m3 = st.columns(3)
        condition = m1.selectbox(
            'Condition',
            ['neutral_baseline', 'manual_delivery', 'context_recent_turn', 'latest_message_only', 'persona_enabled', 'persona_disabled'],
        )
        participant = m2.text_input('Pseudonymous participant ID (no real names)', value='P01', max_chars=24)
        model_rev = m3.text_input(
            'Model revision / backend',
            value=getattr(default_out_b, 'backend', f'mode:{mode}'),
            max_chars=80,
        )

        r1, r2 = st.columns(2)
        with r1:
            intelligibility = st.slider('Intelligibility (1–5)', 1, 5, 3)
            naturalness = st.slider('Naturalness (1–5)', 1, 5, 3)
            voice_similarity = st.slider('Perceived voice resemblance (1–5)', 1, 5, 3)
            tone_match = st.slider('Intended tone match (1–5)', 1, 5, 3)
        with r2:
            overall_preference = st.slider('Overall preference (1–5)', 1, 5, 3)
            contextual_continuity = st.slider('Contextual continuity (1–5)', 1, 5, 3)
            tone_transition_match = st.slider('Tone transition appropriateness (1–5)', 1, 5, 3)
            speaker_consistency = st.slider('Speaker consistency across turns (1–5)', 1, 5, 3)
        comment = st.text_input('Optional note', max_chars=300)

        if st.form_submit_button('Add rating to session'):
            orch = st.session_state.get('orchestrator')
            entry = {
                'trial_id': uid()[:12],
                'session_id': orch.session.session_id[:12] if orch else 'speech_studio',
                'participant_pseudonym': participant.strip() or 'P01',
                'condition': condition,
                'output_id': getattr(default_out_b, 'generation_id', '')[:12],
                'model_revision': model_rev.strip(),
                'reference_label': getattr(default_out_b, 'reference_label', 'neutral'),
                'settings_summary': str(getattr(default_out_b, 'controls', {})),
                'intelligibility': intelligibility,
                'naturalness': naturalness,
                'voice_similarity': voice_similarity,
                'tone_match': tone_match,
                'overall_preference': overall_preference,
                'contextual_continuity': contextual_continuity,
                'tone_transition_match': tone_transition_match,
                'speaker_consistency': speaker_consistency,
                'latency_seconds': getattr(default_out_b, 'elapsed_seconds', ''),
                'audio_duration_seconds': getattr(default_out_b, 'duration_seconds', ''),
                'asr_seconds': '',
                'chat_seconds': '',
                'tts_seconds': getattr(default_out_b, 'elapsed_seconds', ''),
                'failed': 'false',
                'comments': comment.strip(),
                'recorded_at': now(),
            }
            st.session_state.setdefault('ratings', []).append(entry)
            st.success('Rating added to current session only.')

    entries = st.session_state.get('ratings', [])
    st.caption(f'Session rating entries: {len(entries)}')
    if entries:
        st.download_button(
            'Export session ratings CSV (explicit opt-in)',
            export_ratings_csv(entries),
            file_name='echopersona_session_ratings.csv',
            mime='text/csv',
        )
