"""Backup speech models: a model that fails to load/download falls back to the next one.
Fakes only: no model is downloaded and nothing is written outside tmp_path."""
import sys
import types
from types import SimpleNamespace

import pytest

from app import offline, server
from app import transcribe as t
from app.config import model_chain, settings
from app.detector import Detector
from app.transcript import Segment

from .test_incremental import BurstTranscriber, inc, make_wav


@pytest.fixture
def intel(monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "faster")
    monkeypatch.setattr(settings, "whisper_model", None)
    monkeypatch.setattr(settings, "final_model", None)
    monkeypatch.setattr(settings, "background_transcribe", True)
    monkeypatch.setattr(settings, "background_chunk_seconds", 10)
    monkeypatch.setattr(settings, "background_search_seconds", 3)


class Loader:
    """Stand-in for faster_whisper.WhisperModel: the names in `broken` fail to load."""
    broken: set = set()
    loaded: list = []

    def __init__(self, model, **kw):
        if model in Loader.broken:
            raise OSError(f"cannot download {model}")
        Loader.loaded.append(model)
        self.name = model

    def transcribe(self, audio, **kw):
        return iter([SimpleNamespace(start=0, end=1, text=f" from {self.name}",
                                     no_speech_prob=0.0)]), None


@pytest.fixture
def fake_faster(monkeypatch):
    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = Loader
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    Loader.broken, Loader.loaded = set(), []
    return Loader


# ------------------------------------------------------------------- the chains

def test_model_chain_puts_a_custom_model_first_and_drops_duplicates():
    assert model_chain("large-v3", ["large-v3-turbo", "small.en"]) == [
        "large-v3", "large-v3-turbo", "small.en"]
    assert model_chain("small.en", ["small.en", "base.en"]) == ["small.en", "base.en"]


def test_intel_chains(intel):
    assert [m for _, m in t.live_chain()] == ["small.en", "base.en"]
    assert [m for _, m in t.final_chain()] == ["large-v3-turbo", "distil-large-v3", "small.en"]
    assert {e for e, _ in t.final_chain()} == {"faster"}


def test_custom_model_comes_first_then_the_defaults(intel, monkeypatch):
    monkeypatch.setattr(settings, "final_model", "large-v3")
    assert [m for _, m in t.final_chain()] == [
        "large-v3", "large-v3-turbo", "distil-large-v3", "small.en"]


def test_apple_silicon_chain_adds_faster_whisper_only_if_installed(monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(settings, "whisper_model", None)
    monkeypatch.setattr(t, "_has", lambda m: False)
    assert t.live_chain() == [("mlx", "mlx-community/whisper-large-v3-turbo")]
    monkeypatch.setattr(t, "_has", lambda m: True)
    assert t.live_chain() == [("mlx", "mlx-community/whisper-large-v3-turbo"),
                              ("faster", "small.en"), ("faster", "base.en")]


# ------------------------------------------------------------------- live

def test_live_falls_back_to_the_next_model(intel, fake_faster):
    fake_faster.broken = {"small.en"}
    tr = t.make_transcriber()
    assert (tr.model_name, tr.is_backup) == ("base.en", True)


def test_live_primary_is_not_a_backup(intel, fake_faster):
    tr = t.make_transcriber()
    assert (tr.model_name, tr.is_backup) == ("small.en", False)


def test_live_all_models_failing_raises_the_first_error(intel, fake_faster):
    fake_faster.broken = {"small.en", "base.en"}
    with pytest.raises(OSError, match="small.en"):
        t.make_transcriber()


def test_missing_speech_engine_stays_an_import_error(intel, monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    with pytest.raises(ImportError):
        t.make_transcriber()


def test_mlx_failure_falls_back_to_faster_whisper(fake_faster, monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(settings, "whisper_model", None)
    monkeypatch.setattr(t, "_has", lambda m: True)

    def broken(*a, **k):
        raise MemoryError("out of memory")

    monkeypatch.setattr(t, "MLXWhisperTranscriber", broken)
    tr = t.make_transcriber()
    assert (tr.model_name, tr.is_backup) == ("small.en", True)


def test_mlx_failure_without_faster_whisper_fails_as_before(monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(settings, "whisper_model", None)
    monkeypatch.setattr(t, "_has", lambda m: False)

    def broken(*a, **k):
        raise OSError("no internet")

    monkeypatch.setattr(t, "MLXWhisperTranscriber", broken)
    with pytest.raises(OSError, match="no internet"):
        t.make_transcriber()


def test_hub_shows_the_backup_note_and_clears_it(intel):
    hub = server.Hub()
    hub.note_model(SimpleNamespace(model_name="base.en", is_backup=True))
    assert hub.status["model_note"] == "Using backup model (base.en)"
    hub.note_model(SimpleNamespace(model_name="small.en", is_backup=False))
    assert hub.status["model_note"] is None


# ------------------------------------------------------------ after the service

def _whole(failing):
    """transcribe_full stand-in that fails for the models in `failing`."""
    used = []

    def full(path, model, language="en", prompt="", engine="mlx", threads=0):
        used.append(model)
        if model in failing:
            raise OSError(f"cannot load {model}")
        return [Segment(0, 1, f"by {model}")]
    return full, used


def test_whole_file_pass_falls_back_down_the_chain(tmp_path, intel, monkeypatch):
    full, used = _whole({"large-v3-turbo"})
    monkeypatch.setattr(offline, "transcribe_full", full)
    segs = offline.transcribe_with_settings(make_wav(tmp_path / "a.wav"))
    assert used == ["large-v3-turbo", "distil-large-v3"]
    assert (segs.model, segs.backup) == ("distil-large-v3", True)
    assert [s.text for s in segs] == ["by distil-large-v3"]


def test_whole_file_pass_all_failing_raises_the_first_error(tmp_path, intel, monkeypatch):
    full, _ = _whole({"large-v3-turbo", "distil-large-v3", "small.en"})
    monkeypatch.setattr(offline, "transcribe_full", full)
    with pytest.raises(OSError, match="large-v3-turbo"):
        offline.transcribe_with_settings(make_wav(tmp_path / "a.wav"))


def test_primary_model_is_not_a_backup(tmp_path, intel, monkeypatch):
    full, _ = _whole(set())
    monkeypatch.setattr(offline, "transcribe_full", full)
    segs = offline.transcribe_with_settings(make_wav(tmp_path / "a.wav"))
    assert (segs.model, segs.backup) == ("large-v3-turbo", False)


def test_outputs_say_when_a_backup_model_was_used(bible, quotes, tmp_path, intel):
    class Used(list):
        model, backup = "small.en", True

    files = offline.post_service(tmp_path / "a.wav", tmp_path / "x", Detector(bible, quotes),
                                 transcribe=lambda p: Used([Segment(0, 1, "hello")]))
    assert "small.en" in files[".model.txt"].read_text()


def test_outputs_are_unchanged_with_the_primary_model(bible, quotes, tmp_path, intel):
    files = offline.post_service(tmp_path / "a.wav", tmp_path / "x", Detector(bible, quotes),
                                 transcribe=lambda p: [Segment(0, 1, "hello")])
    assert ".model.txt" not in files


def test_chunk_transcriber_falls_back_and_names_its_model(intel, fake_faster):
    fake_faster.broken = {"large-v3-turbo"}
    chunk = offline.make_chunk_transcriber(2)
    assert (chunk.model, chunk.backup) == ("distil-large-v3", True)


# ------------------------------------------- background progress stays one model

def _progress_with(wav, model):
    inc(wav, BurstTranscriber(), key=offline.state_key(model)).advance()


def test_state_key_includes_the_model(intel):
    assert offline.state_key("a") != offline.state_key("b")
    assert offline.state_key() == offline.state_key("large-v3-turbo")


def test_tail_continues_with_the_backup_model_the_worker_used(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _progress_with(wav, "distil-large-v3")
    tail = BurstTranscriber()
    tail.model, tail.backup = "distil-large-v3", True
    seen = []
    monkeypatch.setattr(offline, "_load_chunker",
                        lambda model, threads, batched: seen.append(model) or tail)
    monkeypatch.setattr(offline, "transcribe_full",
                        lambda *a, **k: pytest.fail("whole file pass; progress was usable"))
    segs = offline.transcribe_with_settings(wav)
    assert seen == ["distil-large-v3"]
    assert segs.model == "distil-large-v3" and segs.backup
    assert 0 < sum(sec for sec, _ in tail.calls) < 40  # only the tail


def test_tail_never_mixes_models_when_the_primary_fails_to_load(tmp_path, intel, monkeypatch):
    """Progress was made with the primary; at Stop the primary no longer loads. The backup
    must not finish it (two models in one transcript): do the whole file instead."""
    wav = make_wav(tmp_path / "a.wav")
    _progress_with(wav, "large-v3-turbo")
    wrong = BurstTranscriber()
    wrong.model, wrong.backup = "distil-large-v3", True
    monkeypatch.setattr(offline, "make_chunk_transcriber", lambda threads, batched=False: wrong)
    monkeypatch.setattr(offline, "transcribe_full",
                        lambda *a, **k: [Segment(0, 1, f"whole by {a[1]}")])
    segs = offline.transcribe_with_settings(wav)
    assert not wrong.calls
    assert [s.text for s in segs] == ["whole by large-v3-turbo"]


def test_worker_that_fell_back_saves_progress_under_the_backup_key(tmp_path, intel, monkeypatch):
    from app import incremental
    wav = make_wav(tmp_path / "a.wav")
    chunker = BurstTranscriber()
    chunker.model, chunker.backup = "small.en", True
    ppids = iter([1, 1, 1, 1])  # the parent "dies" after a few passes
    monkeypatch.setattr(incremental.os, "getppid", lambda: next(ppids, 2))
    incremental.run_worker(wav, make_chunker=lambda threads, batched: chunker, poll_seconds=0)
    assert inc(wav, BurstTranscriber(), key=offline.state_key("small.en")).done > 0
    assert inc(wav, BurstTranscriber(), key=offline.state_key("large-v3-turbo")).done == 0


# ------------------------------------------------------------------ installer

def test_models_to_download_for_each_engine(monkeypatch):
    assert t.models_to_download("intel") == [
        ("faster", "small.en"), ("faster", "base.en"),
        ("faster", "large-v3-turbo"), ("faster", "distil-large-v3")]
    assert t.models_to_download("intel-old") == t.models_to_download("intel")
    monkeypatch.setattr(t, "_has", lambda m: False)
    assert t.models_to_download("mlx") == [("mlx", "mlx-community/whisper-large-v3-turbo")]
    monkeypatch.setattr(t, "_has", lambda m: True)
    assert t.models_to_download("mlx") == [("mlx", "mlx-community/whisper-large-v3-turbo"),
                                           ("faster", "small.en")]


def test_download_script_warns_and_continues(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "download_models", Path(__file__).parent.parent / "scripts" / "download_models.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    done = []

    def fetch(engine, model):
        if model == "base.en":
            raise OSError("offline")
        done.append(model)

    assert mod.main(["intel"], fetch=fetch) == 0
    # (the ONNX paraphrase model comes last on Intel; see test_semantic_onnx.py)
    assert done == ["small.en", "large-v3-turbo", "distil-large-v3", "BAAI/bge-small-en-v1.5"]
    assert "base.en" in capsys.readouterr().out
