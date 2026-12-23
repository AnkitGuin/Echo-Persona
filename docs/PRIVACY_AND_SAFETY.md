# Privacy, consent, and safety

EchoPersona is an experimental supportive speech-to-speech and expressive TTS application using an authorized familiar voice. It is **not** the original person, **not** a clinician, **not** an emergency service, and **not** a speaker identity verifier.

## Consent boundaries

- **Voice enrollment consent:** Requires choosing own voice or an explicitly consenting adult speaker and typing the exact acknowledgement phrase (`I HAVE PERMISSION TO USE THIS VOICE`). This is a self-declared acknowledgement, not identity verification. Minors' voices and unauthorized third-party recordings are prohibited.
- **Persona memory approval:** Imported conversation candidates remain `pending` until explicitly approved. Only `approved` facts are included in prompts, and facts distinguish `user`, `represented_speaker`, and `shared_context`.
- **Save-history consent:** Separate from voice enrollment consent. Persistent conversation storage is disabled by default (`SAVE_CONVERSATION_HISTORY=false`) and additionally requires per-session opt-in in the UI.

## Data-flow and default retention map

| Data category | Default location | Default retention | Remote transfer |
|---|---|---|---|
| Microphone turn recordings | In-memory buffer + temporary WAV deleted immediately in `finally:` | Discarded immediately after transcription (success, error, or cancellation) | None (`ALLOW_CLOUD_ASR=false`) |
| Voice reference clips | `DATA_DIR/profiles/<id>/references/*.wav` | Stored locally until explicitly deleted | None |
| Conversation messages & state | In-memory session state | Session-only; cleared on New Conversation or browser reload | None (`ALLOW_CLOUD_CHAT=false`) |
| Persona preferences & facts | `DATA_DIR/personas/<id>.json` | Stored locally only on explicit creation/approval; editable and deletable | None unless hosted chat is explicitly enabled |
| Generated synthetic speech | Bounded in-memory session cache (`MAX_SESSION_AUDIO_BUFFERS=8`) | Session-only (saved to disk only when user clicks Download) | None (`ALLOW_CLOUD_TTS=false`) |
| Ratings | In-memory session state | Session-only unless user clicks Export CSV | None |
| Model weights | Local Hugging Face / PyTorch / Ollama caches outside Git | Managed by runtime cache | Public model weight download only; no private inputs sent |
| Logs & diagnostics | Redacted UI diagnostics / stderr | Ephemeral; API keys, bearer tokens, local paths, and raw message text excluded | None |

## Cloud transfer guard

Hosted inference requires explicit per-stage environment opt-in (`ALLOW_CLOUD_ASR=true`, `ALLOW_CLOUD_CHAT=true`, `ALLOW_CLOUD_TTS=true`). Setting a non-localhost `CHAT_BASE_URL` while `ALLOW_CLOUD_CHAT=false` is rejected at startup.

## Deletion scope and limits

The **Privacy & data** view supports clearing active conversation state/audio buffers, context summaries, ratings, deleting individual references, deleting a voice profile (gracefully unlinking any personas), deleting a persona and its saved sessions, or deleting all local app data (`profiles/`, `personas/`, `conversations/`). Ordinary file deletion is not forensic erasure of SSD blocks, OS backups, or files exported by the user.

## Deployment restriction

EchoPersona binds to `127.0.0.1` only and has no authentication. Do not expose it publicly without a separate authentication, authorization, TLS, and isolation design.
