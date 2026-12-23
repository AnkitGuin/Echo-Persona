# Implementation / testing report — 2026-10-20

## Checks actually executed in the authoring environment

- `python -m pytest -q` — **12 passed**, using fake backend and dynamically generated synthetic audio fixtures.
- `python -m compileall -q app.py src scripts tests` — **passed**; every Python module parsed/compiled.
- `python scripts/check_environment.py` — **passed**; reported Python **3.13.5**, Linux, demo mode, no Chatterbox package installed, and no checkpoint weights downloaded.
- Verified the official upstream `ChatterboxTTS.generate(text, audio_prompt_path, exaggeration, cfg_weight)` API signature through upstream published source code. This **does not** verify compatibility of the optional runtime in the authoring environment.

## Blocked / not executed

- `streamlit run app.py` — **not executed**. Streamlit is not preinstalled. Attempted `pip install streamlit==1.51.0` failed with `Temporary failure in name resolution` while accessing the package index. That result does *not* imply the pinned version is missing from PyPI; it was independently verified as published.
- Live Chatterbox synthesis — **not run**. `chatterbox-tts` is not installed; no speaker-consented personal reference recording was supplied; large model weights were not downloaded. No claims of model quality, speed, audio similarity, or emotional fidelity.
- Browser-level manual acceptance checklist — **not run**; needs Streamlit and an interactive browser in the user's machine.
- Human-subject A/B evaluation — **not run**; no participant data were created.

## Reproduction next steps

1. On a network-connected machine with **Python 3.11**, follow the Windows/macOS/Linux setup in `README.md`.
2. Run `python -m pytest -q`, then `streamlit run app.py` and manually complete `docs/EVALUATION_PROTOCOL.md`.
3. If real speech is required, install `requirements-live.txt`, create your own or adult-consented local profile, select `live_local`, and run a short English generation. Optionally run `python scripts/check_environment.py --live-tts --profile-id <ID>`.
4. Log actual failures, software revisions and genuine participant evaluations. Do not interpret the 12 model-independent passes as a successful live ML integration test.

## Maintainer re-audit — 2026-10-20

The project was reviewed again against `instructions.md`, `README.md`, and the architecture, privacy, model, evaluation, and troubleshooting notes. The source was updated to avoid substring/negated emotion cues, preserve speech when stereo downmixing would cause near-total phase cancellation, reject unsupported output sample rates/channel counts, allow deliberate deletion of corrupt profile folders, require approval before session context can influence a delivery suggestion, and validate evaluation scores before summarizing them. Context uploads are size-checked before decoding, numeric size settings must be positive, and live-generation controls are disabled when the optional backend package is missing.

- `python -m compileall -q app.py src scripts tests` — **passed**.
- Focused direct checks for emotion cue matching and deletion of corrupt profile data — **passed**.
- Focused summary-script check with valid and out-of-range values — **passed**.
- `python -m pytest -q` — **not run**: this environment has no `pytest` module. The app dependencies `soundfile`, `streamlit`, and `python-dotenv` are also absent, so the environment diagnostic and audio/UI tests cannot run here.
- Live Chatterbox synthesis and browser acceptance — **not run**; model dependencies, weights, and a consenting profile are not present.

The earlier 12-test result above belongs to the prior authoring environment and predates the re-audit regression tests. Run the full suite in the documented development environment before treating those new tests as executed.

## Conversational release implementation & verification — 2026-12-23

Implemented the model-independent conversational speech-to-speech architecture from `further_tasks.md` (Gates A, C, D, E, F including recent-turn adaptive delivery, G code/UI, H, I, J automated tests + CI, K evaluation scaffolding, and M docs) while preserving all existing MVP TTS views and contracts.

### Checks actually executed in dedicated `.venv` (Python 3.12.0, Windows 11, 16.87 GB RAM)

- `uv pip check --python .venv\Scripts\python.exe` — **passed** (46 packages compatible; `streamlit==1.51.0`, `numpy==2.5.5`, `scipy==1.18.1`, `soundfile==0.13.1`, `python-dotenv==1.2.4`, `pytest==9.2.0`).
- `.venv\Scripts\python.exe -m compileall -q app.py src scripts tests` — **passed** across all modules.
- `.venv\Scripts\python.exe -m pytest -v` — **53 passed** (16 preserved baseline tests + 37 new unit/integration tests covering domain contracts, config & cloud opt-out, secret/path redaction, 16 kHz conversation audio validation, deduplicated ASR & silence-hallucination suppression, input/output policy & benign false-alarm checks, multi-turn tone transitions including joyful -> motivating / excited -> disappointed / distressed -> practical planning / reflective -> celebratory / ambiguous "okay" / sarcasm / quotes / negation / explicit tone correction, persona & approved-fact isolation, untrusted `system`-role import demotion, opt-in conversation history storage, token budgeting & speech formatting, turn orchestration with retry-audio idempotency / cancellation / partial-success TTS failure / profile switch reset, extended ratings CSV summarizer & WER calculation, and headless Streamlit `AppTest` rendering across all 8 views).
- `.venv\Scripts\python.exe scripts/check_environment.py` — **passed** (reported Python 3.12.0, Windows 11, `demo` mode, cloud opt-ins all `False`, history persistence `False`, local reviewed chat baseline ready, optional Chatterbox and `faster-whisper` not installed).

### Deferred — awaiting human data, authorized recordings, and live model weights

- **Gate B (authorized voice enrollment & live Chatterbox TTS):** No human voice recording was supplied yet; `chatterbox-tts==0.1.7` (Python 3.11 recommended) and checkpoint weights were not installed or downloaded. Voice resemblance, audible delivery contrasts, cold/warm TTS latency, and peak VRAM/RAM remain unverified until live runs.
- **Live ASR (`faster-whisper`) & live LLM (`ollama` / `transformers`):** Optional adapters are implemented, but live WER, microphone background-noise behavior, and combined ASR + LLM + TTS memory/latency require real speech and target-machine model weights.
- **Interactive browser microphone/audio playback acceptance:** Headless `AppTest` verified all 8 views render without error, but live browser microphone permission, audio stop/playback behavior, and headphones echo prevention must be manually verified in the target browser.
- **Gate K (human participant evaluation) & Gate L (measured performance optimization):** Evaluation CSV template, export button, and condition/RTF/WER summarizer are ready; no participant ratings were fabricated or collected. Optimization is deferred until baseline live timings exist.
