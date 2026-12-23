# Third-party notices (updated 2026-12-23)

No checkpoint weights, other-party voice recordings, example voice clips, or pre-generated third-party speech samples are redistributed in this repository.

| Component | Source | Version / checkpoint | License | Use / restrictions |
|---|---|---|---|---|
| Chatterbox TTS code | https://github.com/resemble-ai/chatterbox | PyPI `chatterbox-tts==0.1.7` | MIT (per official repository/PyPI) | Optional local TTS runtime (`requirements-live.txt`); not bundled; verify transitive dependency licenses |
| Original Chatterbox checkpoint | https://huggingface.co/ResembleAI/chatterbox | `ResembleAI/chatterbox` (unpinned hosted revision) | MIT (per model card) | Downloaded on demand by local runtime; verify exact revision and license before deployment |
| faster-whisper (optional ASR) | https://github.com/SYSTRAN/faster-whisper | `>=1.1,<2` | MIT | Optional local Whisper ASR (`requirements-asr.txt`); model weights (e.g. OpenAI Whisper `base.en`, MIT) download on demand |
| Hugging Face Transformers (optional chat) | https://github.com/huggingface/transformers | `>=4.46,<5` | Apache-2.0 | Optional local causal LM adapter (`requirements-chat.txt`); check individual model checkpoint licenses separately |
| Ollama (optional external local runtime) | https://github.com/ollama/ollama | User-installed local service | MIT (runtime) | Optional localhost-only chat endpoint (`127.0.0.1:11434`); verify license of whichever local LLM weights you pull |
| Streamlit | https://github.com/streamlit/streamlit | `1.51.0` | Apache-2.0 | Local web UI |
| NumPy | https://numpy.org | `>=1.26,<3` | BSD-3-Clause | Audio arrays |
| SciPy | https://scipy.org | `>=1.12,<2` | BSD-3-Clause | Polyphase resampling |
| SoundFile / libsndfile | https://python-soundfile.readthedocs.io/ | `>=0.12.1,<0.14` | BSD-3-Clause / LGPL-2.1-or-later | Audio decoding/encoding; respect included libsndfile terms |
| python-dotenv | https://github.com/theskumar/python-dotenv | `>=1,<2` | BSD-3-Clause | Local `.env` loading |
| pytest | https://pytest.org | `>=8,<10` | MIT | Development tests only |

Resemble AI reports built-in PerTh audio watermarks in Chatterbox; this application preserves them and displays explicit AI-generated provenance on all outputs. Reconfirm exact checkpoint revisions and licenses before any distribution.
