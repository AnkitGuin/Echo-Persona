# Troubleshooting

**`ModuleNotFoundError: streamlit` or `soundfile`** — Activate `.venv`, install `pip install -r requirements-dev.txt`, and launch `streamlit run app.py`.

**No audio in `demo` mode** — Intentional. Demo mode lets you test voice enrollment, personas, policy checks, and multi-turn text conversation without downloading speech weights. Switch to `live_local` with an authorized voice profile for real speech, or `APP_MODE=test` for deterministic tone fixtures.

**`chatterbox-tts` missing (`live_local` TTS disabled)** — Use a dedicated Python 3.11 environment and run `pip install -r requirements-live.txt`. Confirm your PyTorch/CUDA setup before downloading weights.

**Microphone unavailable, denied, or silent** — Grant browser microphone permission for `http://127.0.0.1:8501`, select the correct input device in OS sound settings, and hold push-to-talk for at least 0.4 seconds. Typed input remains available at all times even if the microphone or ASR backend fails.

**`faster-whisper` missing (`ASR_BACKEND=local_whisper`)** — Install `pip install -r requirements-asr.txt`, or set `ASR_BACKEND=none` (typed-only) or `ASR_BACKEND=fake` (deterministic testing).

**Echo / feedback loop during microphone tests** — Use headphones during push-to-talk testing so speaker playback is not captured by the microphone. Click **Stop playback** before recording a new turn.

**Ollama not reachable (`CHAT_BACKEND=ollama`)** — Start Ollama locally (`ollama serve`) and ensure `CHAT_MODEL` (e.g. `llama3.2:3b`) is pulled, or switch `CHAT_BACKEND=fallback` for the offline reviewed local baseline.

**`PermissionError` on hosted chat or non-localhost `CHAT_BASE_URL`** — Cloud inference is disabled by default. Only if you intentionally accept remote data transfer, set `ALLOW_CLOUD_CHAT=true` and `CLOUD_CHAT_API_KEY` in your local ignored `.env`.

**`CHAT_BACKEND` or TTS timeout / out of memory** — Lower `CHAT_MAX_REPLY_CHARS`, unload unused models, switch `TTS_DEVICE=cpu` or `ASR_DEVICE=cpu`, and verify available RAM/VRAM with `python scripts/check_environment.py`.

**Audio upload rejected** — Voice references accept 1–30s WAV/FLAC/OGG/supported MP3 (normalized to 24 kHz mono); microphone conversation turns accept 0.4–60s (normalized to 16 kHz mono). Avoid silent or heavily clipped recordings.

**Corrupt profile, persona, or session metadata** — Invalid files are skipped on list views with recoverable errors and can be removed cleanly via **Privacy & data -> Delete all local EchoPersona data**.
