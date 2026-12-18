"""One tidy folder per service, named after its day, for download (.zip) and on disk.

    Transcriptions - Sunday 13 December 2026/
        Service document - Sunday 13 December 2026.docx   the Word + testimonies
        Service document - Sunday 13 December 2026.txt
        Testimonies/Testimony 1 - Grace Okafor.docx        one file per testifier
        The Word/The Word - Sunday 13 December 2026.docx
        Full transcript/Full transcript - ....txt          everything, with times
                        Full transcript (plain) - ....txt
                        Subtitles - ....srt / .vtt
        Scriptures/Scriptures - ....txt / .csv   read or quoted, then possible paraphrases
        Recording/Recording - ....wav                      (optional)
        About these files.txt
"""
from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .document import Part, part_docx, part_text, part_titles, to_docx, to_document_text

MARKER = ".service.json"  # which service a folder on disk belongs to, and what we wrote


def safe(name: str) -> str:
    """A file/folder name that works on macOS, Windows and in a zip."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", name).strip(" .")
    return re.sub(r"\s+", " ", name) or "Untitled"


@dataclass
class Sources:
    """Everything that goes into the folder. Text is given as strings; the recording
    as a path (it can be large)."""
    date: str  # 'Sunday 13 December 2026'
    parts: list[Part]
    transcript: str = ""  # with [MM:SS] markers and scripture tags
    plain: str = ""
    srt: str = ""
    vtt: str = ""
    scriptures: str = ""  # the tidy list (ServiceLog.to_scriptures_txt)
    scriptures_csv: str = ""
    final: bool = False  # from the whole-recording transcript (else the live one)
    recording: Path | None = None
    extra: dict[str, str] = field(default_factory=dict)
    title: str = ""  # optional, from 'Transcribe a recording': heads the document
    source_file: str = ""  # the uploaded recording this was made from


def folder_name(date: str) -> str:
    return safe(f"Transcriptions - {date}")


def build(src: Sources, out: Path) -> list[str]:
    """Write the folder's contents into `out` (which must exist). Returns the
    relative paths written."""
    d = src.date
    files: dict[str, str | bytes | Path] = {}

    title = f"Service — {d}" + (f" — {src.title}" if src.title else "")
    files[f"Service document - {d}.txt"] = to_document_text(src.parts, title)
    docx = _try_docx(lambda p: to_docx(src.parts, p, title), out / f"Service document - {d}.docx")
    if docx:
        files[docx.name] = docx

    for p, t in zip(src.parts, part_titles(src.parts)):
        if p.kind == "testimony":
            folder, name = "Testimonies", t.replace(":", " -")
        elif p.kind == "word":
            folder, name = "The Word", f"{t} - {d}"
        else:  # nothing marked: it is all under Full transcript/
            continue
        rel = f"{folder}/{safe(name)}"
        target = out / folder
        target.mkdir(exist_ok=True)
        written = _try_docx(lambda path: part_docx(p, path, t, d), out / f"{rel}.docx")
        if written:
            files[f"{rel}.docx"] = written
        else:
            files[f"{rel}.txt"] = part_text(p, t, d)

    ft = "Full transcript"
    if src.transcript:
        files[f"{ft}/{ft} - {d}.txt"] = src.transcript
    if src.plain:
        files[f"{ft}/{ft} (plain) - {d}.txt"] = src.plain
    if src.srt:
        files[f"{ft}/Subtitles - {d}.srt"] = src.srt
    if src.vtt:
        files[f"{ft}/Subtitles - {d}.vtt"] = src.vtt
    if src.scriptures:
        files[f"Scriptures/Scriptures - {d}.txt"] = src.scriptures
    if src.scriptures_csv:
        files[f"Scriptures/Scriptures - {d}.csv"] = src.scriptures_csv
    if src.recording and Path(src.recording).exists():
        files[f"Recording/Recording - {d}{Path(src.recording).suffix}"] = Path(src.recording)
    files.update(src.extra)
    files["About these files.txt"] = _about(src, files)

    for rel, content in files.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, Path):
            if content.resolve() != path.resolve():
                _link_or_copy(content, path)
        elif isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
    return sorted(files)


def _try_docx(write, path: Path) -> Path | None:
    try:
        return write(path)
    except ImportError:  # python-docx not installed: text files only
        return None


def _link_or_copy(src: Path, dst: Path) -> None:
    """Hard-link big files (no extra disk space on the same drive), else copy."""
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _about(src: Sources, files: dict) -> str:
    n_test = sum(1 for p in src.parts if p.kind == "testimony")
    has_word = any(p.kind == "word" for p in src.parts)
    lines = ["TEST RUN: a recording played through Scripture to measure this Mac, "
             "not a real service.", ""] if src.date.startswith("TEST - ") else []
    lines += [
        f"Transcriptions for {src.date}",
        "",
        f"Service document - {src.date}  (.docx for Word / Pages, .txt for anything)",
        "    The Word and the testimonies only, tidied into paragraphs.",
        f"Testimonies/  {n_test} testimon{'y' if n_test == 1 else 'ies'}, one file per testifier."
        if n_test else "Testimonies/  none marked this service.",
        "The Word/     the sermon, with the scriptures it mentions." if has_word
        else "The Word/     not marked this service (click 'The Word' when preaching starts).",
        "Full transcript/  everything that was said, with times; subtitles for video.",
        "Scriptures/   scriptures read or quoted, then possible paraphrases, with the time each came up.",
    ]
    if any(k.startswith("Recording/") for k in files):
        lines.append("Recording/    the audio of the service.")
    if src.source_file:
        lines += ["", f'Made from the recording "{src.source_file}": its whole length was '
                      "transcribed in one go, and nobody marked the parts of the service, so "
                      "the document treats everything as the Word unless someone announced a "
                      "testimony out loud."]
    lines += ["", "Transcribed from the whole recording after the service (most accurate)."
              if src.final else
              "Transcribed live during the service. A more accurate version is made from the "
              "recording after Stop is pressed; download again once it says "
              "'Final transcript ready'."]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ on disk

def save_folder(src: Sources, root: Path, service_id: str) -> Path:
    """Write (or refresh) this service's folder under `root`. A second service on the
    same day gets its own folder ('... (2)'). Files we wrote last time are replaced;
    anything else someone put in the folder is left alone."""
    root.mkdir(parents=True, exist_ok=True)
    base = folder_name(src.date)
    n = 1
    while True:
        out = root / (base if n == 1 else f"{base} ({n})")
        owner = _read_marker(out)
        if not out.exists() or owner.get("service") == service_id:
            break
        n += 1
    out.mkdir(exist_ok=True)
    for rel in owner.get("files", []):
        (out / rel).unlink(missing_ok=True)
    written = build(src, out)
    for d in sorted({(out / r).parent for r in owner.get("files", [])}, reverse=True):
        if d != out and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    (out / MARKER).write_text(json.dumps({"service": service_id, "files": written}, indent=1))
    return out


def _read_marker(folder: Path) -> dict:
    try:
        return json.loads((folder / MARKER).read_text())
    except (OSError, ValueError):
        return {}


def zip_folder(folder: Path, zip_path: Path, skip_audio: bool = False) -> Path:
    """Zip `folder` so it unzips to a folder of the same name."""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_dir() or p.name == MARKER:
                continue
            rel = p.relative_to(folder)
            if skip_audio and rel.parts[0] == "Recording":
                continue
            # audio barely compresses; storing it is much faster
            kind = zipfile.ZIP_STORED if p.suffix == ".wav" else zipfile.ZIP_DEFLATED
            z.write(p, f"{folder.name}/{rel.as_posix()}", compress_type=kind)
    return zip_path
