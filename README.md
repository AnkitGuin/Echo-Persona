# EchoPersona

**Consent-first local expressive TTS and supportive speech-to-speech application.**

EchoPersona is an AI simulation that speaks through an authorized familiar voice. Internally, it uses a modular cascade of speech recognition (ASR), policy-checked multi-turn conversation with dynamic delivery planning, and reference-conditioned text-to-speech (TTS). It is experimental supportive software — **not** the original person, **not** a clinical or emergency service, and **not** a speaker identity verifier.

## Implementation status (honest accounting)

| Capability | Status | Notes |
|---|---|---|
| Streamlit localhost UI (8 views) | Implemented & UI-smoke-tested | Preserves all 6 MVP views + adds `Conversation` and `Personas & memory` |
| Consent-gated local voice profiles & emotion reference bank | Implemented & tested | 1–30s WAV/FLAC/OGG/MP3 normalized to 24 kHz mono; includes `motivating` label |
| Typed + push-to-talk conversation loop | Implemented & tested with fakes | Push-to-talk (`st.audio_input`), editable transcript review, always-available typed fallback |
| Recent-turn context & adaptive delivery (`conversation_state.py` + `emotion.py`) | Implemented & tested | Handles clear tone shifts (e.g., joyful -> motivating), steady ambiguous replies ("okay"), sarcasm/negation/quotes, calmer mode, and manual override |
| Conversation policy & reviewed fallback (`policy.py`) | Implemented & tested | Input/output checks, prompt-injection isolation, distress/escalation guardrails without hardcoded unverified numbers |
| Personas, approved facts & conversation-aware JSON import | Implemented & tested | Pending -> approved workflow, `user`/`represented_speaker` scopes, untrusted `system` role demotion, graceful voice unlinking |
| Optional consented conversation history storage | Implemented & tested | Disabled by default (`SAVE_CONVERSATION_HISTORY=false`); requires config + per-session consent |
| Turn orchestration, retry-audio, cancellation & bounded caches | Implemented & tested | Partial-success preservation (reply text stays visible if TTS fails), single playback slot + Stop button |
| Privacy redaction & per-stage cloud opt-out guards | Implemented & tested | `ALLOW_CLOUD_ASR/CHAT/TTS` all `false` by default; secrets & paths redacted |
| Live Chatterbox TTS & authorized human voice evaluation | Adapter implemented; **awaiting human recordings & live model run** | Optional `requirements-live.txt` (Python 3.11 recommended) |
| Live `faster-whisper` ASR & Ollama/Transformers LLM benchmarks | Adapters implemented; **awaiting live model weights & human speech tests** | Optional `requirements-asr.txt` / `requirements-chat.txt` or local Ollama |
| Human-subject listening & conversation evaluation | Scaffolding & CSV summarizer ready; **no participant data collected yet** | `docs/ratings_template.csv`, explicit CSV export, `scripts/summarize_ratings.py` |

## Quick start — Windows PowerShell

```powershell
cd EchoPersona
py -3.11 -m venv .venv        # or Python 3.12 for base/dev; Python 3.11 recommended for Chatterbox
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
python scripts/check_environment.py
python -m pytest -q
streamlit run app.py
```

Open **http://127.0.0.1:8501**.

### Optional local model stacks

Install only the optional backends you intend to run locally:

```powershell
# Optional local Chatterbox TTS (recommended Python 3.11):
pip install -r requirements-live.txt

# Optional local faster-whisper ASR:
pip install -r requirements-asr.txt

# Optional local Transformers chat (not needed if using default fallback or local Ollama):
pip install -r requirements-chat.txt
```

Copy `.env.example` to `.env` to configure `APP_MODE=live_local`, `CHAT_BACKEND=ollama` (with local Ollama running at `http://127.0.0.1:11434`), `ASR_BACKEND=local_whisper`, and device settings. **All cloud transfer opt-ins (`ALLOW_CLOUD_ASR`, `ALLOW_CLOUD_CHAT`, `ALLOW_CLOUD_TTS`) and history persistence (`SAVE_CONVERSATION_HISTORY`) default to `false`.**

## Testing and evaluation

```bash
python -m compileall -q app.py src scripts tests
python -m pytest -q
python scripts/check_environment.py
# Opt-in live TTS smoke test (only after enrolling an authorized voice profile):
python scripts/check_environment.py --live-tts --profile-id YOUR_PROFILE_ID
# Summarize genuine participant-collected CSV ratings:
python scripts/summarize_ratings.py path/to/collected_ratings.csv
```

## Documentation

- [docs/CONVERSATION_SCOPE.md](docs/CONVERSATION_SCOPE.md) — MVP vs. conversational release boundaries
- [docs/BEHAVIOR_POLICY.md](docs/BEHAVIOR_POLICY.md) — Supportive response rules and safety boundaries
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Cascade architecture and module responsibilities
- [docs/MODEL_NOTES.md](docs/MODEL_NOTES.md) — TTS, ASR, and chat backend integration notes and caveats
- [docs/PRIVACY_AND_SAFETY.md](docs/PRIVACY_AND_SAFETY.md) — Data-flow map, retention defaults, and deletion controls
- [docs/EVALUATION_PROTOCOL.md](docs/EVALUATION_PROTOCOL.md) — Acceptance checklist and research evaluation protocol
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — Setup, microphone, model, and runtime troubleshooting
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — Third-party libraries, models, and licenses
- [TEST_REPORT.md](TEST_REPORT.md) — Dated record of checks executed vs. deferred pending human data/live models
