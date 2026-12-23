# Model integration notes (updated 2026-12-23)

EchoPersona uses a modular cascade (ASR -> Conversation Model -> Reference-Conditioned TTS) behind explicit protocols so every component is independently testable and replaceable. Heavy ML packages are imported lazily and never downloaded on initial page load.

## 1. Text-to-Speech (`backends/chatterbox_backend.py`)

- **Engine:** Original English `ChatterboxTTS` (`chatterbox-tts==0.1.7`, Python 3.11 recommended).
- **Documented controls:** `audio_prompt_path`, `exaggeration`, `cfg_weight`.
- **Honest limitations:** `exaggeration` is an expressiveness scalar, **not** a guaranteed categorical selector for `motivating`, `happy`, `calm`, or `sad_reflective`. `DeliveryPlan` explicitly separates `desired_delivery` from `applied_controls` and discloses whenever a neutral reference clip fallback is used.
- **Watermarking:** Upstream Chatterbox incorporates PerTh audio watermarking; this application preserves it and exports WAV directly with visible synthetic-audio provenance.
- **Status:** Adapter unit-tested and thread-locked; **live model weights and authorized human recordings remain to be verified on target hardware (Gate B)**.

## 2. Speech Recognition (`backends/local_asr.py`)

- **Engine:** Optional local `faster-whisper` (`requirements-asr.txt`, default model `base.en`, 16 kHz mono PCM16 WAV input).
- **Honest limitations:** Whisper log-probabilities are not calibrated confidence probabilities, so `TranscriptionResult.confidence` remains `None` rather than inventing a score. A silence-hallucination guard suppresses common phantom phrases on mostly silent recordings. Temporary WAV files are deleted in `finally:` on success and failure.
- **Status:** Validation, deduplication, hallucination guard, and fake ASR integration are tested; **live `faster-whisper` accuracy/WER requires authorized human audio on target hardware (Gate G/K)**.

## 3. Conversation Model (`backends/chat_backend.py`)

- **Default (`CHAT_BACKEND=fallback`):** Reviewed local deterministic baseline (`RuleBasedFallbackChatBackend`) requiring zero model downloads; respects recent-turn state, tone shifts, and approved persona facts without fabricating memories.
- **Optional local LLM (`CHAT_BACKEND=ollama`):** Localhost-only HTTP calls to `http://127.0.0.1:11434/api/chat` (default `llama3.2:3b`); rejects non-localhost URLs unless `ALLOW_CLOUD_CHAT=true`.
- **Optional local Transformers (`CHAT_BACKEND=transformers`):** Lazy Hugging Face causal LM adapter (`requirements-chat.txt`).
- **Optional hosted API (`CHAT_BACKEND=hosted_openai`):** Strictly blocked unless `ALLOW_CLOUD_CHAT=true` and `CLOUD_CHAT_API_KEY` is provided in local env; credentials are redacted from all errors.
- **Status:** Fallback, policy integration, budgeting, retry, and opt-out guards are tested; **combined VRAM/RAM measurements with live LLM + ASR + TTS remain to be benchmarked on target hardware**.
