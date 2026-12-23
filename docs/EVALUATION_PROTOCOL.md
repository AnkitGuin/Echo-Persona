# Evaluation protocol and honest reporting

## 1. Automated & manual acceptance checklist

- [x] Run model-independent automated test suite (`python -m pytest -q`) covering audio validation, ASR deduplication, policy guardrails, multi-turn tone shifts, persona/memory isolation, orchestration retries/cancellation, privacy redaction, evaluation summaries, and Streamlit UI rendering.
- [x] Verify `python -m pip check`, `python -m compileall -q app.py src scripts tests`, and `python scripts/check_environment.py`.
- [ ] On the target demo machine with an authorized voice recording: enroll a clean 10–20s WAV, switch to `live_local`, and verify repeatable reference-conditioned speech (Gate B).
- [ ] Verify microphone permissions, push-to-talk recording, editable transcript review, silence/noise retry, and typed fallback in the presentation browser (Gate G).
- [ ] Run a complete 10-turn spoken/typed exchange including the joyful -> motivating tone shift, ambiguous short reply ("okay"), and manual delivery override; listen for audible delivery shifts without unwanted speaker-identity drift.
- [ ] Verify `Stop playback` stops audio and does not auto-restart on Streamlit reruns; verify `Retry audio` re-synthesizes without duplicating turns.
- [ ] Verify urgent supportive policy text stays visible when audio is disabled or fails.
- [ ] Verify `New conversation` and `Delete all` clear context and local storage cleanly.

## 2. Controlled research evaluation design (requires ethics approval & informed consent)

Focus claims on **usability, perceived voice resemblance, delivery appropriateness, contextual continuity, and latency** — never clinical efficacy or grief treatment.

1. **Fixed scripted test set:** Include short neutral messages, multi-turn tone shifts (joyful -> motivating, excited -> disappointed, distressed -> practical planning, reflective -> celebratory), and ambiguous follow-ups ("okay").
2. **Conditions (counterbalanced & blinded where feasible):**
   - `neutral_baseline`: neutral reference + default expressiveness.
   - `manual_delivery`: user-selected delivery + matched reference when available.
   - `latest_message_only` vs. `context_recent_turn`: compare single-turn planning against recent-turn `ConversationState` planning on identical scripts and fixed TTS settings.
   - `persona_disabled` vs. `persona_enabled`: compare replies with and without approved persona facts.
3. **Separate text vs. audio ratings:** Rate reply-text suitability and spoken-delivery suitability separately so strong wording cannot mask weak audible adaptation.
4. **ASR & timing metrics:**
   - Compute ASR Word Error Rate (WER) via `scripts/summarize_ratings.py` (`compute_wer`, documented lowercase punctuation-stripped normalization) and inspect name/meaning errors separately.
   - Separate user transcript-review time from system processing time (`asr_seconds`, `chat_seconds`, `tts_seconds`, total `latency_seconds`, `audio_duration_seconds`, and synthesis RTF = `tts_seconds / audio_duration_seconds`).
   - Report medians, p95 where sample size permits, failure counts, and sample counts.
5. **Reproducible export:** Export session ratings explicitly via the **Compare & evaluate** CSV download button (matching `docs/ratings_template.csv`), using pseudonymous participant IDs only. Analyze with:
   ```bash
   python scripts/summarize_ratings.py path/to/real_collected_ratings.csv
   ```
   Never fabricate participant ratings. Report small-sample limits, familiarity effects, microphone variance, order effects, and stochastic variation honestly.
