from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from summarize_ratings import compute_wer, summarize_csv


def test_summarize_ratings_extended_conditions_rtf_and_validation(tmp_path):
    csv_file = tmp_path / 'eval.csv'
    csv_file.write_text(
        'trial_id,condition,intelligibility,naturalness,voice_similarity,tone_match,overall_preference,'
        'contextual_continuity,tone_transition_match,speaker_consistency,latency_seconds,audio_duration_seconds,tts_seconds,failed\n'
        'T1,neutral_baseline,4,4,3,3,3,3,2,4,2.0,4.0,2.0,false\n'
        'T2,context_recent_turn,5,4,4,5,5,5,5,5,2.5,5.0,2.5,false\n'
        'T2,context_recent_turn,99,4,4,4,4,4,4,4,-1.0,4.0,2.0,true\n',
        encoding='utf-8',
    )
    report = summarize_csv(csv_file)
    assert report['overall']['rows'] == 3
    assert report['overall']['failures'] == 1
    assert report['overall']['invalid_values'] == 2  # 99 out of [1,5] and -1.0 negative timing
    assert report['duplicate_trial_ids'] == ['T2']
    assert 'neutral_baseline' in report['by_condition']
    assert 'context_recent_turn' in report['by_condition']
    assert report['overall']['metrics']['synthesis_rtf']['mean'] == pytest.approx(0.5, abs=0.01)


def test_summarize_ratings_rejects_empty_template(tmp_path):
    empty = tmp_path / 'empty.csv'
    empty.write_text(
        'condition,intelligibility,naturalness,voice_similarity,tone_match,overall_preference,latency_seconds\n',
        encoding='utf-8',
    )
    with pytest.raises(ValueError, match='No user ratings'):
        summarize_csv(empty)


def test_compute_wer_normalized():
    assert compute_wer('Hello, world! Ready to work?', 'hello world ready to work') == 0.0
    assert compute_wer('one two three four', 'one two five four') == 0.25
