"""Environment diagnostics; never downloads weights unless --live-tts is explicitly passed."""
from __future__ import annotations

import argparse
import importlib.util
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from echopersona.backends.chat_backend import build_chat_backend
from echopersona.backends.chatterbox_backend import ChatterboxBackend
from echopersona.backends.local_asr import LocalWhisperASRBackend
from echopersona.config import Settings
from echopersona.services.generation import generate
from echopersona.storage.local_store import ProfileStore


def _torch_device_summary() -> str:
    if not importlib.util.find_spec('torch'):
        return 'torch not installed in this environment'
    try:
        import torch
        cuda = torch.cuda.is_available()
        mps = hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()
        gpu_name = torch.cuda.get_device_name(0) if cuda else 'none'
        return f'torch {torch.__version__} | CUDA={cuda} ({gpu_name}) | MPS={mps}'
    except Exception as exc:
        return f'torch probe failed: {type(exc).__name__}'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--live-tts', action='store_true', help='Explicitly load large model weights and synthesize')
    parser.add_argument('--profile-id', help='Your consenting locally saved profile ID; required for live mode')
    args = parser.parse_args()

    s = Settings.from_env()
    print('EchoPersona runtime diagnostics')
    print('Python:', platform.python_version(), '| OS:', platform.platform())
    print('PyTorch / accelerator:', _torch_device_summary())
    print('Mode:', s.mode, '| TTS device:', s.device, '| ASR backend:', s.asr_backend, '| Chat backend:', s.chat_backend)
    print(
        'Cloud opt-ins:',
        f'ASR={s.allow_cloud_asr}, Chat={s.allow_cloud_chat}, TTS={s.allow_cloud_tts}',
        '| Save history:', s.save_conversation_history,
    )
    print('Chatterbox installed?', bool(importlib.util.find_spec('chatterbox')))
    print('faster-whisper installed?', bool(importlib.util.find_spec('faster_whisper')))
    print('ASR status:', LocalWhisperASRBackend(s.asr_model, s.asr_device).health_check())
    if s.chat_backend != 'hosted_openai' or s.allow_cloud_chat:
        print('Chat status:', build_chat_backend(s).health_check())
    else:
        print('Chat status: hosted_openai selected but ALLOW_CLOUD_CHAT=false (blocked by policy).')
    print('Model weights are never downloaded by ordinary diagnostics.')

    if not args.live_tts:
        print('Next: streamlit run app.py (demo mode), or opt in with --live-tts --profile-id ID')
        return 0
    if not args.profile_id:
        parser.error('--live-tts requires --profile-id for a consent-confirmed locally saved voice')

    print('Opt-in live inference: the installed model may download large weights. Audio stays local for model inference.')
    try:
        result = generate(
            ProfileStore(s.data_dir),
            ChatterboxBackend(s.device),
            args.profile_id,
            'This is an experimental synthetic speech test.',
            'neutral',
            0.5,
            'live_local',
            s.max_text_chars,
        )
    except Exception as exc:
        print('Live smoke test FAILED:', str(exc))
        return 1
    print(
        'Live smoke test PASS. Samples validated. Duration:',
        round(result.duration_seconds, 2),
        'Inference seconds:',
        result.elapsed_seconds,
        'Backend:',
        result.backend,
    )
    print('Output was not saved; transcript/audio not logged.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
