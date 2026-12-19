"""Transcribing the growing recording during the service, so Stop only has a tail left.

No models: the "transcriber" reads a number off the loudness of each burst of sound,
so the test can tell exactly which words came from which stretch of the file.
"""
import json
import signal

import numpy as np
import pytest

from app import offline, server
from app.config import settings
from app.detector import Detector
from app.incremental import (BackgroundProcess, IncrementalTranscriber, LiveGovernor,
                             find_quiet_point, state_path_for)
from app.recorder import WavRecorder
from app.transcript import Segment

SR = 16_000


def burst(seconds: float, ident: int) -> np.ndarray:
    """A burst of 'speech' whose amplitude encodes ident (0.1 + 0.01 * ident)."""
    return np.full(int(seconds * SR), 0.1 + 0.01 * ident, dtype=np.float32)


def gap(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SR), dtype=np.float32)


# A 40 s "service": five bursts with a 1 s pause between them.
#   s0 0-9.5   s1 10.5-19.5   s2 20.5-29.5   s3 30.5-39.5   (pauses at 9.5-10.5 etc.)
SERVICE = np.concatenate([
    burst(9.5, 0), gap(1), burst(9, 1), gap(1), burst(9, 2), gap(1), burst(9, 3), gap(0.5)])
# Whole-file truth: one segment per burst, times on the service clock.
TRUTH = [(0.0, 9.5, "s0"), (10.5, 19.5, "s1"), (20.5, 29.5, "s2"), (30.5, 39.5, "s3")]


def make_wav(path, audio=SERVICE):
    r = WavRecorder(path, SR)
    r.write(audio)
    r.close()
    return path


class BurstTranscriber:
    """Chunk transcriber: one segment per run of sound, text = the burst's id.
    Records every call as (seconds_of_audio, prompt)."""

    def __init__(self):
        self.calls: list[tuple[float, str]] = []

    def __call__(self, audio, prompt=""):
        self.calls.append((len(audio) / SR, prompt))
        loud = np.abs(audio) > 0.01
        out, i, n = [], 0, len(audio)
        while i < n:
            if not loud[i]:
                i += 1
                continue
            j = i
            while j < n and loud[j]:
                j += 1
            ident = round((float(np.abs(audio[i:j]).max()) - 0.1) / 0.01)
            out.append(Segment(i / SR, j / SR, f"s{ident}"))
            i = j
        return out


def inc(wav, chunker, **kw):
    kw.setdefault("key", "k")
    kw.setdefault("chunk_seconds", 10)
    kw.setdefault("search_seconds", 3)
    return IncrementalTranscriber(wav, chunker, state_path=state_path_for(wav), **kw)


def tuples(segs):
    return [(round(s.start, 2), round(s.end, 2), s.text) for s in segs]


# ----------------------------------------------------------------- boundaries

def test_quiet_point_is_the_pause_nearest_the_target():
    pcm = np.concatenate([burst(9.5, 0), gap(1), burst(20, 1)])
    p = find_quiet_point(pcm, SR, target=11.0, radius=3.0)
    assert 9.75 <= p <= 10.25  # centre of a 0.5 s window inside the 9.5-10.5 s pause


def test_quiet_point_prefers_the_pause_closest_to_the_target():
    pcm = np.concatenate([burst(4, 0), gap(1), burst(8, 1), gap(1), burst(8, 2)])  # pauses 4-5, 13-14
    assert find_quiet_point(pcm, SR, target=12.0, radius=4.0) > 13.0


def test_every_chunk_is_cut_inside_a_pause(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    c = BurstTranscriber()
    t = inc(wav, c)
    t.advance(final=True)
    cuts = [round(s.end, 2) for s in t.segments]
    # No burst was ever split into two pieces: exactly one segment per burst.
    assert tuples(t.segments) == TRUTH
    assert len(c.calls) >= 3  # 40 s in chunks of ~10 s
    assert cuts == [9.5, 19.5, 29.5, 39.5]


# ------------------------------------------------------ offsets and stitching

def test_chunked_result_equals_whole_file_without_gaps_or_duplicates(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    t = inc(wav, BurstTranscriber())
    t.advance(final=True)
    whole = BurstTranscriber()(SERVICE)
    assert tuples(t.segments) == tuples(whole)


def test_previous_words_are_the_next_chunks_prompt(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    c = BurstTranscriber()
    t = inc(wav, c, prompt="Church sermon.")
    t.advance(final=True)
    assert c.calls[0][1] == "Church sermon."
    assert c.calls[1][1].startswith("Church sermon.") and "s0" in c.calls[1][1]


# ------------------------------------------------------------ during service

def test_background_waits_for_a_full_chunk_plus_lookahead(tmp_path):
    wav = tmp_path / "a.wav"
    make_wav(wav, SERVICE[: 12 * SR])  # 12 s: a 10 s chunk needs 10 + 3 s of audio
    c = BurstTranscriber()
    t = inc(wav, c)
    assert t.advance() == 0 and c.calls == []
    r = WavRecorder(wav, SR)  # the recording grows
    r.write(SERVICE[12 * SR:])
    r.close()
    assert t.advance() >= 1
    assert t.done < 40  # never runs into the live edge; the tail is for Stop


def test_progress_survives_a_restart(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    first = BurstTranscriber()
    t = inc(wav, first)
    t.advance()  # during the service: complete chunks only
    done = t.done
    assert 0 < done < 40

    again = BurstTranscriber()  # the app crashed and came back
    t2 = inc(wav, again)
    assert t2.done == pytest.approx(done)
    t2.advance(final=True)
    assert tuples(t2.segments) == TRUTH
    assert sum(sec for sec, _ in again.calls) < 40 - done + 4  # only the rest was redone


def test_stop_transcribes_only_the_tail(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    t = inc(wav, BurstTranscriber())
    t.advance()
    done = t.done
    tail = BurstTranscriber()
    t2 = inc(wav, tail)
    t2.advance(final=True)
    audio_seconds = sum(sec for sec, _ in tail.calls)
    assert audio_seconds == pytest.approx(40 - done, abs=0.1)


def test_stop_start_gap_is_padded_silence_and_stays_aligned(tmp_path):
    wav = tmp_path / "a.wav"
    r = WavRecorder(wav, SR)
    r.write(burst(9.5, 0))
    r.close()
    t = inc(wav, BurstTranscriber())
    r = WavRecorder(wav, SR)
    r.pad_to(20.5)  # stopped, restarted 11 s later
    r.write(burst(9, 2))
    r.write(gap(1))
    r.write(burst(9, 3))
    r.close()
    t.advance(final=True)
    assert tuples(t.segments) == [(0.0, 9.5, "s0"), (20.5, 29.5, "s2"), (30.5, 39.5, "s3")]


# ------------------------------------------------------------------ fallback

@pytest.mark.parametrize("bad", ["not json {", "[]", json.dumps({"version": 99}), ""])
def test_missing_or_corrupt_state_means_transcribe_everything(tmp_path, bad):
    wav = make_wav(tmp_path / "a.wav")
    if bad:
        state_path_for(wav).write_text(bad)
    t = inc(wav, BurstTranscriber())
    assert t.done == 0
    t.advance(final=True)
    assert tuples(t.segments) == TRUTH


def test_state_from_another_model_is_not_trusted(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    t = inc(wav, BurstTranscriber())
    t.advance()
    other = IncrementalTranscriber(wav, BurstTranscriber(), state_path=state_path_for(wav),
                                   key="another-model", chunk_seconds=10, search_seconds=3)
    assert other.done == 0 and other.segments == []


def test_state_beyond_the_recording_is_not_trusted(tmp_path):
    wav = make_wav(tmp_path / "a.wav")
    t = inc(wav, BurstTranscriber())
    t.advance()
    short = tmp_path / "b.wav"
    make_wav(short, SERVICE[: 5 * SR])
    state_path_for(short).write_text(state_path_for(wav).read_text())
    assert inc(short, BurstTranscriber()).done == 0


def test_an_unfinished_chunk_writes_nothing(tmp_path):
    """If the worker is killed mid-chunk, the saved progress is still the last full chunk."""
    wav = make_wav(tmp_path / "a.wav")

    class Dies(BurstTranscriber):
        def __call__(self, audio, prompt=""):
            if self.calls:
                raise KeyboardInterrupt
            return super().__call__(audio, prompt)

    t = inc(wav, Dies())
    with pytest.raises(KeyboardInterrupt):
        t.advance(final=True)
    t2 = inc(wav, BurstTranscriber())
    assert 0 < t2.done < 40
    t2.advance(final=True)
    assert tuples(t2.segments) == TRUTH


# ------------------------------------------------------- the post-service pass

def _files(tmp_path, bible, quotes, name, **kw):
    files = offline.post_service(tmp_path / "a.wav", tmp_path / name, Detector(bible, quotes), **kw)
    return {k: p.read_text() for k, p in files.items()}


@pytest.fixture
def intel(monkeypatch):
    monkeypatch.setattr(settings, "whisper_engine", "faster")
    monkeypatch.setattr(settings, "background_transcribe", True)
    monkeypatch.setattr(settings, "background_chunk_seconds", 10)
    monkeypatch.setattr(settings, "background_search_seconds", 3)


def _background_progress(wav):
    """What the worker would have saved by now (first chunks only)."""
    inc(wav, BurstTranscriber(), key=offline.state_key()).advance()


def test_post_service_output_is_identical_to_a_whole_file_pass(bible, quotes, tmp_path, intel,
                                                                monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)
    tail = BurstTranscriber()
    monkeypatch.setattr(offline, "make_chunk_transcriber", lambda threads, batched=False: tail)
    whole = _files(tmp_path, bible, quotes, "whole",
                   transcribe=lambda p: BurstTranscriber()(SERVICE), title="T")
    chunked = _files(tmp_path, bible, quotes, "chunk", title="T")
    assert whole == chunked
    assert 0 < sum(sec for sec, _ in tail.calls) < 40  # only the tail was transcribed


def test_stop_uses_the_batched_pipeline_and_all_cores(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)
    seen = []
    monkeypatch.setattr(offline, "make_chunk_transcriber",
                        lambda threads, batched=False: seen.append((threads, batched)) or BurstTranscriber())
    offline.transcribe_with_settings(wav)
    from app import transcribe as t
    assert seen == [(t.cpu_threads(live=False), True)]


def test_no_background_progress_means_the_whole_file_pass(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    monkeypatch.setattr(offline, "make_chunk_transcriber",
                        lambda *a, **k: pytest.fail("chunked pass without progress"))
    monkeypatch.setattr(offline, "transcribe_full", lambda *a, **k: [Segment(0, 1, "whole")])
    assert [s.text for s in offline.transcribe_with_settings(wav)] == ["whole"]


def test_a_bug_in_the_tail_pass_falls_back_to_the_whole_file(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)

    def boom(threads, batched=False):
        raise RuntimeError("model exploded")

    monkeypatch.setattr(offline, "make_chunk_transcriber", boom)
    monkeypatch.setattr(offline, "transcribe_full", lambda *a, **k: [Segment(0, 1, "whole")])
    assert [s.text for s in offline.transcribe_with_settings(wav)] == ["whole"]


def test_background_off_means_the_old_whole_file_pass(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)
    monkeypatch.setattr(settings, "background_transcribe", False)
    monkeypatch.setattr(offline, "make_chunk_transcriber",
                        lambda *a, **k: pytest.fail("chunked pass used while switched off"))
    monkeypatch.setattr(offline, "transcribe_full", lambda *a, **k: [Segment(0, 1, "whole")])
    assert [s.text for s in offline.transcribe_with_settings(wav)] == ["whole"]


def test_apple_silicon_keeps_the_whole_file_pass(tmp_path, intel, monkeypatch):
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(offline, "make_chunk_transcriber",
                        lambda *a, **k: pytest.fail("chunked pass on Apple Silicon"))
    monkeypatch.setattr(offline, "transcribe_full", lambda *a, **k: [Segment(0, 1, "whole")])
    assert [s.text for s in offline.transcribe_with_settings(wav)] == ["whole"]


def test_import_error_still_reaches_the_operator(tmp_path, intel, monkeypatch):
    """No speech engine installed must stay an ImportError (the panel explains it)."""
    wav = make_wav(tmp_path / "a.wav")
    _background_progress(wav)

    def no_engine(threads, batched=False):
        raise ImportError("No module named 'faster_whisper'")

    monkeypatch.setattr(offline, "make_chunk_transcriber", no_engine)
    with pytest.raises(ImportError):
        offline.transcribe_with_settings(wav)


def test_cpu_threads_half_while_live_all_after(monkeypatch):
    from app import transcribe as t
    monkeypatch.setattr(settings, "cpu_threads", 0)
    monkeypatch.setattr("os.cpu_count", lambda: 4)
    assert (t.cpu_threads(live=True), t.cpu_threads(live=False)) == (2, 4)
    monkeypatch.setattr(settings, "cpu_threads", 3)
    assert (t.cpu_threads(live=True), t.cpu_threads(live=False)) == (3, 3)


# ------------------------------------------------------- live always wins

class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_governor_pauses_when_live_skips_and_resumes_after_it_recovers():
    now = Clock()
    g = LiveGovernor(hop_seconds=1.5, calm_seconds=30, clock=now)
    assert g.observe(step_seconds=1.0, skipped=0.0) is False  # keeping up
    assert g.observe(step_seconds=7.0, skipped=2.0) is True  # a window was skipped
    now.t += 10
    assert g.observe(step_seconds=1.0, skipped=2.0) is True  # recovering, not yet calm
    now.t += 25
    assert g.observe(step_seconds=1.0, skipped=2.0) is False  # calm for 30 s: resume


def test_governor_treats_a_step_slower_than_the_hop_as_behind():
    g = LiveGovernor(hop_seconds=1.5, calm_seconds=30, clock=Clock())
    assert g.observe(step_seconds=3.0, skipped=0.0) is True


class FakeProc:
    def __init__(self):
        self.pid, self.signals, self.code = 4242, [], None

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)

    def terminate(self):
        self.signals.append("TERM")
        self.code = -15

    def kill(self):
        self.signals.append("KILL")
        self.code = -9

    def wait(self, timeout=None):
        return self.code


def test_background_process_is_paused_with_sigstop_and_resumed_with_sigcont():
    p = FakeProc()
    bg = BackgroundProcess(proc=p)
    bg.set_paused(True)
    bg.set_paused(True)  # idempotent
    bg.set_paused(False)
    assert p.signals == [signal.SIGSTOP, signal.SIGCONT]


def test_stopping_a_paused_worker_wakes_it_first():
    p = FakeProc()
    bg = BackgroundProcess(proc=p)
    bg.set_paused(True)
    bg.stop()
    assert p.signals == [signal.SIGSTOP, signal.SIGCONT, "TERM"]


def test_hub_pauses_the_background_worker_while_live_is_behind():
    hub = server.Hub()
    p = FakeProc()
    hub.bg = BackgroundProcess(proc=p)
    hub.governor = LiveGovernor(hop_seconds=1.5, calm_seconds=30, clock=Clock())
    hub.govern(step_seconds=8.0, skipped=3.0)
    assert hub.bg.paused and p.signals == [signal.SIGSTOP]


class FakeBG:
    def __init__(self, log):
        self.log, self.alive = log, True

    def stop(self):
        self.log.append("bg stopped")
        self.alive = False


def test_hub_starts_the_worker_with_the_recording_on_intel(tmp_path, intel, monkeypatch):
    import time as _t
    spawned = []
    monkeypatch.setattr(BackgroundProcess, "spawn", classmethod(lambda cls, wav, prompt="": spawned.append(wav) or FakeBG([])))
    monkeypatch.setattr(settings, "fake_transcriber", False)
    monkeypatch.setattr(settings, "record_audio", True)
    hub = server.Hub()
    hub.log = server.ServiceLog(tmp_path)
    hub.log.start(now=_t.time())
    hub.open_recorder()
    hub.recorder.close()
    assert spawned == [hub.recorder.path]


def test_hub_does_not_start_the_worker_on_apple_silicon(tmp_path, intel, monkeypatch):
    import time as _t
    monkeypatch.setattr(settings, "whisper_engine", "mlx")
    monkeypatch.setattr(settings, "fake_transcriber", False)
    monkeypatch.setattr(BackgroundProcess, "spawn",
                        classmethod(lambda cls, wav: pytest.fail("worker on Apple Silicon")))
    hub = server.Hub()
    hub.log = server.ServiceLog(tmp_path)
    hub.log.start(now=_t.time())
    hub.open_recorder()
    hub.recorder.close()


def test_stop_ends_the_worker_before_the_tail_pass_is_queued(tmp_path, intel, monkeypatch):
    import time as _t
    order = []
    hub = server.Hub()
    hub.log = server.ServiceLog(tmp_path)
    hub.log.start(now=_t.time())
    hub.open_recorder()
    hub.recorder.write(burst(3, 0))
    hub.bg = FakeBG(order)
    monkeypatch.setattr(hub, "queue_post", lambda *a, **k: order.append("tail queued"))
    hub.close_recorder(transcribe=True)
    assert order == ["bg stopped", "tail queued"]


def test_music_only_chunks_are_dropped_from_the_background_transcript(tmp_path):
    wav = make_wav(tmp_path / "a.wav")

    def chunker(audio, prompt=""):
        return [Segment(0.0, len(audio) / SR, "Music " * 50)]
    t = inc(wav, chunker)
    t.advance(final=True)
    assert t.segments == []
