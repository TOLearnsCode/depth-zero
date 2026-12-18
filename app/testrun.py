"""'Test with a recording': helpers for playing a sermon file through the live pipeline
(app/audio.py FileAudioSource) and reporting how this Mac coped (<start>.timing.txt)."""
from __future__ import annotations

import re
from pathlib import Path

# what a volunteer is likely to pick (decoded by PyAV, which faster-whisper brings; .wav needs nothing)
AUDIO_EXTENSIONS = {".wav", ".m4a", ".mp3", ".mp4", ".aac", ".flac", ".ogg", ".mov", ".m4v", ".webm"}


def upload_path(directory: Path, filename: str) -> Path | None:
    """Where an uploaded recording is saved (just the file's own name, never a path), or
    None if it is not an audio/video file we can play."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", Path(filename or "").name).strip(" .")
    if not name or Path(name).suffix.lower() not in AUDIO_EXTENSIONS:
        return None
    return Path(directory) / name


def fmt_duration(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    m, s = divmod(s, 60)
    return f"{m} min {s} s" if m else f"{s} s"


def format_timing(info: dict) -> str:
    """The summary the test is for. `info` keys: file, duration, position (seconds played),
    skipped, steps/step_total/step_max (live windows), hop, live_model/live_backup, bg_done
    (seconds the background transcript had finished at Stop; None = not used),
    final_seconds (Stop -> final transcript ready; None = not yet), final_model/final_backup,
    engine, machine, error; optional mac_details and load (lists of lines)."""
    d, played = info["duration"], info["position"]
    skipped = info.get("skipped", 0.0)
    lines = [
        "TEST RUN - timing summary (not a real service)",
        "",
        f"Recording: {info['file']}",
        f"Audio length: {fmt_duration(d)}",
        f"Played: {fmt_duration(played)} (all of it)" if played >= d - 1
        else f"Played: {fmt_duration(played)} of {fmt_duration(d)} (stopped early)",
        "",
    ]
    if skipped < 1:
        lines.append("Live kept up: yes")
    else:
        pct = skipped / played * 100 if played else 0.0
        lines.append(f"Live kept up: NO. Skipped {fmt_duration(skipped)} of audio ({pct:.1f}%): "
                     "the live text jumped ahead instead of falling behind.")
    if info.get("steps"):
        lines.append(f"Live window time: {info['step_total'] / info['steps']:.1f} s on average, "
                     f"{info['step_max']:.1f} s slowest (a new window every {info['hop']:g} s)")
    live = info.get("live_model") or "unknown"
    lines.append(f"Live model: {live}" + (" (backup)" if info.get("live_backup") else ""))
    lines.append("")
    if info.get("bg_done") is None:
        lines.append("Background transcript: not used on this Mac")
    else:
        pct = info["bg_done"] / played * 100 if played else 0.0
        lines.append("Background transcript when Stop was pressed: "
                     f"{fmt_duration(info['bg_done'])} of {fmt_duration(played)} ({pct:.0f}%)")
    if info.get("error"):
        lines.append(f"Final transcript failed: {info['error']}")
    elif info.get("final_seconds") is None:
        lines.append("Stop to final transcript ready: not finished yet")
    else:
        lines.append(f"Stop to final transcript ready: {fmt_duration(info['final_seconds'])}")
        final = info.get("final_model") or "unknown"
        lines.append(f"Final model: {final}" + (" (backup)" if info.get("final_backup") else ""))
    lines += ["", f"Speech engine: {info.get('engine', '')}", f"Machine: {info.get('machine', '')}"]
    if info.get("mac_details"):
        lines += ["", "This Mac"] + list(info["mac_details"])
    if info.get("load"):
        lines += [""] + list(info["load"])
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ this Mac, and how busy it was

def _run(cmd: list[str], timeout: float = 10.0) -> str:
    import subprocess
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def mac_details(run=None) -> list[str]:
    """Model, macOS, processor, cores and memory, one 'Label: value' line each (what's
    unknown is left out). `run` is swapped out by tests."""
    import platform
    run = run or _run
    lines = []
    hw = run(["system_profiler", "SPHardwareDataType"], 20)
    fields = dict(line.strip().split(": ", 1) for line in hw.splitlines() if ": " in line)
    name, ident = fields.get("Model Name", ""), fields.get("Model Identifier") or run(["sysctl", "-n", "hw.model"])
    if name or ident:
        lines.append(f"Model: {name} ({ident})" if name and ident else f"Model: {name or ident}")
    ver = platform.mac_ver()[0] if platform.system() == "Darwin" else ""
    lines.append(f"macOS: {ver}" if ver else f"System: {platform.system()} {platform.release()}")
    cpu = run(["sysctl", "-n", "machdep.cpu.brand_string"]) or fields.get("Processor Name", "")
    phys, logical = run(["sysctl", "-n", "hw.physicalcpu"]), run(["sysctl", "-n", "hw.logicalcpu"])
    import os
    cores = f"{phys} cores ({logical} threads)" if phys.isdigit() and logical.isdigit() \
        else f"{os.cpu_count()} cores"
    lines.append(f"Processor: {cpu + ', ' if cpu else ''}{cores} ({platform.machine()})")
    mem = run(["sysctl", "-n", "hw.memsize"])
    if mem.isdigit():
        lines.append(f"Memory: {int(mem) / 1024 ** 3:.0f} GB")
    return lines


# apps that compete with Scripture for the Mac on a Sunday (matched in process names)
WATCHED_APPS = {"obs": "OBS", "propresenter": "ProPresenter", "wirecast": "Wirecast",
                "zoom.us": "Zoom", "quicktime player": "QuickTime"}


def _sample(run=None) -> dict:
    """One look at the Mac: % of the whole Mac in use, Scripture's own share (this process
    and its children, e.g. the background transcript worker), swap in use, watched apps."""
    import os
    run = run or _run
    cores = os.cpu_count() or 1
    me, total, ours, apps = os.getpid(), 0.0, 0.0, set()
    for line in run(["ps", "-A", "-o", "pid=,ppid=,%cpu=,comm="], 5).splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        try:
            pid, ppid, cpu = int(parts[0]), int(parts[1]), float(parts[2])
        except ValueError:
            continue
        total += cpu
        if me in (pid, ppid):
            ours += cpu
        comm = Path(parts[3]).name.lower()
        for key, label in WATCHED_APPS.items():
            if comm == key or comm.startswith(key):
                apps.add(label)
    swap = None
    m = re.search(r"used = ([\d.]+)M", run(["sysctl", "-n", "vm.swapusage"], 5))
    if m:
        swap = float(m.group(1))
    return {"mac": min(100.0, total / cores), "ours": min(100.0, ours / cores), "swap": swap,
            "apps": apps}


class LoadSampler:
    """Looks at the Mac every `every` seconds during a test, in a thread, split into
    the part while the recording plays and the part after Stop (mark_stopped)."""

    def __init__(self, every: float = 5.0, sample=None):
        import threading
        self.every, self._sample = every, sample or (lambda: _sample())
        self.phases: dict[str, list[dict]] = {"playing": [], "after": []}
        self._phase = "playing"
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="load-sampler")

    def start(self) -> "LoadSampler":
        self._thread.start()
        return self

    def mark_stopped(self) -> None:
        self._phase = "after"

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.phases[self._phase].append(self._sample())
            except Exception:  # noqa: BLE001 - never let a measurement break a test run
                pass
            self._stop.wait(self.every)

    def summary(self) -> list[str]:
        return format_load(self.phases, self.every)


def format_load(phases: dict[str, list[dict]], every: float = 5.0) -> list[str]:
    lines = []
    for key, label in (("playing", "While the recording played"), ("after", "After Stop")):
        s = phases.get(key) or []
        if not s:
            continue
        mac = [x["mac"] for x in s]
        ours = [x["ours"] for x in s]
        lines.append(f"{label}: whole Mac {sum(mac) / len(mac):.0f}% busy on average, "
                     f"{max(mac):.0f}% at most; Scripture {sum(ours) / len(ours):.0f}% on average")
    every_sample = [x for s in phases.values() for x in s]
    if not every_sample:
        return ["How busy the Mac was: not measured"]
    swaps = [x["swap"] for x in every_sample if x.get("swap") is not None]
    if swaps:
        top = max(swaps)
        lines.append(f"Swap (memory spilling to disk): up to {top:.0f} MB"
                     + (" - memory was short" if top - min(swaps) > 200 else ""))
    apps = sorted(set().union(*(x["apps"] for x in every_sample)))
    lines.append("Other apps running: " + (", ".join(apps) if apps
                 else "none of " + ", ".join(sorted(set(WATCHED_APPS.values())))))
    return [f"How busy the Mac was (checked every {every:g} s)"] + lines
