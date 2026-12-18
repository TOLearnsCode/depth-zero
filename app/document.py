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
class Scripture:
    reference: str
    text: str = ""  # the verse(s); empty for a whole chapter


@dataclass
class Part:
    kind: str
    start: float
    end: float
    name: str = ""
    paragraphs: list[str] = field(default_factory=list)
    scriptures: list[Scripture] = field(default_factory=list)  # first mention order, no repeats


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
        mk = tidy_markers(m for m in marks if sec.start <= m.t < stop)
        body = to_text(mine, mk, timestamps=False, paragraph_seconds=45.0)
        name = sec.name
        if sec.kind == "testimony" and not name:
            opening = " ".join(s.text for s in mine if s.start < sec.start + NAME_SEARCH_SECONDS)
            name = guess_name(opening)
        refs = [Scripture(m.reference, "" if m.chapter_only else m.text) for m in mk]
        parts.append(Part(sec.kind, sec.start, min(stop, end_all), name,
                          [p.strip() for p in body.split("\n\n") if p.strip()], refs))
    return parts


def tidy_markers(markers: Iterable[Marker]) -> list[Marker]:
    """What one part shows: confident scriptures only (no paraphrase guesses), each reference
    once at its first mention, and no bare chapter ("John 3") when a verse of that chapter
    is there too."""
    sure = sorted((m for m in markers if m.confident), key=lambda m: m.t)
    specific = {(m.book, m.chapter) for m in sure if m.book and not m.chapter_only}
    out: dict[str, Marker] = {}
    for m in sure:
        if m.chapter_only and (m.book, m.chapter) in specific:
            continue
        out.setdefault(m.reference, m)
    return list(out.values())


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
            out += _body_text(p)
    return "\n".join(out).rstrip() + "\n"


def _body_text(p: Part) -> list[str]:
    """Time span, the paragraphs, then the part's list of scriptures (verse text under each)."""
    out = [_span(p), ""]
    for para in p.paragraphs:
        out += [para, ""]
    if p.scriptures:
        out += ["Scriptures", "----------"]
        for sc in p.scriptures:
            out.append(f"{sc.reference} — {sc.text}" if sc.text else sc.reference)
        out.append("")
    return out


_TAG = re.compile(r"(\[[^\]]+\])")


def to_docx(parts: list[Part], path: Path, title: str | None = None) -> Path:
    """Write a Word document (needs python-docx)."""
    doc = _new_docx()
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
            _docx_body(doc, p)
    path = Path(path)
    doc.save(path)
    return path


def _new_docx():
    from docx import Document  # lazy
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.size = Pt(12)
    return doc


def _docx_body(doc, p: Part) -> None:
    doc.add_paragraph().add_run(_span(p)).italic = True
    for para in p.paragraphs:
        par = doc.add_paragraph()
        for piece in _TAG.split(para):  # scripture references in bold
            if piece:
                par.add_run(piece).bold = bool(_TAG.fullmatch(piece))
    if p.scriptures:
        doc.add_paragraph().add_run("Scriptures").bold = True
        for sc in p.scriptures:
            par = doc.add_paragraph()
            par.add_run(sc.reference).bold = True
            if sc.text:
                par.add_run(" — " + sc.text)


def part_titles(parts: list[Part]) -> list[str]:
    """'Testimony 2: Grace Okafor', 'The Word', 'The Word (part 2)' -- one per part."""
    out, counts = [], {}
    total = {k: sum(1 for p in parts if p.kind == k) for k in {p.kind for p in parts}}
    for p in parts:
        counts[p.kind] = n = counts.get(p.kind, 0) + 1
        if p.kind == "testimony":
            out.append(_testimony_title(n, p))
        else:
            out.append(KINDS[p.kind] + (f" (part {n})" if total[p.kind] > 1 else ""))
    return out


def part_text(p: Part, title: str, subtitle: str | None = None) -> str:
    out = [title, "=" * len(title)]
    if subtitle:
        out.append(subtitle)
    out.append("")
    out += _body_text(p)
    return "\n".join(out).rstrip() + "\n"


def part_docx(p: Part, path: Path, title: str, subtitle: str | None = None) -> Path:
    """One part (e.g. a single testimony) as its own Word document."""
    doc = _new_docx()
    doc.add_heading(title, 0)
    if subtitle:
        doc.add_paragraph(subtitle)
    _docx_body(doc, p)
    path = Path(path)
    doc.save(path)
    return path
