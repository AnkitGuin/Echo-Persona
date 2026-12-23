from io import BytesIO
import numpy as np
import pytest
import soundfile as sf

from echopersona.audio.conversation_audio import validate_conversation_audio
from echopersona.backends.fake_asr import FakeASRBackend
from echopersona.config import Settings
from echopersona.services.transcription import TranscriptionService, confirm_transcript


def _make_wav(seconds: float = 1.5, sr: int = 24000, amplitude: float = 0.12, stereo_antiphase: bool = False) -> bytes:
    t = np.arange(int(sr * seconds), dtype=np.float32) / sr
    sig = amplitude * np.sin(2 * np.pi * 320 * t)
    data = np.column_stack((sig, -sig)) if stereo_antiphase else sig
    out = BytesIO()
    sf.write(out, data, sr, format='WAV', subtype='PCM_16')
    return out.getvalue()


def test_conversation_audio_resamples_to_16k_and_preserves_antiphase():
    wav = _make_wav(seconds=1.2, sr=24000, stereo_antiphase=True)
    checked = validate_conversation_audio(wav, 'turn.wav')
    assert checked.duration == pytest.approx(1.2, abs=0.05)
    assert any('strongest channel' in w for w in checked.warnings)
    arr, sr = sf.read(BytesIO(checked.wav_bytes))
    assert sr == 16000
    assert arr.ndim == 1


def test_conversation_audio_rejects_empty_corrupt_silent_short_long_oversized():
    with pytest.raises(ValueError, match='empty'):
        validate_conversation_audio(b'', 'a.wav')
    with pytest.raises(ValueError, match='Unable to read'):
        validate_conversation_audio(b'not-a-wav', 'a.wav')
    with pytest.raises(ValueError, match='silent'):
        validate_conversation_audio(_make_wav(seconds=1.0, amplitude=0.0001), 'silent.wav')
    with pytest.raises(ValueError, match='too short'):
        validate_conversation_audio(_make_wav(seconds=0.15), 'short.wav', min_seconds=0.4)
    with pytest.raises(ValueError, match='too long'):
        validate_conversation_audio(_make_wav(seconds=5.0), 'long.wav', max_seconds=3.0)
    with pytest.raises(ValueError, match='upload limit'):
        validate_conversation_audio(_make_wav(seconds=1.0), 'big.wav', max_mb=0)


def test_transcription_deduplicates_reruns_and_never_manufactures_confidence():
    wav = _make_wav(seconds=1.2)
    fake = FakeASRBackend(responses=['First recognized phrase', 'Should not be called twice'])
    svc = TranscriptionService(fake, Settings())

    r1 = svc.transcribe_recording(wav, 'turn.wav')
    r2 = svc.transcribe_recording(wav, 'turn.wav')
    assert r1.status == 'ok'
    assert r1.text == 'First recognized phrase'
    assert r1.confidence is None
    assert r2.text == r1.text
    assert fake.call_count == 1


def test_transcription_suppresses_silence_hallucination():
    sr = 16000
    # 90% silence + tiny click so RMS passes threshold while silence_fraction > 0.85
    arr = np.zeros(sr * 2, dtype=np.float32)
    arr[1000:2500] = 0.08 * np.sin(2 * np.pi * 400 * np.arange(1500) / sr)
    buf = BytesIO()
    sf.write(buf, arr, sr, format='WAV', subtype='PCM_16')
    fake = FakeASRBackend(responses=['Thank you.'])
    svc = TranscriptionService(fake, Settings())
    res = svc.transcribe_recording(buf.getvalue(), 'mostly_quiet.wav')
    assert res.status == 'empty'
    assert res.text == ''
    assert any('hallucination' in w.lower() for w in res.warnings)


def test_transcription_handles_backend_error_and_confirm_transcript():
    wav = _make_wav(seconds=1.0)
    failing = FakeASRBackend(fail_with=RuntimeError('decoder crash at C:\\Users\\secret\\a.wav'))
    svc = TranscriptionService(failing, Settings())
    res = svc.transcribe_recording(wav, 'turn.wav')
    assert res.status == 'error'
    assert 'C:\\Users\\secret' not in (res.error or '')

    txt, src = confirm_transcript('hello world', 'hello world')
    assert (txt, src) == ('hello world', 'voice_transcript')
    txt2, src2 = confirm_transcript('hello world', 'hello friend')
    assert (txt2, src2) == ('hello friend', 'voice_edited_transcript')
    with pytest.raises(ValueError):
        confirm_transcript('hello', '   ')
