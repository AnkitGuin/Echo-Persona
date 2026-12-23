from pathlib import Path
from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parents[2] / 'app.py')


def test_streamlit_app_renders_all_views_without_exceptions(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('APP_MODE', 'demo')
    monkeypatch.setenv('CHAT_BACKEND', 'fallback')
    monkeypatch.setenv('ASR_BACKEND', 'fake')

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    pages = [
        'Start here',
        'Conversation',
        'Voice profiles',
        'Personas & memory',
        'Conversation context',
        'Speech studio',
        'Compare & evaluate',
        'Privacy & data',
    ]
    for page in pages:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, f'Exception rendering page {page}: {at.exception}'
