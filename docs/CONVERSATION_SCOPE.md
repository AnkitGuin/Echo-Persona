# Conversational release scope and reconciliation

Prepared: 23 December 2026.

This document distinguishes the existing EchoPersona TTS MVP from the conversational speech-to-speech release specified in `further_tasks.md` and reconciles the original exclusions in `instructions.md`.

## 1. Existing TTS MVP vs. conversational release

| Area | Original TTS MVP (`instructions.md`) | Conversational release (`further_tasks.md`) |
|---|---|---|
| Core interaction | Typed text -> single or A/B synthetic speech | Push-to-talk speech or typed text -> multi-turn supportive reply -> authorized-voice speech |
| Context use | Static optional communication-style summary | Ordered recent-turn conversation window, provisional context/delivery state, and reviewed persona facts |
| Delivery selection | Single-message phrase heuristic + manual override | Recent-turn context + reply-aware delivery plan, tone-shift responsiveness, policy caps, calmer mode, and manual override |
| Speech recognition | Out of scope | Optional local ASR adapter + editable transcript review before submission (typed input always available) |
| Dialogue generation | Out of scope | Local/offline-first conversation backend protocol, reviewed non-LLM fallback, and explicit opt-in cloud guard |
| Safety / policy | Voice consent and synthetic-audio disclosure | Written behavior policy, input/output policy checks, prompt-injection isolation, and deterministic reviewed fallback |
| History persistence | None | Optional, disabled by default, requires explicit opt-in and separate save-history consent |

## 2. Reconciled exclusions

The original MVP excluded "voice agents" to keep the first build focused on reference-conditioned TTS. For the conversational release, that exclusion is replaced by explicit release boundaries:

- **In scope (first conversational release):**
  - Single trusted user on `127.0.0.1` (localhost only).
  - English language, push-to-talk recording with editable transcript confirmation, and always-available typed input.
  - One active voice profile and linked persona per conversation session.
  - Multi-turn session memory with dynamic turn-by-turn wording and spoken-delivery adaptation (including clear shifts such as joyful to motivating).
  - Explicit AI-simulation and synthetic-audio disclosure, playback stop/retry/new-conversation controls, and deliberate deletion controls.
- **Still explicitly excluded (deferred or prohibited):**
  - Continuous always-on listening, wake words, or full-duplex interruptions.
  - Multi-language support before verified ASR + TTS parity.
  - Public internet hosting, multi-user accounts, or unauthenticated network exposure.
  - Foundation model training or fine-tuning.
  - Clinical, therapeutic, diagnostic, emergency-response, or identity-verification claims.
  - Deception, caller spoofing, watermark removal, or unauthorized voice cloning.
  - Fabricated participant ratings or silent transfer of private data to cloud providers.

## 3. Target operating assumptions

- **Supported language:** English (`en`).
- **Expected session length:** 10–30 conversational turns per session, with bounded recent-turn context and bounded in-memory audio buffers.
- **Approximate demonstration duration:** 3–5 minutes covering disclosure, enrollment, multi-turn typed/voice exchange with a clear tone shift, transcript correction, and data clearing.
- **Budget and inference default:** Local-first (`demo`, `test`, or `live_local`) requiring zero paid API keys; hosted inference is disabled by default (`ALLOW_CLOUD_ASR=false`, `ALLOW_CLOUD_CHAT=false`, `ALLOW_CLOUD_TTS=false`).
