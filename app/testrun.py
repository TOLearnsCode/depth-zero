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
    engine, machine, error."""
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
    return "\n".join(lines) + "\n"
