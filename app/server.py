"""FastAPI server: runs the listen -> transcribe -> detect pipeline in a background
thread and talks to the operator panel and display over WebSockets.

    uvicorn app.server:app --host 0.0.0.0 --port 8000
    operator: http://<mac>:8000/      display: http://<mac>:8000/display
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import tempfile
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from .access import is_local, origin_ok
from .bible import Bible
from .config import settings
from .detector import Detector, Suggestion
from .document import build_parts, to_document_text, to_docx
from .package import Sources, safe, save_folder, zip_folder
from .offline import FINAL_SUFFIXES, load_markers, load_segments, post_service
from .incremental import BackgroundProcess, LiveGovernor
from .recorder import WavRecorder
from .sections import KINDS, Section
from .service_log import ServiceLog, fmt_elapsed
from .transcribe import FakeTranscriber, LiveStepper

log = logging.getLogger("scripture")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
STATIC = Path(__file__).parent / "static"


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
        }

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
        try:
            if settings.fake_transcriber:
                transcriber = FakeTranscriber()
                windows = self._fake_windows()
            else:
                from .audio import AudioWindows, rms
                from .transcribe import describe, make_transcriber

                log.info("speech to text: %s", describe())
                transcriber = make_transcriber()
                self.note_model(transcriber)
                self.open_recorder()
                self._audio = AudioWindows(settings.audio_device, settings.sample_rate,
                                           settings.window_seconds, settings.hop_seconds,
                                           sink=self._record)
                windows = iter(self._audio)
            stepper = LiveStepper(transcriber, settings.whisper_prompt)
            last_level = 0.0
            for window in windows:
                if self._stop.is_set():
                    break
                if self._audio and time.time() - last_level > 0.5:
                    last_level = time.time()
                    self.from_thread(self.to_operators({"type": "level", "rms": self._audio.level}))
                skipped = self._audio.skipped if self._audio else 0.0
                if not settings.fake_transcriber and rms(window) < settings.silence_rms:
                    self.govern(0.0, skipped)
                    continue
                began = time.monotonic()
                new = stepper.step(window, " ".join(list(self.transcript)[-30:]))
                self.govern(time.monotonic() - began, skipped)
                self.handle_text(" ".join(new))
        except Exception as e:  # noqa: BLE001
            log.exception("pipeline stopped")
            self.status["error"] = f"{type(e).__name__}: {e}"
        finally:
            self.listening = False
            self.close_recorder(transcribe=True)
            self.from_thread(self.to_operators(self.state()))

    def _fake_windows(self):
        while not self._stop.is_set():
            time.sleep(settings.hop_seconds * 2)
            yield np.zeros(10, dtype=np.float32)

    # -------------------------------------------------------------- recording

    def govern(self, step_seconds: float, skipped: float) -> None:
        """Pause the background transcript while live is behind; resume once it keeps up."""
        if self.bg:
            self.bg.set_paused(self.governor.observe(step_seconds, skipped))

    def start_background(self, wav: Path) -> None:
        """Low-priority worker that transcribes the recording as it grows (Intel only: Apple
        Silicon is fast enough to do the whole file after Stop)."""
        from . import transcribe as t
        if self.bg and self.bg.alive:
            return
        if not settings.background_transcribe or settings.fake_transcriber or t.engine() != "faster":
            return
        try:
            self.bg = BackgroundProcess.spawn(wav)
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
        self.stop_background()  # before the tail pass, which takes over from its saved progress
        r, self.recorder = self.recorder, None
        if not r:
            return
        r.close()
        self.last_recording = r.path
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
                files = post_service(wav, base, self.detector.fresh(), self.post_transcribe, title)
                doc_title = f"Service — {date}" if date else None
                files.update(self._final_documents(files, base, sections, doc_title))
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
            except Exception as e:  # noqa: BLE001
                log.exception("post-service transcription failed")
                self.post = {"state": "error", "files": {}, "service": wav.stem,
                             "error": f"{type(e).__name__}: {e}"}
            self.from_thread(self.to_operators({"type": "post", "post": self.post_public()}))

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
        return Sources(date, parts, read(".txt"), read(".plain.txt"), read(".srt"), read(".vtt"),
                       read(".scriptures.txt"), read(".scriptures.csv"), final=True, recording=wav)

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
        return Sources(date, parts, lg.transcript_text(), lg.transcript_text(False),
                       lg.transcript_srt(), lg.transcript_vtt(), lg.to_chapters(), lg.to_csv(),
                       recording=recording)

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

    def new_service(self) -> None:
        """'New service': finish the old recording (and transcribe it), restart the clock."""
        listening = self.listening
        self.close_recorder(transcribe=True)
        self.detector.reset()
        self.suggestions.clear()
        self.transcript.clear()
        self.log.start()
        self.last_recording = None
        if listening and not settings.fake_transcriber:
            self.open_recorder()

    def start(self) -> None:
        if self.listening:
            return
        self._stop.clear()
        self.log.ensure_started()  # stopping/restarting mid-service keeps the clock
        self.status["error"] = None
        self.listening = True
        self._worker = threading.Thread(target=self._run, daemon=True, name="pipeline")
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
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

    async def clear(self) -> None:
        self.live = None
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
            hub.status["semantic"] = True
        except ImportError as e:
            log.warning("Paraphrase matching disabled (%s): references and quotes still "
                        "work. It needs requirements-mac.txt (not installed on Intel Macs).", e)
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
    if path in OPEN_PATHS or path.startswith("/static/") or _local(request):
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


@app.get("/api/devices")
def api_devices():
    from .audio import list_input_devices

    return list_input_devices()


class InjectBody(BaseModel):
    text: str


@app.post("/api/inject")
def api_inject(body: InjectBody):
    """Feed text as if it had been transcribed (testing / rehearsal without audio)."""
    before = len(hub.suggestions)
    hub.handle_text(body.text)
    return {"new_suggestions": list(hub.suggestions)[: len(hub.suggestions) - before]}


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
    if hub.live:
        await ws.send_json({"type": "live", **hub.live})
    try:
        while True:
            await ws.receive_text()  # keepalive pings
    except WebSocketDisconnect:
        pass
    finally:
        hub.displays.discard(ws)
