"""The service document: only the Word and the testimonies, cleaned up for reading.

Built from a transcript (live, or the more accurate whole-recording one) and the
sections the operator marked. Written as plain text and as a Word document.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .sections import DOCUMENTED, KINDS, Section, guess_name
from .transcript import Marker, Segment, fmt_elapsed, to_text

NAME_SEARCH_SECONDS = 120.0  # look for an unnamed testifier's name this far in


@dataclass
class Part:
    kind: str
    start: float
    end: float
    name: str = ""
    paragraphs: list[str] = field(default_factory=list)
    scriptures: list[str] = field(default_factory=list)

    @property
    def heading(self) -> str:
        return KINDS[self.kind]


def build_parts(segments: Iterable[Segment], sections: Iterable[Section],
                markers: Iterable[Marker] = ()) -> list[Part]:
    """Cut the transcript at the section starts; keep the Word and testimonies.
    Without any marked sections the whole transcript is one part ('other')."""
    segs = [s for s in segments if s.text.strip()]
    marks = sorted(markers, key=lambda m: m.t)
    secs = sorted(sections, key=lambda s: s.start)
    if not secs:
        secs = [Section(0, "other", 0.0)]
    end_all = max((s.end for s in segs), default=0.0)
    parts: list[Part] = []
    for i, sec in enumerate(secs):
        if sec.kind not in DOCUMENTED and len(secs) > 1:
            continue
        stop = secs[i + 1].start if i + 1 < len(secs) else float("inf")
        mine = [s for s in segs if sec.start <= (s.start + s.end) / 2 < stop]
        if not mine:
            continue
        mk = [m for m in marks if sec.start <= m.t < stop]
        body = to_text(mine, mk, timestamps=False, paragraph_seconds=45.0)
        name = sec.name
        if sec.kind == "testimony" and not name:
            opening = " ".join(s.text for s in mine if s.start < sec.start + NAME_SEARCH_SECONDS)
            name = guess_name(opening)
        refs = list(dict.fromkeys(m.reference for m in mk))
        parts.append(Part(sec.kind, sec.start, min(stop, end_all), name,
                          [p for p in body.split("\n\n") if p.strip()], refs))
    return parts


def _groups(parts: list[Part]) -> list[tuple[str, list[Part]]]:
    """Group by kind, in the order each kind first appears."""
    order: list[str] = []
    for p in parts:
        if p.kind not in order:
            order.append(p.kind)
    return [(k, [p for p in parts if p.kind == k]) for k in order]


def _testimony_title(n: int, p: Part) -> str:
    return f"Testimony {n}: {p.name or 'Name not given'}"


def _group_title(kind: str, parts: list[Part]) -> str:
    if kind == "testimony":
        return "Testimonies"
    if kind == "other":
        return "Transcript (no sections were marked)"
    return KINDS[kind]


def _span(p: Part) -> str:
    return f"{fmt_elapsed(p.start)}–{fmt_elapsed(p.end)}"


def to_document_text(parts: list[Part], title: str | None = None) -> str:
    out: list[str] = []
    if title:
        out += [title, "=" * len(title), ""]
    if not parts:
        out.append("Nothing to document yet: mark The Word or a Testimony in the operator panel.")
    for kind, group in _groups(parts):
        head = _group_title(kind, group).upper()
        out += [head, "=" * len(head), ""]
        for n, p in enumerate(group, 1):
            if kind == "testimony":
                sub = _testimony_title(n, p)
                out += [sub, "-" * len(sub)]
            elif len(group) > 1:
                out += [f"Part {n}", "-" * 6]
            meta = _span(p)
            if p.scriptures:
                meta += " · Scriptures: " + ", ".join(p.scriptures)
            out += [meta, ""]
            for para in p.paragraphs:
                out += [para, ""]
    return "\n".join(out).rstrip() + "\n"


_TAG = re.compile(r"(\[[^\]]+\])")


def to_docx(parts: list[Part], path: Path, title: str | None = None) -> Path:
    """Write a Word document (needs python-docx)."""
    from docx import Document  # lazy
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.size = Pt(12)
    if title:
        doc.add_heading(title, 0)
    if not parts:
        doc.add_paragraph("Nothing to document yet: mark The Word or a Testimony "
                          "in the operator panel.")
    for kind, group in _groups(parts):
        doc.add_heading(_group_title(kind, group), 1)
        for n, p in enumerate(group, 1):
            if kind == "testimony":
                doc.add_heading(_testimony_title(n, p), 2)
            elif len(group) > 1:
                doc.add_heading(f"Part {n}", 2)
            meta = doc.add_paragraph()
            run = meta.add_run(_span(p) + (" · Scriptures: " + ", ".join(p.scriptures)
                                           if p.scriptures else ""))
            run.italic = True
            for para in p.paragraphs:
                par = doc.add_paragraph()
                for piece in _TAG.split(para):  # scripture tags in bold
                    if piece:
                        par.add_run(piece).bold = bool(_TAG.fullmatch(piece))
    path = Path(path)
    doc.save(path)
    return path
