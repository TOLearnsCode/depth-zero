"""FastAPI server: runs the listen -> transcribe -> detect pipeline in a background
thread and talks to the operator panel and display over WebSockets.

    uvicorn app.server:app --host 0.0.0.0 --port 8000
    operator: http://<mac>:8000/      display: http://<mac>:8000/display
"""
from __future__ import annotations

import asyncio
import atexit
import hashlib
import json
import logging
import os
import platform
import shutil
import tempfile
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

import numpy as np
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from .access import is_local, origin_ok
from . import backgrounds, sound, words
from .audio import AudioWindows, FileAudioSource, InputLost, rms
from .bible import Bible
from .config import settings
from .detector import Detector, Suggestion
from .document import build_parts, to_document_text, to_docx
from .package import Sources, safe, save_folder, zip_folder
from .offline import (FINAL_SUFFIXES, load_markers, load_segments, post_service,
                      transcribe_with_settings)
from . import recording_job
from .incremental import BackgroundProcess, LiveGovernor, state_path_for
from .recorder import WavRecorder
from .sections import KINDS, Section
from .service_log import ServiceLog, fmt_elapsed
from .testrun import LoadSampler, format_timing, mac_details, upload_path
from .transcribe import FakeTranscriber, LiveStepper

log = logging.getLogger("scripture")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
STATIC = Path(__file__).parent / "static"


class NoSpeech(Exception):
    """The whole recording came back without a word in it."""


class Hub:
    """Shared state + WebSocket fan-out."""

    def __init__(self) -> None:
        self.operators: set[WebSocket] = set()
        self.displays: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.suggestions: deque[dict] = deque(maxlen=30)
        self.transcript: deque[str] = deque(maxlen=400)
        self.live: dict | None = None
        self.listening = False
        self.status: dict = {"propresenter": {"connected": False, "enabled": False},
                             "semantic": False, "translation": "?", "error": None}
        self.detector: Detector | None = None
        self.propresenter = None
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._audio = None
        self.log = ServiceLog(settings.log_dir)
        self.recorder: WavRecorder | None = None
        self.last_recording: Path | None = None
        # post-service transcription: state idle|running|done|error
        self.post: dict = {"state": "idle", "files": {}, "error": None, "service": None}
        self.post_transcribe = None  # override (tests); default: this machine's engine
        self._post_lock = threading.Lock()
        self._post_queue: list[tuple[Path, Path, str | None]] = []
        self._post_thread: threading.Thread | None = None
        # background transcript during the service (app/incremental.py); live always wins
        self.bg: BackgroundProcess | None = None
        self.governor = LiveGovernor(settings.hop_seconds)
        self.behind = False  # live is behind (the governor's last verdict)
        # 'Test with a recording': a file played through the live pipeline at real speed
        self.test: dict | None = None  # progress + timing of the latest test (None: no test)
        self._load = None  # testrun.LoadSampler: how busy the Mac is during a test
        self.test_file: Path | None = None
        self.test_speed = 1.0  # real time; tests play faster
        self.transcriber_factory = None  # override (tests); default: this machine's live model
        self._final_model: tuple[str | None, bool] = (None, False)
        # sound status (app/sound.py): which input, and a plain reason if it can't be opened
        self.sound_choice = sound.Choice(None, None)
        self.sound_error: dict | None = None  # {"code", "message"} until the next Start
        self.sound_test: sound.SoundTest | None = None  # the 5-second 'Test sound'
        self._run_done = threading.Event()  # set when the current pipeline run ends
        # 'Transcribe a recording': one uploaded file at a time, idle|uploading|running|done|error
        self.job: dict = {"state": "idle"}
        self._job_lock = threading.Lock()
        self._job_thread: threading.Thread | None = None
        self._job_dir: Path | None = None  # the finished folder (never sent to the panel)

    job_transcribe = None  # override (tests): (path, progress) -> segments

    # ---------------------------------------------------------------- sending

    async def _send(self, clients: set[WebSocket], msg: dict) -> None:
        targets = list(clients)
        if not targets:
            return
        payload = json.dumps(msg)
        results = await asyncio.gather(*(ws.send_text(payload) for ws in targets),
                                       return_exceptions=True)
        for ws, r in zip(targets, results):
            if isinstance(r, Exception):
                clients.discard(ws)

    async def to_operators(self, msg: dict) -> None:
        await self._send(self.operators, msg)

    async def to_displays(self, msg: dict) -> None:
        await self._send(self.displays, msg)

    def from_thread(self, coro) -> None:
        if self.loop and not self.loop.is_closed():
            asyncio.run_coroutine_threadsafe(coro, self.loop)
        else:
            coro.close()  # no server loop (tests / shutdown): drop the message

    def state(self) -> dict:
        return {
            "type": "state",
            "listening": self.listening,
            "live": self.live,
            "suggestions": list(self.suggestions),
            "transcript": " ".join(self.transcript),
            "status": self.status,
            "threshold": settings.auto_suggest_threshold,
            "log": self.log.to_list(),
            "started_at": self.log.started_at,
            "date": self.log.date_label(),
            "post": self.post_public(),
            "recording": bool(self.recorder or self.last_recording),
            "sections": self.log.sections.to_list(),
            "test": self.test_public(),
            "sound": self.sound_info(),
            "transcribe": self.job_public(),
        }

    # ------------------------------------------------------------ sound status

    def _pick_input(self) -> sound.Choice:
        return sound.pick_input(sound.load_pref(settings.audio_config_path), settings.audio_device)

    def sound_info(self) -> dict:
        """Is sound reaching the app? One message for the status line:
        state idle|starting|receiving|silent|error, the device, the level and a plain line."""
        a = self._audio
        testing = self.listening and self.test_file is not None
        info = {"type": "sound", "state": "idle", "device": None, "rms": 0.0,
                "message": "", "code": None, "missing": None}
        if self.sound_error:
            return {**info, "state": "error", "device": self.sound_choice.name,
                    "code": self.sound_error["code"], "message": self.sound_error["message"]}
        if not self.listening:
            choice = self._pick_input()
            return {**info, "device": choice.name, "missing": choice.missing,
                    "message": choice.notice}
        info["device"] = self.test_file.name if testing else self.sound_choice.name
        info["missing"] = self.sound_choice.missing
        if a is None or a.blocks == 0:  # model still loading / input just opened
            if a is not None and a.silent_for() >= settings.silence_warn_seconds:
                return {**info, "state": "silent", "message": sound.silent_message(settings.silence_warn_seconds, testing)}
            return {**info, "state": "starting", "message": "Getting ready…" if not testing else ""}
        info["rms"] = a.level
        if a.silent_for() >= settings.silence_warn_seconds:
            return {**info, "state": "silent",
                    "message": sound.silent_message(settings.silence_warn_seconds, testing)}
        return {**info, "state": "receiving", "message": self.sound_choice.notice if not testing else ""}

    def _sound_monitor(self, done: threading.Event) -> None:
        """While a run lasts: the level and the sound status every half second, even while the
        speech model is busy (the pipeline loop can be seconds between windows)."""
        while not done.wait(0.5):
            a = self._audio
            if a is not None:
                self.from_thread(self.to_operators({"type": "level", "rms": a.level}))
            self.from_thread(self.to_operators(self.sound_info()))

    def set_input(self, name: str | None) -> tuple[bool, str | None]:
        """Remember the input to use (by name; None = the Mac's default). Refused while
        listening: reopening the input mid-service would cut the recording, so the operator
        stops first."""
        if self.listening:
            return False, "Press Stop first. Changing the input while listening would cut the recording."
        self.stop_sound_test()  # never re-scan the devices under an open test stream
        self.sound_error = None  # a new choice: the old input's problem no longer applies
        if name:
            sound.refresh_devices()
            hit = next((d for d in sound.input_devices() if d["name"] == name), None)
            if hit is None:
                return False, f"{name} isn't plugged in. Plug it in, or choose another."
        sound.save_pref(settings.audio_config_path, name or None)
        return True, None

    def sound_test_blocker(self) -> str | None:
        if self.test_file is not None and self.listening:
            return "A test recording is playing. Press Stop test first."
        if self.listening:
            return "It's listening. Press Stop first, then test the sound."
        if self.sound_test and self.sound_test.running:
            return "The sound test is already running."
        return None

    def start_sound_test(self) -> str | None:
        """Listen on the chosen input for a few seconds and stream levels. Starts no service:
        no recording, no log, no clock. Returns why it can't, or None."""
        reason = self.sound_test_blocker()
        if reason:
            return reason
        choice = self._pick_input()
        total = settings.sound_test_seconds

        def on_level(level: float, left: float) -> None:
            self.from_thread(self.to_operators({"type": "sound_test", "done": False,
                                                "device": choice.name, "rms": level, "seconds_left": round(left, 1)}))

        def on_done(result: dict) -> None:
            if not result.get("cancelled"):
                self.from_thread(self.to_operators({"type": "sound_test", "done": True, "rms": 0.0,
                                                    "seconds_left": 0.0, **result,
                                                    "notice": choice.notice}))

        self.sound_test = sound.SoundTest(choice.index, choice.name, total, settings.silence_rms,
                                          on_level, on_done)
        self.sound_test.start()
        return None

    def stop_sound_test(self) -> None:
        t, self.sound_test = self.sound_test, None
        if t:
            t.cancel()

    def post_public(self) -> dict:
        return {"state": self.post["state"], "error": self.post["error"],
                "service": self.post["service"], "files": sorted(self.post["files"]),
                "note": self.post.get("note")}

    def note_model(self, transcriber) -> None:
        """Tell the panel when the live model is a backup (the usual one failed to load)."""
        name = getattr(transcriber, "model_name", None)
        self.status["model_note"] = (f"Using backup model ({name})"
                                     if getattr(transcriber, "is_backup", False) else None)
        log.info("live speech model: %s%s", name, " (backup)" if self.status["model_note"] else "")
        self.from_thread(self.to_operators({"type": "status", "status": self.status}))

    def sections_changed(self) -> None:
        self.log.save()
        self.from_thread(self.to_operators({"type": "sections",
                                            "sections": self.log.sections.to_list()}))

    # -------------------------------------------------------------- document

    def document_parts(self):
        """(parts, source): from the final transcript if this service has one,
        else from the live transcript."""
        segs, marks, source = self.log.segments, self.log.markers(), "live"
        wav = self.log.path(".wav")
        files = self.post["files"]
        if (self.post["state"] == "done" and wav and self.post["service"] == wav.stem
                and ".transcript.jsonl" in files):
            segs, source = load_segments(files[".transcript.jsonl"]), "final"
            if ".markers.json" in files:
                marks = load_markers(files[".markers.json"])
        return build_parts(segs, self.log.sections.items, marks), source

    def write_document(self, fmt: str) -> Path:
        """Write the service document (.txt or .docx) next to the service log and
        return its path."""
        parts, source = self.document_parts()
        title = self.log.document_title()
        suffix = (".final" if source == "final" else "") + ".document." + fmt
        path = self.log.path(suffix) or Path(tempfile.gettempdir()) / ("service.document." + fmt)
        if fmt == "docx":
            return to_docx(parts, path, title)
        path.write_text(to_document_text(parts, title))
        return path

    def _log_update(self, entries) -> None:
        msg = {"type": "log", "entries": [e.to_dict() for e in entries], "date": self.log.date_label(),
               "started_at": self.log.started_at}
        self.from_thread(self.to_operators(msg))

    # --------------------------------------------------------------- pipeline

    def handle_text(self, new_text: str) -> None:
        """Called from the worker thread (or /api/inject) with new transcript words."""
        if not new_text:
            return
        now = time.time()
        self.transcript.extend(new_text.split())
        seg = self.log.add_text(new_text, now)
        self.from_thread(self.to_operators({"type": "transcript", "text": new_text,
                                            "t": seg.end if seg else None}))
        if seg:  # spoken cues: "it's testimony time", "my name is ..."
            context = " ".join(list(self.transcript)[-(len(new_text.split()) + 8):])
            if self.log.sections.cue(context, seg.start, seg.end):
                self.sections_changed()
        suggestions = self.detector.feed(new_text, now=now)
        if not suggestions:
            return
        items = [s.to_dict() for s in suggestions]
        for it in items:
            it["elapsed"] = round(self.log.elapsed(now), 1)
            it["time"] = fmt_elapsed(it["elapsed"])
        self._log_update([self.log.mention(it, now) for it in items])
        keys = {it["key"] for it in items}
        kept = [it for it in self.suggestions if it["key"] not in keys]  # upgrade replaces
        self.suggestions.clear()
        self.suggestions.extend(items + kept)
        self.from_thread(self.to_operators({"type": "suggestions", "items": items}))
        top = suggestions[0]
        if settings.auto_live_threshold is not None and top.confidence >= settings.auto_live_threshold \
                and not top.chapter_only:
            self.from_thread(self.go_live(top.to_dict()))

    def _run(self) -> None:
        audio = None
        test = self.test_file is not None
        done = self._run_done
        self.governor = LiveGovernor(settings.hop_seconds)  # a new run counts skipped audio from 0
        try:
            if settings.fake_transcriber and not test:
                transcriber = FakeTranscriber()
                windows = self._fake_windows()
            else:
                from .transcribe import describe, make_transcriber

                log.info("speech to text: %s", describe())
                transcriber = (self.transcriber_factory or make_transcriber)()
                self.note_model(transcriber)
                if test:
                    # the very same path as the mic: a source of windows, the recorder as its sink
                    audio = FileAudioSource(self.test_file, settings.sample_rate,
                                            settings.window_seconds, settings.hop_seconds,
                                            sink=self._record, speed=self.test_speed,
                                            silence_rms=settings.silence_rms)
                    self._audio = audio
                    self.test.update(
                        duration=audio.prepare(), live_model=getattr(transcriber, "model_name", None),
                        live_backup=bool(getattr(transcriber, "is_backup", False)))
                    self.log.start(test=True)  # the service clock starts with the recording
                    self.test["service"] = self.log.path(".wav").stem
                    self.from_thread(self.to_operators(self.state()))
                self.open_recorder()
                if not test:
                    audio = self._audio = AudioWindows(
                        self.sound_choice.index, settings.sample_rate, settings.window_seconds,
                        settings.hop_seconds, sink=self._record, silence_rms=settings.silence_rms)
                windows = iter(audio)
            stepper = LiveStepper(transcriber, words.effective_prompt())
            last_level = 0.0
            for window in windows:
                if self._stop.is_set():
                    break
                if audio and test and time.time() - last_level > 0.5:
                    last_level = time.time()
                    self.from_thread(self.to_operators({"type": "test", "test": self.test_public()}))
                skipped = audio.skipped if audio else 0.0
                if not settings.fake_transcriber and rms(window) < settings.silence_rms:
                    self.govern(0.0, skipped)
                    continue
                began = time.monotonic()
                new = stepper.step(window, " ".join(list(self.transcript)[-30:]))
                took = time.monotonic() - began
                self.govern(took, skipped)
                if test:
                    self._note_step(took)
                self.handle_text(" ".join(new))
        except Exception as e:  # noqa: BLE001
            log.exception("pipeline stopped")
            unreadable = test and audio is not None and not self.test.get("service")
            self.status["error"] = (f"Couldn't play that recording: {e}" if unreadable
                                    else f"{type(e).__name__}: {e}")
            if not test and (isinstance(e, InputLost) or (audio is not None and audio.blocks == 0)):
                # the input itself: say what to do in plain words, not "PortAudioError: ..."
                code, message = sound.describe_input_error(e, self.sound_choice.name)
                self.sound_error = {"code": code, "message": message}
                self.status["error"] = message
            if test:
                self.test["error"] = self.status["error"]
        finally:
            self.listening = False
            done.set()
            if test and audio is not None:
                self.test.update(position=audio.position, skipped=audio.skipped)
            self.close_recorder(transcribe=True)
            self.from_thread(self.to_operators(self.state()))

    def _fake_windows(self):
        while not self._stop.is_set():
            time.sleep(settings.hop_seconds * 2)
            yield np.zeros(10, dtype=np.float32)

    # -------------------------------------------------------------- recording

    def govern(self, step_seconds: float, skipped: float) -> None:
        """Pause the background transcript while live is behind; resume once it keeps up."""
        self.behind = self.governor.observe(step_seconds, skipped)
        if self.bg:
            self.bg.set_paused(self.behind)

    def start_background(self, wav: Path) -> None:
        """Low-priority worker that transcribes the recording as it grows (Intel only: Apple
        Silicon is fast enough to do the whole file after Stop)."""
        from . import transcribe as t
        if self.bg and self.bg.alive:
            return
        if not settings.background_transcribe or settings.fake_transcriber or t.engine() != "faster":
            return
        try:
            self.bg = BackgroundProcess.spawn(wav, words.effective_prompt())
            atexit.register(self.stop_background)  # never leave a paused worker behind
        except OSError:
            log.exception("could not start the background transcript")

    def stop_background(self) -> None:
        bg, self.bg = self.bg, None
        if bg:
            bg.stop()

    def _record(self, block) -> None:  # audio thread
        r = self.recorder
        if r:
            r.write(block)

    def open_recorder(self) -> None:
        """Open (or reopen, after a stop) this service's WAV, padded with silence so
        file position == service clock."""
        path = self.log.path(".wav")
        if not settings.record_audio or path is None:
            return
        if self.recorder is None or self.recorder.path != path:
            self.recorder = WavRecorder(path, settings.sample_rate)
        else:
            self.recorder.open()
        padded = self.recorder.pad_to(self.log.elapsed())
        if padded > 1:
            log.info("recording: %.0f s of silence for the gap since the clock started", padded)
        self.start_background(path)

    def close_recorder(self, transcribe: bool) -> None:
        bg_used = self.bg is not None
        self.stop_background()  # before the tail pass, which takes over from its saved progress
        r, self.recorder = self.recorder, None
        if not r:
            return
        r.close()
        self.last_recording = r.path
        if self.test and self.test.get("service") == r.path.stem:
            self.test.update(stopped_at=time.time(),
                             bg_done=self._bg_done(r.path) if bg_used else None)
            if self._load:
                self._load.mark_stopped()
        if transcribe and settings.post_transcribe and r.frames > settings.sample_rate:
            base = r.path.with_suffix("")
            self.queue_post(r.path, base.parent / (base.name + ".final"), self.log.title(),
                            list(self.log.sections.items), self.log.date_label())

    # ----------------------------------------------------- post-service pass

    def queue_post(self, wav: Path, base: Path, title: str | None = None,
                   sections: list[Section] | None = None, date: str | None = None) -> None:
        """Transcribe the whole recording in the background. Stopping again later
        re-runs it on the longer file (outputs are overwritten)."""
        with self._post_lock:
            self._post_queue = [q for q in self._post_queue if q[0] != wav] + [(wav, base, title, sections or [], date)]
            if self._post_thread and self._post_thread.is_alive():
                return
            self._post_thread = threading.Thread(target=self._post_worker, daemon=True,
                                                 name="post-service")
            self._post_thread.start()

    def _post_worker(self) -> None:
        while True:
            with self._post_lock:
                if not self._post_queue:
                    return
                wav, base, title, sections, date = self._post_queue.pop(0)
            self.post = {"state": "running", "files": {}, "error": None, "service": wav.stem}
            self.from_thread(self.to_operators({"type": "post", "post": self.post_public()}))
            try:
                files = post_service(wav, base, self.detector.fresh(), self._timed_transcribe, title)
                doc_title = f"Service — {date}" if date else None
                files.update(self._final_documents(files, base, sections, doc_title))
                files.update(self._finish_test(wav))
                note = files[".model.txt"].read_text().strip() if ".model.txt" in files else None
                self.post = {"state": "done", "files": files, "error": None, "service": wav.stem,
                             "note": note}
                log.info("post-service transcript written: %s.*", base)
                if date:
                    self._export(self._final_sources(files, sections, date, wav), wav.stem)
            except ImportError as e:
                self.post = {"state": "error", "files": {}, "service": wav.stem,
                             "error": f"Speech engine not installed ({e}). Run: pip install "
                                      "-r requirements-mac.txt (M-chip) or requirements-intel.txt (Intel)"}
                self._finish_test(wav, self.post["error"])
            except Exception as e:  # noqa: BLE001
                log.exception("post-service transcription failed")
                self.post = {"state": "error", "files": {}, "service": wav.stem,
                             "error": f"{type(e).__name__}: {e}"}
                self._finish_test(wav, self.post["error"])
            self.from_thread(self.to_operators({"type": "post", "post": self.post_public()}))
            if self.test:
                self.from_thread(self.to_operators({"type": "test", "test": self.test_public()}))

    def _timed_transcribe(self, path):
        """The after-service pass, remembering which model made it (for the timing summary)."""
        segments = (self.post_transcribe or transcribe_with_settings)(path)
        self._final_model = (getattr(segments, "model", None), bool(getattr(segments, "backup", False)))
        return segments

    @staticmethod
    def _final_documents(files: dict, base: Path, sections, title) -> dict[str, Path]:
        """<base>.document.txt/.docx from the final transcript (sections as they were
        when the service stopped; downloading later picks up renamed testifiers)."""
        parts = build_parts(load_segments(files[".transcript.jsonl"]), sections,
                            load_markers(files[".markers.json"]))
        out = {".document.txt": base.parent / (base.name + ".document.txt")}
        out[".document.txt"].write_text(to_document_text(parts, title))
        try:
            out[".document.docx"] = to_docx(parts, base.parent / (base.name + ".document.docx"),
                                            title)
        except ImportError:
            log.warning("python-docx not installed: no Word document")
        return out

    # ------------------------------------------------- the service's folder

    @staticmethod
    def _final_sources(files: dict, sections, date: str, wav: Path | None) -> Sources:
        def read(k):
            return Path(files[k]).read_text() if k in files else ""
        parts = build_parts(load_segments(files[".transcript.jsonl"]), sections,
                            load_markers(files[".markers.json"]))
        extra = {f"Timing - {date}.txt": read(".timing.txt")} if ".timing.txt" in files else {}
        return Sources(date, parts, read(".txt"), read(".plain.txt"), read(".srt"), read(".vtt"),
                       read(".scriptures.txt"), read(".scriptures.csv"), final=True, recording=wav,
                       extra=extra)

    def sources(self) -> Sources | None:
        """Everything for this service's folder: final transcript when ready, else live."""
        date = self.log.date_label()
        if not date:
            return None
        wav = self.log.path(".wav")
        recording = wav if wav and wav.exists() else None
        files = self.post["files"]
        if (self.post["state"] == "done" and wav and self.post["service"] == wav.stem
                and ".transcript.jsonl" in files):
            return self._final_sources(files, self.log.sections.items, date, recording)
        lg = self.log
        parts = build_parts(lg.segments, lg.sections.items, lg.markers())
        timing = wav.with_suffix(".timing.txt") if wav else None
        extra = ({f"Timing - {date}.txt": timing.read_text()}
                 if timing and timing.exists() else {})
        return Sources(date, parts, lg.transcript_text(), lg.transcript_text(False),
                       lg.transcript_srt(), lg.transcript_vtt(), lg.to_scriptures_txt(), lg.to_csv(),
                       recording=recording, extra=extra)

    @staticmethod
    def _export(src: Sources, service_id: str) -> Path | None:
        try:
            out = save_folder(src, settings.export_dir, service_id)
            log.info("service folder saved: %s", out)
            return out
        except OSError:
            log.exception("could not save the service folder in %s", settings.export_dir)
            return None

    def export(self) -> Path | None:
        """Write/refresh this service's folder on disk and return it."""
        src = self.sources()
        if not src:
            return None
        stem = self.log.path("").name if self.log.path("") else src.date
        out = self._export(src, stem)
        if out is None:  # export folder not writable: build it somewhere temporary
            out = save_folder(src, Path(tempfile.mkdtemp()), stem)
        return out

    def section(self, kind: str, name: str = "") -> Section:
        """Operator pressed a section button (or 'Next testifier')."""
        self.log.ensure_started()
        s = self.log.sections.begin(kind, self.log.elapsed(), name=name)
        self.sections_changed()
        return s

    def _clear_service(self, test: bool = False) -> None:
        """Forget the current service (transcript, suggestions, log, any test) and restart the clock."""
        self.detector.reset()
        self.suggestions.clear()
        self.transcript.clear()
        self.log.start(test=test)
        self.last_recording = None
        self.test = self.test_file = None
        self._stop_load()

    def new_service(self) -> None:
        """'New service': finish the old recording (and transcribe it), restart the clock."""
        if self.test_file and self.listening:
            return  # a test recording is playing: Stop it first
        listening = self.listening
        self.close_recorder(transcribe=True)
        self._clear_service()
        if listening and not settings.fake_transcriber:
            self.open_recorder()

    def start(self) -> None:
        if self.listening:
            return
        if self.log.test or self.test or self.test_file:
            self._clear_service()  # a real service never continues a test (or replays its file)
        self.log.ensure_started()  # stopping/restarting mid-service keeps the clock
        self._launch()

    def _launch(self) -> None:
        self.stop_sound_test()  # the input is needed for the real run
        self._stop.clear()
        self.status["error"] = None
        self.sound_error = None
        if self.test_file is None:
            self.sound_choice = self._pick_input()
        self.listening = True
        done = self._run_done = threading.Event()
        threading.Thread(target=self._sound_monitor, args=(done,), daemon=True,
                         name="sound-monitor").start()
        self._worker = threading.Thread(target=self._run, daemon=True, name="pipeline")
        self._worker.start()

    # ----------------------------------------------------- test with a recording

    def test_blocker(self) -> str | None:
        """Why a test can't start now, or None. A test uses the whole machine: it must not
        run over a live service or while the last transcript is still being made."""
        if self.listening:
            return "It's still listening. Press Stop first."
        if self.post["state"] == "running" or self._post_queue:
            return "The final transcript is still being made. Wait until it says done."
        if self.job["state"] in ("uploading", "running"):
            return "A recording is being transcribed. Wait until it says done."
        return None

    # ------------------------------------------------- transcribe a recording

    def reserve_job(self) -> str | None:
        """Take the one place for 'Transcribe a recording' (before copying a big file), or say
        why not. Like a test, it uses the whole machine: not over a service, a test or the
        service's own final transcript, and never two at once."""
        with self._job_lock:
            if self.job["state"] in ("uploading", "running"):
                return "Another recording is already being transcribed. Wait until it says done."
            if self.listening:
                return "It's still listening. Press Stop first."
            if self.post["state"] == "running" or self._post_queue:
                return "The final transcript is still being made. Wait until it says done."
            self.job = {"state": "uploading"}
            return None

    def release_job(self) -> None:
        with self._job_lock:
            if self.job["state"] == "uploading":
                self.job = {"state": "idle"}

    def start_job(self, wav: Path, day, title: str, name: str) -> None:
        """The upload is saved: transcribe the whole file in the background."""
        self.job = {"state": "running", "file": name, "date": recording_job.day_label(day),
                    "title": title, "percent": None, "started_at": time.time(),
                    "folder": None, "error": None, "note": None}
        self._job_dir = None
        self._job_changed()
        self._job_thread = threading.Thread(target=self._job_worker, args=(wav, day, title, name),
                                            daemon=True, name="transcribe-recording")
        self._job_thread.start()

    def job_public(self) -> dict:
        j = self.job
        out = {k: v for k, v in j.items() if k != "path"}
        if j["state"] == "done":
            out["download"] = "/api/transcribe/download.zip"
        return out

    def _job_changed(self) -> None:
        self.from_thread(self.to_operators({"type": "transcribe", "transcribe": self.job_public()}))

    def _job_progress(self, fraction: float) -> None:
        percent = max(0, min(100, int(fraction * 100)))
        if self.job.get("percent") != percent:
            self.job["percent"] = percent
            self._job_changed()

    def _job_worker(self, wav: Path, day, title: str, name: str) -> None:
        label = recording_job.day_label(day)
        work = Path(tempfile.mkdtemp(prefix="work-", dir=settings.transcribe_dir))
        try:
            def transcribe(path):
                segments = (self.job_transcribe(path, self._job_progress) if self.job_transcribe
                            else transcribe_with_settings(path, incremental=False,
                                                          progress=self._job_progress))
                if not any(s.text.strip() for s in segments):
                    raise NoSpeech()
                return segments
            heading = f"{title or 'Service transcript'} — {label}"
            files = post_service(wav, work / "final", self.detector.fresh(), transcribe, heading)
            sections = recording_job.guess_sections(load_segments(files[".transcript.jsonl"]))
            src = self._final_sources(files, sections, label, None)
            src.title, src.source_file = title, name
            note = files[".model.txt"].read_text().strip() if ".model.txt" in files else None
            if note:
                src.extra["Transcribed with a backup model.txt"] = note + "\n"
            service_id = f"upload-{day.isoformat()}-{wav.stem}"
            folder = self._export(src, service_id) or save_folder(src, Path(tempfile.mkdtemp()), service_id)
            self._job_dir = folder
            self.job.update(state="done", folder=folder.name, percent=100, note=note)
            log.info("recording transcribed: %s", folder)
        except NoSpeech:
            self.job.update(state="error", error="No speech was found in that recording. "
                            "Is it the right file, and is the sound on it?")
        except ImportError as e:
            self.job.update(state="error", error=f"Speech engine not installed ({e}). Run: pip install "
                            "-r requirements-mac.txt (M-chip) or requirements-intel.txt (Intel)")
        except Exception as e:  # noqa: BLE001
            log.exception("transcribing the uploaded recording failed")
            self.job.update(state="error", error=f"{type(e).__name__}: {e}")
        finally:
            wav.unlink(missing_ok=True)
            shutil.rmtree(work, ignore_errors=True)
            self._job_changed()

    def _stop_load(self) -> None:
        if self._load:
            self._load.stop()
            self._load = None

    def start_test(self, path: Path) -> str | None:
        """Play a recording through the whole live pipeline at real speed, as if it came from
        the desk. Returns why it can't, or None. Marked TEST everywhere."""
        reason = self.test_blocker()
        if reason:
            return reason
        if not Path(path).is_file():
            return "Can't find that recording."
        self._clear_service(test=True)
        self.test_file = Path(path)
        self.test = {"file": self.test_file.name, "duration": None, "position": 0.0,
                     "skipped": 0.0, "steps": 0, "step_total": 0.0, "step_max": 0.0,
                     "live_model": None, "live_backup": False, "bg_done": None, "service": None,
                     "stopped_at": None, "final_seconds": None, "final_model": None,
                     "final_backup": False, "error": None}
        self._stop_load()
        self._load = LoadSampler().start()
        self._launch()
        self.from_thread(self.to_operators(self.state()))
        return None

    def test_public(self) -> dict | None:
        t = self.test
        if t is None:
            return None
        a = self._audio
        if isinstance(a, FileAudioSource):
            t["position"], t["skipped"] = a.position, a.skipped
        return {**{k: v for k, v in t.items() if k not in ("service", "stopped_at", "bg_done")},
                "playing": bool(self.listening and self.test_file), "behind": self.behind}

    def _note_step(self, took: float) -> None:
        t = self.test
        t["steps"] += 1
        t["step_total"] += took
        t["step_max"] = max(t["step_max"], took)
        if isinstance(self._audio, FileAudioSource):
            t["position"], t["skipped"] = self._audio.position, self._audio.skipped

    @staticmethod
    def _bg_done(wav: Path) -> float:
        """Seconds of the recording the background transcript had finished (0 if none yet)."""
        try:
            return float(json.loads(state_path_for(wav).read_text())["done"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0

    def _finish_test(self, wav: Path, error: str | None = None) -> dict[str, Path]:
        """The final transcript is ready (or failed): write <start>.timing.txt."""
        t = self.test
        if not t or t.get("service") != wav.stem or t.get("stopped_at") is None:
            return {}
        t["final_seconds"] = None if error else round(time.time() - t["stopped_at"], 1)
        t["final_model"], t["final_backup"] = self._final_model
        t["error"] = error
        try:
            from . import transcribe as speech
            engine = speech.describe()
        except Exception:  # noqa: BLE001
            engine = ""
        load, self._load = self._load, None
        if load:
            load.stop()
        info = {**t, "hop": settings.hop_seconds, "engine": engine,
                "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} cores",
                "mac_details": mac_details(), "load": load.summary() if load else None}
        path = wav.with_suffix(".timing.txt")
        path.write_text(format_timing(info))
        return {".timing.txt": path}

    def stop(self) -> None:
        self._stop.set()
        self.stop_sound_test()
        if self._audio:
            self._audio.stop()
            self._audio = None
        self.listening = False

    # ------------------------------------------------------------------ output

    async def go_live(self, item: dict) -> None:
        self.live = {"reference": item["reference"], "text": item["text"],
                     "key": item.get("key"), "translation": self.status["translation"],
                     "at": time.time()}
        entry = self.log.went_live(item)
        self.live["time"] = fmt_elapsed(entry.live_at[-1])
        await self.to_operators({"type": "log", "entries": [entry.to_dict()],
                                 "date": self.log.date_label(), "started_at": self.log.started_at})
        await self.to_displays({"type": "live", **self.live})
        await self.to_operators({"type": "live", "live": self.live})
        if self.propresenter:
            try:
                await self.propresenter.show(self.live["reference"], self.live["text"])
                self.status["propresenter"]["connected"] = True
            except Exception as e:  # noqa: BLE001
                log.warning("ProPresenter show failed: %s", e)
                self.status["propresenter"] = {"enabled": True, "connected": False, "error": str(e)}
                await self.to_operators({"type": "status", "status": self.status})

    async def set_background(self, b: dict) -> None:
        msg = backgrounds.message(b)
        await self.to_displays(msg)
        await self.to_operators({**msg, "chosen": b["id"]})

    async def clear(self) -> None:
        self.live = None
        # Only the verse goes: the background is separate and stays (never a black screen).
        await self.to_displays({"type": "clear"})
        await self.to_operators({"type": "live", "live": None})
        if self.propresenter:
            try:
                await self.propresenter.clear()
            except Exception as e:  # noqa: BLE001
                log.warning("ProPresenter clear failed: %s", e)


hub = Hub()


def build_detector() -> Detector:
    bible = Bible(settings.db_path)
    hub.status["translation"] = bible.translation
    semantic = None
    if settings.semantic_enabled:
        try:
            from .semantic import SemanticMatcher

            semantic = SemanticMatcher.from_settings(bible, settings)
        except Exception as e:  # noqa: BLE001  never fail to start over paraphrase matching
            log.warning("Paraphrase matching is off (%s): references and quotes still work. "
                        "M-chip Macs need requirements-mac.txt; Intel Macs need the ONNX model "
                        "and `python scripts/build_index.py` (the installer does both).", e)
    hub.status["semantic"] = semantic is not None
    return Detector.from_settings(bible, settings, semantic)


def load_pp_config() -> dict | None:
    """Version/host/port/theme(/password for 6) saved by Menu > Connect ProPresenter, or
    None. Files from before ProPresenter 6 support have no version: they are 7."""
    try:
        cfg = json.loads(Path(settings.propresenter_config_path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(cfg, dict) or not cfg.get("host") or not cfg.get("port"):
        return None
    cfg["version"] = 6 if cfg.get("version") == 6 else 7
    return cfg


def save_pp_config(cfg: dict | None) -> None:
    path = Path(settings.propresenter_config_path)
    if cfg is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # It may hold the ProPresenter 6 password: owner-only, never readable by other users.
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(cfg, indent=2))
    os.replace(tmp, path)


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub.loop = asyncio.get_running_loop()
    if hub.detector is None:
        hub.detector = build_detector()
    saved = load_pp_config()
    if saved or settings.propresenter_enabled:
        from .propresenter import ProPresenter

        hub.propresenter = (_pp_client(saved["host"], saved["port"], saved["version"],
                                       saved.get("password", "")) if saved
                            else ProPresenter.from_settings(settings))
        st = await hub.propresenter.status()
        hub.status["propresenter"] = {"enabled": True, **st}
    yield
    hub.stop()
    if hub.propresenter:
        await hub.propresenter.aclose()


app = FastAPI(title="Live Scripture", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# ------------------------------------------------------------------ access
# Only this Mac can operate the app; other devices may only watch /display.

OPEN_PATHS = {"/display", "/favicon.ico"}
ONLY_THIS_MAC = ("Scripture's control panel only works on the Mac running it. "
                 "This device can open /display to show the verses.")


def _local(conn: HTTPConnection) -> bool:
    """Request comes from this Mac itself (tests swap this out)."""
    server = conn.scope.get("server")
    return is_local(conn.client.host if conn.client else None,
                    server[0] if server else None, conn.headers.get("host"))


def _same_origin(conn: HTTPConnection) -> bool:
    """Not sent by some other website's page (not swapped out by tests, unlike _local)."""
    return origin_ok(conn.headers.get("origin"), conn.headers.get("host"))


@app.middleware("http")
async def only_this_mac(request: Request, call_next):
    path = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request):
        return JSONResponse({"error": "Request from another website refused."}, status_code=403)
    own_image = path.startswith(backgrounds.OWN_URL) and request.method in ("GET", "HEAD")
    if path in OPEN_PATHS or path.startswith("/static/") or own_image or _local(request):
        return await call_next(request)
    if path == "/":
        return PlainTextResponse(ONLY_THIS_MAC, status_code=403)
    return JSONResponse({"error": ONLY_THIS_MAC}, status_code=403)


@app.get("/")
def operator_page():
    return FileResponse(STATIC / "operator.html")


@app.get("/display")
def display_page():
    return FileResponse(STATIC / "display.html")


@app.get(backgrounds.OWN_URL + "{name}")
def own_background_image(name: str):
    """Open like /display: other devices showing /display need the pictures."""
    p = backgrounds.own_path(name)
    if p is None:
        return JSONResponse({"error": "No such background."}, status_code=404)
    # The name holds a hash of the picture, so it never changes: cache it for good.
    return FileResponse(p, media_type=backgrounds.IMAGE_TYPES[p.suffix[1:]],
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/state")
def api_state():
    return hub.state()


@app.get("/api/log")
def api_log():
    return {"started_at": hub.log.started_at, "entries": hub.log.to_list()}


@app.get("/api/log.csv")
def api_log_csv():
    return PlainTextResponse(hub.log.to_csv(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="scripture-log.csv"'})


@app.get("/api/log.txt")
def api_log_txt(live_only: bool = False):
    """'MM:SS Reference' lines (YouTube chapters / sermon notes)."""
    return PlainTextResponse(hub.log.to_chapters(live_only))


@app.get("/api/transcript.txt")
def api_transcript_txt(timestamps: bool = True, download: bool = False):
    """Live transcript in paragraphs with [MM:SS] markers and [scripture] tags."""
    headers = {"Content-Disposition": 'attachment; filename="transcript.txt"'} if download else {}
    return PlainTextResponse(hub.log.transcript_text(timestamps), headers=headers)


@app.get("/api/transcript.srt")
def api_transcript_srt():
    return PlainTextResponse(hub.log.transcript_srt(), headers={
        "Content-Disposition": 'attachment; filename="transcript.srt"'})


@app.get("/api/transcript.vtt")
def api_transcript_vtt():
    return PlainTextResponse(hub.log.transcript_vtt(), media_type="text/vtt", headers={
        "Content-Disposition": 'attachment; filename="transcript.vtt"'})


@app.get("/api/final/{name}")
def api_final(name: str):
    """Post-service files: txt, plain.txt, srt, vtt, scriptures.txt, scriptures.csv."""
    suffix = "." + name
    path = hub.post["files"].get(suffix) if suffix in FINAL_SUFFIXES else None
    if not path or not Path(path).exists():
        return PlainTextResponse("Not ready yet", status_code=404)
    media = "text/csv" if name.endswith("csv") else "text/vtt" if name == "vtt" else "text/plain"
    return FileResponse(path, media_type=media, filename=dated(FINAL_NAMES.get(name, "Transcript"),
                                                               "." + name.rsplit(".", 1)[-1]),
                        content_disposition_type="inline" if name.endswith("txt") else "attachment")


FINAL_NAMES = {"txt": "Full transcript", "plain.txt": "Full transcript (plain)",
               "srt": "Subtitles", "vtt": "Subtitles", "scriptures.txt": "Scriptures",
               "scriptures.csv": "Scriptures"}


def dated(name: str, ext: str) -> str:
    """'Service document' -> 'Service document - Sunday 13 December 2026.docx'."""
    date = hub.log.date_label()
    return safe(f"{name} - {date}" if date else name) + ext


@app.get("/api/document.txt")
def api_document_txt():
    """The Word and the testimonies, formatted for reading (final transcript when ready)."""
    return FileResponse(hub.write_document("txt"), media_type="text/plain",
                        filename=dated("Service document", ".txt"),
                        content_disposition_type="inline")


@app.get("/api/document.docx")
def api_document_docx():
    path = hub.write_document("docx")
    return FileResponse(path, filename=dated("Service document", ".docx"), media_type=(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))


@app.get("/api/download.zip")
def api_download_zip(audio: bool = False):
    """This service's folder ('Transcriptions - Sunday 13 December 2026') as a zip.
    The recording is left out unless ?audio=true (it is large)."""
    folder = hub.export()
    if not folder:
        return PlainTextResponse("Nothing transcribed yet", status_code=404)
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    zip_folder(folder, Path(tmp), skip_audio=not audio)
    name = folder.name + (" (with audio)" if audio else "") + ".zip"
    return FileResponse(tmp, media_type="application/zip", filename=name,
                        background=BackgroundTask(os.unlink, tmp))


@app.get("/api/recording.wav")
def api_recording():
    path = hub.recorder.path if hub.recorder else hub.last_recording
    if not path or not Path(path).exists():
        return PlainTextResponse("No recording", status_code=404)
    return FileResponse(path, media_type="audio/wav", filename=Path(path).name)


# ------------------------------------------------------------- sound input
# Menu > Sound input: which input to listen to (remembered by name in data/audio.json) and a
# five-second "Test sound". Same access rules as everything else: only this Mac, never from
# another website's page (the middleware above).


def _devices_payload() -> dict:
    if not hub.listening and not (hub.sound_test and hub.sound_test.running):
        sound.refresh_devices()  # pick up a cable plugged in since the app started
    saved = sound.load_pref(settings.audio_config_path)
    choice = hub._pick_input()
    devices = [{**d, "current": d["index"] == choice.index} for d in sound.input_devices()]
    default = sound.default_input_name()
    for d in devices:
        d["default"] = d["name"] == default
        if choice.index is None:  # nothing chosen: the Mac's default is the one in use
            d["current"] = d["default"]
    return {"devices": devices, "current": choice.name, "saved": saved, "missing": choice.missing,
            "default": default, "message": choice.notice, "listening": hub.listening}


@app.get("/api/devices")
def api_devices():
    return _devices_payload()


class AudioDeviceBody(BaseModel):
    name: str | None = None  # the input's name; null or "" = the Mac's default


@app.post("/api/audio/device")
async def api_audio_device(body: AudioDeviceBody):
    ok, error = await asyncio.to_thread(hub.set_input, body.name)
    if not ok:
        status = 409 if hub.listening else 404
        return JSONResponse({"ok": False, "error": error}, status_code=status)
    payload = await asyncio.to_thread(_devices_payload)
    await hub.to_operators(hub.sound_info())
    return {"ok": True, **payload}


@app.post("/api/audio/test")
async def api_audio_test():
    error = await asyncio.to_thread(hub.start_sound_test)
    if error:
        return JSONResponse({"ok": False, "error": error}, status_code=409)
    return {"ok": True, "seconds": settings.sound_test_seconds}


@app.post("/api/audio/test/stop")
async def api_audio_test_stop():
    await asyncio.to_thread(hub.stop_sound_test)
    await hub.to_operators(hub.sound_info())
    return {"ok": True}


class InjectBody(BaseModel):
    text: str


@app.post("/api/inject")
def api_inject(body: InjectBody):
    """Feed text as if it had been transcribed (testing / rehearsal without audio)."""
    before = len(hub.suggestions)
    hub.handle_text(body.text)
    return {"new_suggestions": list(hub.suggestions)[: len(hub.suggestions) - before]}


# ------------------------------------------------------ test with a recording
# Menu > Test with a recording: the panel posts the chosen file's bytes (browsers can't give a
# path). It is saved under data/test/ (never ~/Documents) and played through the live pipeline.
# The usual access rules apply: only this Mac, never from another website's page.

NOT_AUDIO = "That isn't a recording Scripture can play. Choose a .wav, .m4a, .mp3 or .mp4 file."


@app.post("/api/test/start")
async def api_test_start(request: Request):
    dest = upload_path(settings.test_dir, unquote(request.headers.get("x-filename", "")))
    if dest is None:
        return {"ok": False, "error": NOT_AUDIO}
    reason = hub.test_blocker()  # before copying a big file
    if reason:
        return {"ok": False, "error": reason}
    settings.test_dir.mkdir(parents=True, exist_ok=True)
    for old in settings.test_dir.iterdir():  # one recording at a time
        if old.is_file():
            old.unlink(missing_ok=True)
    part = dest.with_name(dest.name + ".part")
    size = 0
    with part.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            f.write(chunk)
    if not size:
        part.unlink(missing_ok=True)
        return {"ok": False, "error": "That file is empty."}
    os.replace(part, dest)
    error = hub.start_test(dest)
    return {"ok": True} if error is None else {"ok": False, "error": error}


# ------------------------------------------------- transcribe a recording
# Menu > Transcribe a recording: a file copied from another Mac (the church iMac's recording),
# transcribed whole at full speed into the dated folder a normal service makes. Same upload
# style as /api/test/start (raw body, name in X-Filename), plus X-Date (YYYY-MM-DD, default
# today) and X-Title (optional); both URL-encoded. Up to settings.upload_max_bytes.

NOT_A_RECORDING = ("That isn't a recording Scripture can read. Choose a .wav, .m4a, .mp3, .mp4 "
                   "or similar audio or video file.")


def _job_error(status: int, text: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": text}, status_code=status)


@app.post("/api/transcribe/start")
async def api_transcribe_start(request: Request):
    name = unquote(request.headers.get("x-filename", ""))
    dest = upload_path(settings.transcribe_dir, name)
    if dest is None:
        return {"ok": False, "error": NOT_A_RECORDING}
    try:
        day = recording_job.parse_day(unquote(request.headers.get("x-date", "")))
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    title = " ".join(unquote(request.headers.get("x-title", "")).split())[:120]
    cap = settings.upload_max_bytes
    try:
        if int(request.headers.get("content-length") or 0) > cap:
            return _job_error(413, recording_job.too_big_message(cap))
    except ValueError:
        pass
    reason = hub.reserve_job()  # before copying a big file
    if reason:
        return {"ok": False, "error": reason}
    part = dest.with_name(dest.name + ".part")
    try:
        settings.transcribe_dir.mkdir(parents=True, exist_ok=True)
        for old in settings.transcribe_dir.iterdir():  # leftovers of a crash: one at a time
            if old.is_file():
                old.unlink(missing_ok=True)
            elif old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
        size = 0
        with part.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > cap:
                    part.unlink(missing_ok=True)
                    hub.release_job()
                    return _job_error(413, recording_job.too_big_message(cap))
                f.write(chunk)
        if not size:
            part.unlink(missing_ok=True)
            hub.release_job()
            return {"ok": False, "error": "That file is empty."}
        os.replace(part, dest)
    except BaseException:  # a dropped connection, a full disk: free the slot, then re-raise
        part.unlink(missing_ok=True)
        hub.release_job()
        raise
    hub.start_job(dest, day, title, dest.name)
    return {"ok": True}


@app.get("/api/transcribe/download.zip")
def api_transcribe_download():
    """The finished folder ('Transcriptions - Sunday 13 December 2026') as a zip."""
    folder = hub._job_dir
    if hub.job["state"] != "done" or not folder or not Path(folder).is_dir():
        return PlainTextResponse("Nothing transcribed yet", status_code=404)
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    zip_folder(folder, Path(tmp), skip_audio=True)
    return FileResponse(tmp, media_type="application/zip", filename=Path(folder).name + ".zip",
                        background=BackgroundTask(os.unlink, tmp))


# ------------------------------------------------------------- word list
# Menu > Word list: names Whisper should spell right (app/words.py). Applies from the next
# Start listening or transcription.

class WordsBody(BaseModel):
    text: str = ""


def _words_payload(text: str, parsed) -> dict:
    return {"text": text, "kept": parsed.kept,
            "dropped": [{"line": d.line, "reason": d.reason} for d in parsed.dropped],
            "too_many": parsed.too_many, "max_chars": words.MAX_CHARS,
            "max_line_words": words.MAX_LINE_WORDS}


@app.get("/api/words")
def api_words():
    text = words.load_text()
    return _words_payload(text, words.parse(text))


@app.put("/api/words")
def api_words_save(body: WordsBody):
    parsed = words.save(body.text)
    return {"ok": True, **_words_payload(body.text, parsed)}


# ------------------------------------------------- /display backgrounds
# Menu > Display background: built-in (manifest) + own uploads, one chosen for every /display.

class ChooseBackgroundBody(BaseModel):
    id: str


def _bg_error(status: int, text: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": text}, status_code=status)


@app.get("/api/backgrounds")
def api_backgrounds():
    return backgrounds.listing()


@app.put("/api/backgrounds/chosen")
async def api_background_choose(body: ChooseBackgroundBody):
    b = backgrounds.choose(body.id)
    if b is None:
        return _bg_error(404, "That background isn't there any more.")
    await hub.set_background(b)
    return {"ok": True, **backgrounds.listing()}


@app.post("/api/backgrounds")
async def api_background_upload(request: Request):
    """Raw image body (like /api/test/start) with the file name in X-Filename."""
    cap = settings.background_max_bytes
    mb = cap // (1024 * 1024)
    too_big = f"That picture is too big (the limit is {mb} MB)."
    try:
        if int(request.headers.get("content-length") or 0) > cap:
            return _bg_error(413, too_big)
    except ValueError:
        pass
    d = Path(settings.backgrounds_dir)
    d.mkdir(parents=True, exist_ok=True)
    part = d / f".upload-{os.getpid()}-{time.time_ns()}.part"
    digest, size, head, ext = hashlib.sha256(), 0, b"", None
    try:
        with part.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > cap:
                    return _bg_error(413, too_big)
                if ext is None:
                    head += chunk[:12]
                    if len(head) >= 12:
                        ext = backgrounds.sniff_type(head)
                        if ext is None:
                            break
                digest.update(chunk)
                f.write(chunk)
        ext = ext or backgrounds.sniff_type(head)
        if not size or ext is None:
            return _bg_error(415, "That isn't a picture Scripture can show. Use a JPG, PNG or WebP file.")
        name = backgrounds.own_filename(unquote(request.headers.get("x-filename", "")), digest.hexdigest(), ext)
        os.replace(part, d / name)
    finally:
        part.unlink(missing_ok=True)
    return JSONResponse({"ok": True, "background": backgrounds.get("own-" + Path(name).stem)}, status_code=201)


@app.delete("/api/backgrounds/{bid}")
async def api_background_delete(bid: str):
    if not backgrounds.OWN_ID.match(bid):
        return _bg_error(400, "Only your own pictures can be removed.")
    was = backgrounds.chosen()["id"]
    if not backgrounds.delete_own(bid):
        return _bg_error(404, "That background isn't there.")
    if was == bid:  # fall back to the default on every screen
        await hub.set_background(backgrounds.chosen())
    return {"ok": True, **backgrounds.listing()}


# --------------------------------------------------------- ProPresenter setup
# Menu > Connect ProPresenter: find it, pick the verse look (a ProPresenter theme), create
# the Scripture message, send a test verse. Saved to data/propresenter.json.

PP_NOT_FOUND = ("Can't reach ProPresenter. In ProPresenter open Settings > Network (ProPresenter 6: "
                "Preferences > Network), tick Enable Network, and check the port.")
PP_NO_MESSAGES = ("The current Look hides Messages, so verses won't show. In ProPresenter "
                  "open Screens > Edit Looks and switch Messages on for the audience screen.")
pp_transport = None  # tests swap in an httpx.MockTransport (ProPresenter 7)
pp6_options: dict = {}  # tests shorten the ProPresenter 6 timeouts


class PPConnectBody(BaseModel):
    host: str = "127.0.0.1"
    port: int | None = None  # None: try the common ports
    password: str = ""       # ProPresenter 6 control password


class PPThemeBody(BaseModel):
    uuid: str
    name: str
    index: int = 0


def _pp_client(host: str, port: int, version: int = 7, password: str = ""):
    if version == 6:
        from .propresenter6 import ProPresenter6

        return ProPresenter6(host, port, password, **pp6_options)
    from .propresenter import ProPresenter

    return ProPresenter(host, port, "message", text_token=settings.propresenter_text_token,
                        reference_token=settings.propresenter_reference_token,
                        transport=pp_transport)


async def _pp_publish(st: dict) -> None:
    hub.status["propresenter"] = st
    await hub.to_operators({"type": "status", "status": hub.status})


async def _pp_find_6(host: str, port: int | None, password: str):
    """Try ProPresenter 6 (port given, or the common ones). Returns (client, status, error)."""
    from .propresenter import COMMON_PORTS

    for p in ([port] if port else COMMON_PORTS):
        pp = _pp_client(host, p, 6, password)
        if not port:
            pp.open_timeout = min(pp.open_timeout, 0.8)  # scanning: don't linger on closed ports
        st = await pp.status()
        if st["connected"]:
            return pp, st, None
        await pp.aclose()
        if st.get("found"):
            return None, None, st["error"]  # ProPresenter 6 answered but said no: say why
    return None, None, None


@app.get("/api/propresenter")
async def api_pp_get():
    cfg = load_pp_config() or {}
    return {**hub.status["propresenter"], "host": cfg.get("host", "127.0.0.1"),
            "port": cfg.get("port"), "theme": cfg.get("theme"), "version": cfg.get("version"),
            "password_set": bool(cfg.get("password"))}  # never the password itself


@app.post("/api/propresenter/connect")
async def api_pp_connect(body: PPConnectBody):
    from .propresenter import find_port

    host = body.host.strip() or "127.0.0.1"
    cfg = load_pp_config() or {}
    # ProPresenter 7 first: it answers GET /version.
    port = body.port or await find_port(host, transport=pp_transport)
    pp, st = None, None
    if port:
        pp = _pp_client(host, port)
        st = await pp.status()
        if not st["connected"]:
            await pp.aclose()
            pp = None
    if pp is None:
        password = body.password or (cfg.get("password", "") if cfg.get("version") == 6
                                     and cfg.get("host") == host else "")
        pp, st, err = await _pp_find_6(host, body.port, password)
        if pp is None:
            return {"connected": False, "port": body.port, "error": err or PP_NOT_FOUND}
        port = pp.port
        try:
            message = await pp.find_message()
        except Exception as e:  # noqa: BLE001 - PP6Error is already human-readable
            await pp.aclose()
            return {"connected": False, "port": port, "error": str(e)}
        saved = {"version": 6, "host": host, "port": port, "password": password}
        themes, theme = [], None
    else:
        message = None
        try:
            themes = await pp.themes()
        except Exception:  # noqa: BLE001 - connection works; themes are a nice-to-have
            themes = []
        theme = cfg.get("theme") if cfg.get("version") != 6 else None
        saved = {"version": 7, "host": host, "port": port, **({"theme": theme} if theme else {})}
    if hub.propresenter:
        await hub.propresenter.aclose()
    hub.propresenter = pp
    save_pp_config(saved)
    await _pp_publish({"enabled": True, **st})
    return {"connected": True, "host": host, "port": port, "version": saved["version"],
            "api_version": st.get("api_version"), "name": st.get("name"), "themes": themes,
            "theme": theme, "message": message}


@app.post("/api/propresenter/setup")
async def api_pp_setup(theme: PPThemeBody):
    """Create (or re-theme) the Scripture message, and check the Look shows Messages."""
    if not hub.propresenter:
        return {"ok": False, "error": "Connect to ProPresenter first."}
    if hub.propresenter.version == 6:
        return {"ok": False, "error": "ProPresenter 6 uses the Scripture message you made "
                                       "yourself; there is nothing to set up here."}
    try:
        result = await hub.propresenter.ensure_message(theme.model_dump())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"ProPresenter didn't accept the Scripture message ({e})."}
    cfg = load_pp_config() or {}
    save_pp_config({**cfg, "theme": theme.model_dump()})
    warnings = [PP_NO_MESSAGES] if await hub.propresenter.messages_visible() is False else []
    return {"ok": True, "result": result, "warnings": warnings}


@app.post("/api/propresenter/test")
async def api_pp_test():
    """Put John 3:16 up through the Scripture message, then take it down after 8 s."""
    if not hub.propresenter:
        return {"ok": False, "error": "Connect to ProPresenter first."}
    text = "For God so loved the world, that he gave his only begotten Son."
    if hub.detector is not None:
        v = hub.detector.bible.get(43, 3, 16)
        text = v.text if v else text
    try:
        await hub.propresenter.show("John 3:16", text)
    except Exception as e:  # noqa: BLE001
        if hub.propresenter.version == 6:
            return {"ok": False, "error": f"ProPresenter didn't show the test verse. {e}"}
        return {"ok": False, "error": f"ProPresenter didn't show the test verse ({e}). "
                                       "Run the setup step first."}

    async def _later():
        await asyncio.sleep(8)
        try:
            await hub.propresenter.clear()
        except Exception:  # noqa: BLE001
            pass

    asyncio.create_task(_later())
    warnings = [PP_NO_MESSAGES] if await hub.propresenter.messages_visible() is False else []
    return {"ok": True, "warnings": warnings}


@app.post("/api/propresenter/disconnect")
async def api_pp_disconnect():
    if hub.propresenter:
        await hub.propresenter.aclose()
    hub.propresenter = None
    save_pp_config(None)
    await _pp_publish({"enabled": False, "connected": False})
    return {"ok": True}


def busy_reason() -> str | None:
    """Why quitting now would lose work, or None if it's safe."""
    if hub.listening:
        return "Press Stop first: it's still listening and recording."
    if hub.post["state"] == "running" or hub._post_queue:
        return ("The final transcript is still being made. Wait until it says done, "
                "then quit, or it will be lost.")
    return None


@app.post("/api/stop")
async def api_stop():
    """Stop listening (same as the Stop button). Used by the native window's close dialog."""
    hub.stop()
    await hub.to_operators(hub.state())
    return {"ok": True}


quit_server = None  # tests swap this; default sends the server a Ctrl-C


@app.post("/api/quit")
async def api_quit():
    """Menu > Quit Scripture: stop the background server (the Scripture app starts it again)."""
    reason = busy_reason()
    if reason:
        return {"ok": False, "error": reason}

    def _stop():
        import signal

        os.kill(os.getpid(), signal.SIGINT)  # uvicorn shuts down cleanly

    asyncio.get_running_loop().call_later(0.3, quit_server or _stop)
    return {"ok": True}


async def _operator_command(msg: dict, ws: WebSocket) -> None:
    t = msg.get("type")
    if t == "start":
        hub.start()
    elif t == "stop":
        hub.stop()
    elif t == "send_live":
        await hub.go_live(msg["item"])
        return
    elif t == "clear":
        await hub.clear()
        return
    elif t == "lookup":
        s: Suggestion | None = hub.detector.parse_manual(msg.get("query", ""))
        await ws.send_json({"type": "lookup", "item": s.to_dict() if s else None,
                            "query": msg.get("query", "")})
        return
    elif t == "nudge":  # move a suggestion one verse forward/back
        item = msg["item"]
        d = int(msg.get("delta", 1))
        start = max(1, item["verse_start"] + d)
        end = max(start, item["verse_end"] + d)
        s = hub.detector.lookup(item["book"], item["chapter"], start, end)
        await ws.send_json({"type": "lookup", "item": s.to_dict() if s else None})
        return
    elif t == "inject":
        await asyncio.to_thread(hub.handle_text, msg.get("text", ""))
        return
    elif t == "section":  # The Word / Testimony / Announcements / Other / next testifier
        if msg.get("kind") in KINDS:
            hub.section(msg["kind"], msg.get("name", ""))
        return
    elif t == "rename":  # testifier's name typed by the operator
        if hub.log.sections.rename(int(msg.get("id", 0)), msg.get("name", "")):
            hub.sections_changed()
        return
    elif t == "reset":  # new service: clears everything and restarts the log clock
        await asyncio.to_thread(hub.new_service)
    await hub.to_operators(hub.state())


@app.websocket("/ws/operator")
async def ws_operator(ws: WebSocket):
    if not (_local(ws) and _same_origin(ws)):
        await ws.close(code=4403)
        return
    await ws.accept()
    hub.operators.add(ws)
    await ws.send_json(hub.state())
    try:
        while True:
            await _operator_command(await ws.receive_json(), ws)
    except WebSocketDisconnect:
        pass
    finally:
        hub.operators.discard(ws)


@app.websocket("/ws/display")
async def ws_display(ws: WebSocket):
    await ws.accept()
    hub.displays.add(ws)
    await ws.send_json(backgrounds.message(backgrounds.chosen()))  # first: never a black screen
    if hub.live:
        await ws.send_json({"type": "live", **hub.live})
    try:
        while True:
            await ws.receive_text()  # keepalive pings
    except WebSocketDisconnect:
        pass
    finally:
        hub.displays.discard(ws)
