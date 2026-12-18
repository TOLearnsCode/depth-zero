import hashlib
import re

import numpy as np
import pytest

from app.bible import Bible, create_db
from app.quotes import QuoteMatcher

from .fixture_verses import VERSES


@pytest.fixture(autouse=True)
def _export_dir(tmp_path, monkeypatch):
    """Never write service folders into the real ~/Documents from tests."""
    from app.config import settings
    monkeypatch.setattr(settings, "export_dir", tmp_path / "exports")
    monkeypatch.setattr(settings, "test_dir", tmp_path / "test-recordings")
    # ...nor save a ProPresenter connection into the real data/ folder.
    monkeypatch.setattr(settings, "transcribe_dir", tmp_path / "transcribe-uploads")
    monkeypatch.setattr(settings, "words_path", tmp_path / "words.json")
    monkeypatch.setattr(settings, "propresenter_config_path", tmp_path / "propresenter.json")
    monkeypatch.setattr(settings, "backgrounds_dir", tmp_path / "backgrounds")
    monkeypatch.setattr(settings, "display_config_path", tmp_path / "display.json")
    monkeypatch.setattr(settings, "audio_config_path", tmp_path / "audio.json")
    # The TestClient counts as this Mac (tests of other devices override it).
    from app import server
    monkeypatch.setattr(server, "_local", lambda conn: True)
    # ...and never shell out to system_profiler / ps from a test run's timing report.
    from app import testrun
    monkeypatch.setattr(testrun, "_run", lambda cmd, timeout=10.0: "")


@pytest.fixture(autouse=True)
def fake_sd(monkeypatch):
    """Never open the real sound hardware in tests: a fake sounddevice with a built-in mic and
    a desk interface. Tests change `fake_sd.devices` / `.level` / `.open_error`."""
    from app import audio
    from .fake_sd import FakeSD
    fake = FakeSD()
    monkeypatch.setattr(audio, "_sd", lambda: fake)
    return fake


@pytest.fixture(scope="session")
def bible(tmp_path_factory) -> Bible:
    path = tmp_path_factory.mktemp("db") / "bible.sqlite"
    create_db(path, VERSES, "KJV")
    return Bible(path)


@pytest.fixture(scope="session")
def quotes(bible) -> QuoteMatcher:
    return QuoteMatcher(bible)


class HashEmbedder:
    """Deterministic bag-of-words embedder standing in for bge-small in tests."""

    dim = 256

    def encode(self, texts):
        out = np.zeros((len(texts), self.dim), dtype="float32")
        for i, t in enumerate(texts):
            t = t.split(": ", 1)[-1] if t.startswith("Represent") else t
            for w in re.findall(r"[a-z]+", t.lower()):
                if len(w) > 3:
                    out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return out


@pytest.fixture
def embedder():
    return HashEmbedder()
