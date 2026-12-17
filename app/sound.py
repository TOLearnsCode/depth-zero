"""Is sound from the desk reaching the app? Which input is it using?

Small, hardware-free logic around the audio input (the hardware itself is `app/audio.py`):
the remembered input (by name: indexes change between reboots), picking the input to open,
plain-English reasons when it can't be opened, and the five-second "Test sound" that listens
without starting a service.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import audio

PERMISSION_FIX = ("Scripture can't use the microphone. Open System Settings > Privacy & Security > "
                  "Microphone and switch Scripture on (or the app that started it), then press Start again.")
SYSTEM_DEFAULT = "the Mac's default input"


# ------------------------------------------------------------ remembered input

def load_pref(path) -> str | None:
    """The input name chosen in the panel, or None (use the default)."""
    try:
        name = json.loads(Path(path).read_text()).get("device")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) and name.strip() else None


def save_pref(path, name: str | None) -> None:
    path = Path(path)
    if not name:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"device": name}, indent=2))
    os.replace(tmp, path)


# --------------------------------------------------------------- the input list

def refresh_devices() -> None:
    """sounddevice only sees what was plugged in when PortAudio started; re-scan so a desk
    cable plugged in after the app opened shows up. Never while a stream is open."""
    try:
        sd = audio._sd()
        sd._terminate()
        sd._initialize()
    except Exception:  # noqa: BLE001  (no sounddevice here: the list will just be empty)
        pass


def input_devices() -> list[dict]:
    try:
        return audio.list_input_devices()
    except Exception:  # noqa: BLE001
        return []


def default_input_name() -> str | None:
    try:
        return audio._sd().query_devices(kind="input")["name"]
    except Exception:  # noqa: BLE001
        return None


def _match(wanted: str, devices: list[dict]) -> dict | None:
    wanted = wanted.strip()
    if wanted.isdigit():
        return next((d for d in devices if d["index"] == int(wanted)), None)
    for d in devices:  # the exact name first, then a part of it
        if d["name"].lower() == wanted.lower():
            return d
    return next((d for d in devices if wanted.lower() in d["name"].lower()), None)


@dataclass
class Choice:
    """The input to open. `index` None = the Mac's default. `missing` is the remembered input
    that isn't plugged in (we then use the default, and say so)."""
    index: int | None
    name: str | None
    missing: str | None = None

    @property
    def notice(self) -> str:
        if not self.missing:
            return ""
        return (f"Desk feed ({self.missing}) isn't plugged in — using {self.name or SYSTEM_DEFAULT}. "
                "Plug it in, or choose another in Menu > Sound input.")


def pick_input(saved: str | None, configured: str | int | None = None) -> Choice:
    """Remembered input first, then SCRIPTURE_AUDIO_DEVICE, then the Mac's default."""
    devices = input_devices()
    missing = None
    if devices:  # no list at all (no sounddevice) says nothing about any one input
        for wanted in (saved, configured):
            if wanted in (None, ""):
                continue
            hit = _match(str(wanted), devices)
            if hit:
                return Choice(hit["index"], hit["name"], missing)
            if wanted == saved:
                missing = saved
    return Choice(None, default_input_name(), missing)


# ------------------------------------------------------------ why it won't open

_CODE = re.compile(r"PaErrorCode (-?\d+)")


def describe_input_error(exc: BaseException, device: str | None = None) -> tuple[str, str]:
    """(code, one plain line) for an input that can't be opened. The codes are PortAudio's."""
    text = str(exc)
    low = text.lower()
    m = _CODE.search(text)
    pa = int(m.group(1)) if m else None
    name = f"“{device}”" if device else "the input"
    if isinstance(exc, audio.InputLost):
        return "unplugged", (f"The sound input stopped — check that {name} is still plugged in, "
                             "then press Start again.")
    if "permission" in low or "not authorized" in low or "denied" in low or pa == -9999:
        return "permission", PERMISSION_FIX
    if pa == -9996 or "no input device" in low or "invalid device" in low:
        return "not_found", (f"Can't find {name}. Plug it in, or choose another in "
                             "Menu > Sound input.")
    if pa == -9998 or "channel" in low:
        return "no_input", (f"{name[0].upper() + name[1:]} has no sound input. "
                            "Choose another in Menu > Sound input.")
    if pa == -9985 or "unavailable" in low or "in use" in low:
        return "unavailable", (f"{name[0].upper() + name[1:]} is busy or was unplugged. Close any other "
                               "app using it, check the cable, then press Start again.")
    return "other", f"Can't open the sound input ({text or type(exc).__name__}). Choose another in Menu > Sound input."


def silent_message(seconds: float, test: bool = False) -> str:
    n = int(seconds)
    if test:
        return f"The recording has had no sound for {n} seconds."
    return f"No sound for {n} seconds — check the desk cable, the input, or that Scripture is allowed the microphone (System Settings > Privacy & Security > Microphone)."


# ------------------------------------------------------------------ Test sound

class SoundTest:
    """Listens on one input for a few seconds without starting a service (no recording, no
    log, no service clock) and reports levels. One thread; `cancel()` ends it early."""

    def __init__(self, device: int | None, name: str | None, seconds: float, silence_rms: float,
                 on_level, on_done, sample_rate: int = 16_000, tick: float = 0.25):
        self.device, self.name, self.seconds = device, name, seconds
        self.silence_rms, self.sample_rate, self.tick = silence_rms, sample_rate, tick
        self.on_level, self.on_done = on_level, on_done
        self.level = 0.0
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="sound-test")
        self._thread.start()

    def cancel(self, wait: float = 2.0) -> None:
        self._cancel.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(wait)

    def _callback(self, indata, frames, time_info, status):  # sounddevice thread
        mono = indata.mean(axis=1) if getattr(indata, "ndim", 1) > 1 else indata
        self.level = audio.rms(np.asarray(mono))

    def _run(self) -> None:
        peak, result = 0.0, None
        try:
            stream = audio._sd().InputStream(device=self.device, channels=1, samplerate=self.sample_rate,
                                             dtype="float32", blocksize=int(self.sample_rate * 0.1),
                                             callback=self._callback)
            try:
                stream.start()
                end = time.monotonic() + self.seconds
                while time.monotonic() < end and not self._cancel.wait(self.tick):
                    peak = max(peak, self.level)
                    self.on_level(self.level, max(0.0, end - time.monotonic()))
            finally:
                stream.stop()
                stream.close()
            if self._cancel.is_set():
                result = {"cancelled": True}
            else:
                heard = peak > self.silence_rms
                result = {"heard": heard, "peak": peak, "error": None, "code": None,
                          "message": ("Sound is reaching Scripture." if heard else
                                      f"No sound heard in {int(self.seconds)} seconds — check the "
                                      "desk cable or the input.")}
        except Exception as e:  # noqa: BLE001
            code, message = describe_input_error(e, self.name)
            result = {"heard": False, "peak": peak, "error": True, "code": code, "message": message}
        self.on_done({"device": self.name, **result})
