# Architecture

```mermaid
flowchart TD
    MIC[Push-to-talk audio] --> CAUD[audio/conversation_audio.py]
    CAUD --> TX[services/transcription.py]
    TX --> ASR[ASRBackend: LocalWhisper / Fake]
    ASR --> REV[Editable transcript review]
    TYPE[Typed input] --> ORCH[services/orchestrator.py]
    REV --> ORCH
    ORCH --> POL[services/policy.py]
    ORCH --> STATE[services/conversation_state.py]
    ORCH --> MEM[services/memory.py + PersonaStore]
    ORCH --> CONV[services/conversation.py]
    CONV --> CHAT[ChatBackend: Fallback / Ollama / Transformers / Opt-in Hosted]
    CONV --> POL
    STATE --> DELIV[services/emotion.py DeliveryPlan]
    POL --> DELIV
    DELIV --> GEN[services/generation.py]
    STORE[storage/local_store.py] --> GEN
    GEN --> TTS[TTSBackend: Chatterbox / Fake]
    TTS --> PLAY[Single-slot playback + Stop + Retry audio]
```

## Module responsibilities

- **`models.py`**: Pure typed domain contracts (`ConversationMessage`, `ConversationSession`, `ConversationState`, `DeliveryPlan`, `TranscriptionRequest/Result`, `ConversationRequest/Reply`, `PersonaProfile`, `MemoryItem`, `PolicyDecision`, `TurnResult`, `SynthesisRequest/Result`) with zero Streamlit or ML imports.
- **`config.py`**: Validated environment configuration including ASR/chat/TTS limits, per-stage cloud transfer opt-ins (`ALLOW_CLOUD_ASR`, `ALLOW_CLOUD_CHAT`, `ALLOW_CLOUD_TTS`, all `false` by default), and optional persistence caps.
- **`privacy.py`**: Secret/path redaction, per-stage cloud opt-in guards, and structured data-flow inventory.
- **`audio/validation.py` & `audio/conversation_audio.py`**: Separate validation pipelines for 24 kHz voice references (1–30s) and 16 kHz microphone turns (0.4–60s) with metadata bounds and antiphase stereo protection.
- **`backends/`**: Protocol-separated adapters for TTS (`chatterbox_backend.py`, `fake_backend.py`), ASR (`local_asr.py`, `fake_asr.py`), and Chat (`chat_backend.py`, `fake_chat.py`), with lazy imports, thread locks, and classified errors (`errors.py`).
- **`services/`**:
  - `policy.py`: Input and output safety/identity policy checks, prompt-injection sanitization, and deterministic reviewed fallback responses.
  - `conversation_state.py`: Turn-ID versioned recent-turn topic/goal and delivery-intent tracking that adapts immediately to clear tone shifts (e.g. joyful -> motivating), stays steady on ambiguous short replies, and ignores assistant wording to prevent self-reinforcing loops.
  - `emotion.py`: Preserves Speech Studio's `plan()` and adds `plan_conversational_delivery()`, separating desired delivery from backend-supported controls and available authorized speaker references.
  - `memory.py`: Bounded conversation-aware JSON importer (demoting imported `system` roles to untrusted data) and approved-fact lexical selection with contradiction warnings.
  - `conversation.py`: Server-controlled prompt assembly, token budgeting, sentence-boundary trimming, speech formatting, and bounded transient-timeout retry.
  - `transcription.py`: Deduplicated ASR orchestration with silence-hallucination suppression and transcript edit tracking.
  - `orchestrator.py`: Turn state machine, request-ID idempotency, cancellation/late-result discard, retry-audio reuse, bounded session audio cache, and session isolation.
- **`storage/`**:
  - `local_store.py`: Authorized voice profiles and reference WAVs (`DATA_DIR/profiles/<id>/`).
  - `persona_store.py`: Versioned persona profiles and reviewed facts (`DATA_DIR/personas/<id>.json`), with graceful unlinking if a voice profile is deleted.
  - `conversation_store.py`: Optional persisted sessions (`DATA_DIR/conversations/<id>.json`), strictly disabled unless both config opt-in and per-session consent are enabled.
- **`ui/` + `app.py`**: Presentation-only Streamlit views preserving all 6 original MVP pages plus `Conversation` and `Personas & memory`.
