"""Summarize actual user-supplied evaluation CSV files with condition breakdowns and timing stats.

Never generates substitute participant data. Supports both the original MVP CSV
columns and the extended conversational evaluation columns.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import math
from pathlib import Path
import re
from statistics import mean, median
from typing import Any

CORE_REQUIRED_COLUMNS = {
    'intelligibility',
    'naturalness',
    'voice_similarity',
    'tone_match',
    'overall_preference',
    'latency_seconds',
}

RATING_COLUMNS = (
    'intelligibility',
    'naturalness',
    'voice_similarity',
    'tone_match',
    'overall_preference',
    'contextual_continuity',
    'tone_transition_match',
    'speaker_consistency',
)

TIMING_COLUMNS = (
    'latency_seconds',
    'audio_duration_seconds',
    'asr_seconds',
    'chat_seconds',
    'tts_seconds',
)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * pct
    low = math.floor(idx)
    high = math.ceil(idx)
    if low == high:
        return sorted_vals[low]
    return sorted_vals[low] + (sorted_vals[high] - sorted_vals[low]) * (idx - low)


def normalize_for_wer(text: str) -> list[str]:
    """Documented lowercase punctuation-stripped normalization for ASR WER."""
    cleaned = re.sub(r"[^a-z0-9' ]+", ' ', (text or '').lower())
    return [tok for tok in cleaned.split() if tok]


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute word error rate using Levenshtein edit distance on normalized tokens."""
    ref = normalize_for_wer(reference)
    hyp = normalize_for_wer(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    dp = list(range(len(hyp) + 1))
    for i, r_tok in enumerate(ref, start=1):
        prev = dp[0]
        dp[0] = i
        for j, h_tok in enumerate(hyp, start=1):
            temp = dp[j]
            cost = 0 if r_tok == h_tok else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = temp
    return round(dp[-1] / len(ref), 4)


def _summarize_group(rows: list[dict[str, str]], present_cols: set[str]) -> dict[str, Any]:
    invalid = 0
    failures = 0
    metrics: dict[str, dict[str, Any]] = {}
    rtfs: list[float] = []

    for row in rows:
        if str(row.get('failed', '')).strip().lower() in {'true', '1', 'yes'}:
            failures += 1
        tts_raw = row.get('tts_seconds') or row.get('latency_seconds')
        dur_raw = row.get('audio_duration_seconds')
        if tts_raw and dur_raw:
            try:
                t_val = float(tts_raw)
                d_val = float(dur_raw)
                if math.isfinite(t_val) and math.isfinite(d_val) and t_val >= 0 and d_val > 0:
                    rtfs.append(t_val / d_val)
            except ValueError:
                pass

    for col in (*RATING_COLUMNS, *TIMING_COLUMNS):
        if col not in present_cols:
            continue
        valid: list[float] = []
        for row in rows:
            raw = row.get(col)
            if raw is None or not str(raw).strip():
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                invalid += 1
                continue
            if not math.isfinite(value):
                invalid += 1
                continue
            if col in RATING_COLUMNS and not (1.0 <= value <= 5.0):
                invalid += 1
                continue
            if col in TIMING_COLUMNS and value < 0.0:
                invalid += 1
                continue
            valid.append(value)
        if valid:
            ordered = sorted(valid)
            entry: dict[str, Any] = {
                'n': len(valid),
                'mean': round(mean(valid), 3),
                'median': round(median(valid), 3),
            }
            if col in TIMING_COLUMNS and len(valid) >= 3:
                entry['p95'] = round(_percentile(ordered, 0.95), 3)
            metrics[col] = entry

    if rtfs:
        metrics['synthesis_rtf'] = {
            'n': len(rtfs),
            'mean': round(mean(rtfs), 3),
            'median': round(median(rtfs), 3),
        }

    return {
        'rows': len(rows),
        'failures': failures,
        'invalid_values': invalid,
        'metrics': metrics,
    }


def summarize_csv(csv_path: Path) -> dict[str, Any]:
    with csv_path.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        columns = set(reader.fieldnames or [])
        missing = CORE_REQUIRED_COLUMNS - columns
        if missing:
            raise ValueError('CSV is missing expected columns: ' + ', '.join(sorted(missing)))
        rows = list(reader)

    if not rows:
        raise ValueError('No user ratings available; no metrics to compute.')

    seen_trials: set[str] = set()
    duplicate_trials: list[str] = []
    if 'trial_id' in columns:
        for row in rows:
            tid = (row.get('trial_id') or '').strip()
            if tid:
                if tid in seen_trials:
                    duplicate_trials.append(tid)
                seen_trials.add(tid)

    overall = _summarize_group(rows, columns)
    by_condition: dict[str, dict[str, Any]] = {}
    if 'condition' in columns:
        grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in rows:
            cond = (row.get('condition') or 'unspecified').strip() or 'unspecified'
            grouped[cond].append(row)
        for cond, group_rows in sorted(grouped.items()):
            by_condition[cond] = _summarize_group(group_rows, columns)

    return {
        'overall': overall,
        'by_condition': by_condition,
        'duplicate_trial_ids': duplicate_trials,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description='Summarize actual EchoPersona evaluation CSV data.')
    parser.add_argument('csv_path', type=Path)
    args = parser.parse_args()
    try:
        report = summarize_csv(args.csv_path)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    overall = report['overall']
    print(f'Observed rows: {overall["rows"]} (reported failures: {overall["failures"]})')
    if report['duplicate_trial_ids']:
        print(f'Warning: duplicate trial_id entries detected: {len(report["duplicate_trial_ids"])}')
    for col, stats in overall['metrics'].items():
        extra = f'; p95={stats["p95"]:.3f}' if 'p95' in stats else ''
        print(f'  {col}: n={stats["n"]}; exploratory mean={stats["mean"]:.3f}; median={stats["median"]:.3f}{extra}')
    if overall['invalid_values']:
        print(f'Ignored invalid/non-finite/out-of-range values: {overall["invalid_values"]}')

    if len(report['by_condition']) > 1 or (len(report['by_condition']) == 1 and 'unspecified' not in report['by_condition']):
        print('\nBy condition:')
        for cond, cdata in report['by_condition'].items():
            print(f'  [{cond}] rows={cdata["rows"]}, failures={cdata["failures"]}')
            for col, stats in cdata['metrics'].items():
                print(f'    {col}: n={stats["n"]}; mean={stats["mean"]:.3f}; median={stats["median"]:.3f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
