"""The service document: only the Word and the testimonies, laid out for reading.

Built from a transcript (live, or the more accurate whole-recording one), the sections the
operator marked and the scriptures found. Written as plain text and as a Word document with
the same content: a short details block, an index of the scriptures, the sermon in timed
stretches with each verse shown where it was preached, and the full list at the end.
Layout only: the speaker's words are never changed, and nothing is summarised.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

from .sections import DOCUMENTED, KINDS, Section, guess_name
from .service_log import how_found
from .transcript import (QUOTE_MIN_CONFIDENCE, Marker, Segment, fmt_elapsed, is_sure,
                         paragraphs, sentence_at, sentences, spoken_at, wrap)

NAME_SEARCH_SECONDS = 120.0  # look for an unnamed testifier's name this far in
SAME_MOMENT = 20.0  # matches this close together can be of one spoken phrase ...
SAME_PHRASE = 4  # ... when their verses share this many words running
STRETCH_MIN = 180.0  # not a new heading within this of the last one
STRETCH_MAX = 240.0  # a heading with just the time when no scripture is announced this long
BLOCK_WORDS = 90  # a longer passage is cut short where preached, whole in the list
HOW_MADE = ("Written automatically from the recording. Check names and key quotes against "
            "the audio.")
POSSIBLE = "Possible matches, please check"


@dataclass
class Scripture:
    reference: str
    text: str = ""  # the verse(s); empty for a whole chapter
    time: float = 0.0  # first mention
    how: str = ""  # "said aloud, quoted"; "" when unknown (older files)
    similar: list[str] = field(default_factory=list)  # near-identical verses for the same words


@dataclass
class Block:
    kind: str  # heading | para | verse
    text: str
    time: float = 0.0
    scripture: Scripture | None = None


@dataclass
class Part:
    kind: str
    start: float
    end: float
    name: str = ""
    blocks: list[Block] = field(default_factory=list)
    scriptures: list[Scripture] = field(default_factory=list)  # certain, in order of time
    possible: list[Scripture] = field(default_factory=list)  # to be checked by a person
    length: float = 0.0  # of the whole recording

    @property
    def paragraphs(self) -> list[str]:
        return [b.text for b in self.blocks if b.kind == "para"]


# ---------------------------------------------------------------- which scriptures

@dataclass
class _Found:
    reference: str
    text: str
    book: int
    chapter: int
    chapter_only: bool
    verses: tuple[int, int] | None
    sure: bool = False
    sources: set[str] = field(default_factory=set)
    confidence: float = 0.0
    live: bool = False
    times: list[float] = field(default_factory=list)
    similar: list[str] = field(default_factory=list)

    @property
    def quote_only(self) -> bool:
        return self.sources == {"quote"} and not self.live

    @property
    def rank(self) -> tuple:
        return (self.sure, self.live, "reference" in self.sources, len(self.sources),
                self.confidence)


def _verses(reference: str) -> tuple[int, int] | None:
    m = re.search(r":(\d+)(?:-(\d+))?$", reference)
    return (int(m[1]), int(m[2] or m[1])) if m else None


def _share_phrase(a: str, b: str) -> bool:
    x, y = (re.findall(r"[a-z]+", t.lower()) for t in (a, b))
    return SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size >= SAME_PHRASE


def _absorb(into: _Found, other: _Found) -> None:
    into.sources |= other.sources
    into.live |= other.live
    into.sure |= other.sure
    into.confidence = max(into.confidence, other.confidence)
    into.times += other.times


def collect(markers: Iterable[Marker], quote_min: float = QUOTE_MIN_CONFIDENCE) -> list[_Found]:
    """One entry per passage, in order of time. Paraphrase guesses are left out; a verse
    inside a listed range, a bare chapter beside one of its verses, and near-identical
    verses matched to the same spoken words are folded together."""
    found: dict[str, _Found] = {}
    for m in sorted(markers, key=lambda m: m.t):
        if not m.confident:
            continue
        f = found.get(m.reference)
        if f is None:
            f = found[m.reference] = _Found(
                m.reference, "" if m.chapter_only else m.text, m.book, m.chapter, m.chapter_only,
                None if m.chapter_only else _verses(m.reference))
        f.sure |= is_sure(m, quote_min)
        f.sources |= set(m.sources)
        f.confidence = max(f.confidence, m.confidence)
        f.live |= m.live
        f.times.append(m.t)
    items = list(found.values())

    # a range swallows the verses inside it
    for big in sorted(items, key=lambda f: -(f.verses[1] - f.verses[0]) if f.verses else 0):
        for small in list(items):
            if (small is not big and big in items and big.book and big.verses and small.verses
                    and (small.book, small.chapter) == (big.book, big.chapter)
                    and big.verses[0] <= small.verses[0] and small.verses[1] <= big.verses[1]):
                _absorb(big, small)
                items.remove(small)

    # near-identical verses for one phrase: keep the best, name the others
    kept: list[_Found] = []
    for f in sorted(items, key=lambda f: (f.rank, -min(f.times)), reverse=True):
        best = next((k for k in kept if f.quote_only and _same_words(k, f)), None)
        if best is None:
            kept.append(f)
        else:
            best.similar += [f.reference, *f.similar]

    specific = {(f.book, f.chapter) for f in kept if f.book and not f.chapter_only}
    kept = [f for f in kept if not (f.chapter_only and (f.book, f.chapter) in specific)]
    return sorted(kept, key=lambda f: min(f.times))


def _same_words(a: _Found, b: _Found) -> bool:
    """Was every mention of `b` a lookalike heard while `a` was being said?"""
    if not all(any(abs(x - y) <= SAME_MOMENT for x in a.times) for y in b.times):
        return False  # it also came up on its own: keep it
    if (a.verses and b.verses and (a.book, a.chapter) == (b.book, b.chapter)
            and a.verses != b.verses and a.text != b.text
            and abs(a.verses[0] - b.verses[0]) <= 1):
        return False  # neighbouring verses of one chapter: a reading, not a lookalike
    return _share_phrase(a.text, b.text)


def _scripture(f: _Found) -> Scripture:
    how = how_found(sorted(f.sources), [1.0] if f.live else []) if f.sources or f.live else ""
    return Scripture(f.reference, f.text, min(f.times), how, f.similar)


# ---------------------------------------------------------------- the sermon

def _anchors(found: list[_Found]) -> list[_Found]:
    """The announced scriptures that head a stretch: said aloud (or sent live), at least
    STRETCH_MIN apart. A verse is preferred to a bare chapter announced just before it."""
    said = [f for f in found if f.sure and (f.live or not f.sources or "reference" in f.sources)]
    out: list[_Found] = []
    for f in said:
        t = min(f.times)
        if out and t - min(out[-1].times) < STRETCH_MIN:
            continue
        near = [g for g in said if 0 <= min(g.times) - t <= 45 and not g.chapter_only]
        out.append(near[0] if f.chapter_only and near else f)
    return out


def _short(text: str) -> str:
    toks = text.split()
    if len(toks) <= BLOCK_WORDS:
        return text
    cut = " ".join(toks[:BLOCK_WORDS // 2]).rstrip(",;:")
    return f"{cut} … (the full text is in the Scriptures list at the end)"


def _layout(segs: list[Segment], found: list[_Found], shown: set[str],
            headings: bool) -> list[Block]:
    sure = [f for f in found if f.sure]
    anchors = _anchors(sure) if headings else []

    def began(t: float) -> float:
        """The start of the segment being spoken at `t` (saved times are rounded)."""
        return next((s.start for s in reversed(segs) if s.start <= t + 0.06), t)

    paras = paragraphs(sentences(segs), [began(min(f.times)) for f in anchors])
    if not paras:
        return []

    flat = [s for para in paras for s in para]
    where = [(i, j) for i, para in enumerate(paras) for j in range(len(para))]

    def place(t: float) -> tuple[int, int]:
        """(paragraph, sentence) being spoken at time t."""
        return where[sentence_at(flat, t)]

    heads = {place(spoken_at(segs, min(f.times)))[0]: f.reference for f in anchors}
    verses: dict[int, list[Scripture]] = {}
    tags: dict[tuple[int, int], list[str]] = {}
    for f in sure:
        last_time, last_para = None, None
        for t in sorted(f.times):
            i, j = place(spoken_at(segs, t))
            if f.reference not in shown:
                shown.add(f.reference)
                if not f.text:
                    tags.setdefault((i, j), []).append(f"[{f.reference}]")
                else:
                    verses.setdefault(i, []).append(_scripture(f))
            elif i != last_para and (last_time is None or t - last_time > 60):
                tags.setdefault((i, j), []).append(f"[{f.reference}]")
            last_time, last_para = t, i

    out: list[Block] = []
    last_head = None
    for i, para in enumerate(paras):
        start = para[0].start
        if headings and (i in heads or last_head is None or start - last_head >= STRETCH_MAX):
            # a time-only heading would only crowd an announced one that follows shortly
            soon = any(k > i and paras[k][0].start - start < STRETCH_MIN / 2 for k in heads)
            if i in heads or not soon or last_head is None:
                label = f"{fmt_elapsed(start)}  {heads.get(i, '')}".rstrip()
                out.append(Block("heading", label, start))
                last_head = start
        text = " ".join(x for j, s in enumerate(para) for x in (s.text, *tags.get((i, j), [])))
        out.append(Block("para", text, start))
        out += [Block("verse", _short(sc.text), sc.time, sc) for sc in verses.get(i, [])]
    return out


def build_parts(segments: Iterable[Segment], sections: Iterable[Section],
                markers: Iterable[Marker] = (), quote_min: float | None = None) -> list[Part]:
    """Cut the transcript at the section starts; keep the Word and testimonies.
    Without any marked sections the whole transcript is one part ('other')."""
    if quote_min is None:
        from .config import settings
        quote_min = settings.document_quote_min_confidence
    segs = [s for s in segments if s.text.strip()]
    marks = sorted(markers, key=lambda m: m.t)
    secs = sorted(sections, key=lambda s: s.start)
    if not secs:
        secs = [Section(0, "other", 0.0)]
    end_all = max((s.end for s in segs), default=0.0)
    parts: list[Part] = []
    shown: set[str] = set()  # verses already printed in full where they were preached
    for i, sec in enumerate(secs):
        if sec.kind not in DOCUMENTED and len(secs) > 1:
            continue
        stop = secs[i + 1].start if i + 1 < len(secs) else float("inf")
        mine = [s for s in segs if sec.start <= (s.start + s.end) / 2 < stop]
        if not mine:
            continue
        found = collect((m for m in marks if sec.start <= m.t < stop), quote_min)
        name = sec.name
        if sec.kind == "testimony" and not name:
            opening = " ".join(s.text for s in mine if s.start < sec.start + NAME_SEARCH_SECONDS)
            name = guess_name(opening)
        parts.append(Part(
            sec.kind, sec.start, min(stop, end_all), name,
            _layout(mine, found, shown, headings=sec.kind != "testimony"),
            [_scripture(f) for f in found if f.sure],
            [_scripture(f) for f in found if not f.sure], end_all))
    return parts


# ---------------------------------------------------------------- shared content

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


def _span(p: Part) -> str:
    return f"{fmt_elapsed(p.start)}–{fmt_elapsed(p.end)}"


def _listed(parts: list[Part], name: str) -> list[Scripture]:
    """The scriptures (or possible matches) of these parts, once each, in order of time."""
    out: dict[str, Scripture] = {}
    for sc in sorted((s for p in parts for s in getattr(p, name)), key=lambda s: s.time):
        out.setdefault(sc.reference, sc)
    return list(out.values())


def _details(parts: list[Part], title: str | None) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if title and title.startswith("Service — "):
        rows.append(("Date", title.split(" — ")[1]))
    if not parts:
        return rows
    rows.append(("Length", fmt_elapsed(max(p.length for p in parts))))
    for p, t in zip(parts, part_titles(parts)):
        rows.append((t.replace(":", " -") if p.kind != "other" else "Whole recording", _span(p)))
    rows.append(("Scriptures", str(len(_listed(parts, "scriptures")))))
    return rows


def _entry(sc: Scripture) -> str:
    return fmt_elapsed(sc.time).rjust(7) + "  " + sc.reference


def _extra(sc: Scripture) -> list[str]:
    # a no-break space keeps "2 Thessalonians 3:6" on one line when wrapped
    refs = ", ".join(r.replace(" ", "\u00a0") for r in sc.similar)
    return [f"also similar to {refs}"] if sc.similar else []


# ---------------------------------------------------------------- plain text

def _title(text: str, rule: str = "=") -> list[str]:
    return [text, rule * len(text), ""]


def _index_text(parts: list[Part]) -> list[str]:
    listed = _listed(parts, "scriptures")
    if not listed:
        return []
    width = max(len(sc.reference) for sc in listed)
    return _title("SCRIPTURES IN THIS SERVICE") + [
        f"{fmt_elapsed(sc.time).rjust(7)}  {sc.reference.ljust(width)}  {sc.how}".rstrip()
        for sc in listed] + [""]


def _body_text(p: Part) -> list[str]:
    out: list[str] = []
    for b in p.blocks:
        if b.kind == "heading":
            out += [""] + _title(b.text, "-")
        elif b.kind == "para":
            out += [wrap(b.text), ""]
        else:
            out += [" " * 6 + b.scripture.reference, wrap(b.text, indent=" " * 6), ""]
    return out


def _lists_text(parts: list[Part]) -> list[str]:
    out: list[str] = []
    for head, name in (("SCRIPTURES", "scriptures"), (POSSIBLE.upper(), "possible")):
        listed = _listed(parts, name)
        if not listed:
            continue
        out += [""] + _title(head)
        for sc in listed:
            out.append(_entry(sc) + (f"  ({sc.how})" if sc.how else ""))
            out += [wrap(t, indent=" " * 9).replace("\u00a0", " ")
                    for t in [sc.text, *_extra(sc)] if t]
            out.append("")
    return out


def _head_text(parts: list[Part], title: str | None) -> list[str]:
    out = _title(title) if title else []
    rows = _details(parts, title)
    if rows:
        width = max(len(k) for k, _ in rows) + 1
        out += [f"{(k + ':').ljust(width)}  {v}" for k, v in rows] + ["", wrap(HOW_MADE), ""]
    return out + _index_text(parts)


def to_document_text(parts: list[Part], title: str | None = None) -> str:
    out = _head_text(parts, title)
    if not parts:
        out.append("Nothing to document yet: mark The Word or a Testimony in the operator panel.")
    titles = dict(zip(map(id, parts), part_titles(parts)))
    for kind, group in _groups(parts):
        out += [""] + _title(_group_title(kind, group).upper())
        for p in group:
            if kind == "testimony":
                out += _title(titles[id(p)], "-")
            elif len(group) > 1:
                out += _title(titles[id(p)], "=")
            out += _body_text(p)
    out += _lists_text(parts)
    return _tidy(out)


def part_text(p: Part, title: str, subtitle: str | None = None) -> str:
    out = _title(title) + ([f"{subtitle}  ·  {_span(p)}" if subtitle else _span(p), ""])
    out += [wrap(HOW_MADE), ""] + _index_text([p]) + _body_text(p) + _lists_text([p])
    return _tidy(out)


def _tidy(lines: list[str]) -> str:
    return re.sub(r"\n{3,}", "\n\n\n", "\n".join(lines)).rstrip() + "\n"


# ---------------------------------------------------------------- Word

_TAG = re.compile(r"(\[[^\]]+\])")


def _new_docx(header: str | None = None):
    from docx import Document  # lazy
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    for section in doc.sections:  # A4
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(2.4)
        section.top_margin = section.bottom_margin = Cm(2.2)

    def style(name, size, font="Georgia", before=0, after=8, bold=None, colour=None):
        s = doc.styles[name]
        s.font.name, s.font.size = font, Pt(size)
        fonts = s.element.get_or_add_rPr().get_or_add_rFonts()
        for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn("w:" + attr), None)  # theme fonts would win over the name
        fonts.set(qn("w:eastAsia"), font)
        fonts.set(qn("w:cs"), font)
        if bold is not None:
            s.font.bold = bold
        if colour:
            s.font.color.rgb = RGBColor.from_string(colour)
        s.paragraph_format.space_before = Pt(before)
        s.paragraph_format.space_after = Pt(after)
        return s

    style("Normal", 11.5).paragraph_format.line_spacing = 1.2
    style("Title", 20, "Arial", after=6, colour="1F2A44")
    style("Heading 1", 15, "Arial", before=22, after=8, bold=True, colour="1F2A44")
    style("Heading 2", 12.5, "Arial", before=16, after=6, bold=True, colour="1F2A44")
    for name, size, indent in (("Scripture", 10.5, 0.9), ("Details", 10, 0),
                               ("Scripture Entry", 11, 0)):
        s = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        s.base_style = doc.styles["Normal"]
        style(name, size, after=2 if name == "Details" else 8)
        s.paragraph_format.left_indent = Cm(indent)
    doc.styles["Scripture"].paragraph_format.right_indent = Cm(0.9)
    doc.styles["Scripture"].font.color.rgb = RGBColor(0x40, 0x40, 0x40)
    doc.styles["Scripture Entry"].paragraph_format.keep_with_next = True

    section = doc.sections[0]
    if header:
        section.header.paragraphs[0].text = header
        section.header.paragraphs[0].style = doc.styles["Details"]
    foot = section.footer.paragraphs[0]
    foot.style = doc.styles["Details"]
    foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    foot.add_run("Page ")
    _field(foot, "PAGE")
    foot.add_run(" of ")
    _field(foot, "NUMPAGES")
    return doc


def _field(paragraph, code: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    field_ = OxmlElement("w:fldSimple")
    field_.set(qn("w:instr"), code)
    run, text = OxmlElement("w:r"), OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field_.append(run)
    paragraph._p.append(field_)


def _docx_table(doc, rows: list[tuple], widths: tuple) -> None:
    from docx.shared import Cm

    table = doc.add_table(rows=len(rows), cols=len(widths))
    table.autofit = False  # keep the columns as set, in Word too
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)  # the grid should agree with the cell widths
    for row, values in zip(table.rows, rows):
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = Cm(width)
            cell.text = value
            cell.paragraphs[0].style = doc.styles["Details"]


def _docx_index(doc, parts: list[Part]) -> None:
    listed = _listed(parts, "scriptures")
    if listed:
        doc.add_heading("Scriptures in this service", 1)
        _docx_table(doc, [(fmt_elapsed(sc.time), sc.reference, sc.how) for sc in listed],
                    (2.0, 6.5, 7.5))


def _docx_body(doc, p: Part) -> None:
    for b in p.blocks:
        if b.kind == "heading":
            doc.add_heading(b.text, 2)
        elif b.kind == "para":
            par = doc.add_paragraph()
            for piece in _TAG.split(b.text):  # scripture references in bold
                if piece:
                    par.add_run(piece).bold = bool(_TAG.fullmatch(piece))
        else:
            par = doc.add_paragraph(style="Scripture")
            par.add_run(b.scripture.reference).bold = True
            par.add_run().add_break()
            par.add_run(b.text).italic = True


def _docx_lists(doc, parts: list[Part]) -> None:
    for head, name in (("Scriptures", "scriptures"), (POSSIBLE, "possible")):
        listed = _listed(parts, name)
        if not listed:
            continue
        doc.add_heading(head, 1)
        for sc in listed:
            par = doc.add_paragraph(style="Scripture Entry")
            par.add_run(f"{fmt_elapsed(sc.time)}  {sc.reference}").bold = True
            if sc.how:
                par.add_run(f"  ({sc.how})")
            for text in [sc.text, *_extra(sc)]:
                if text:
                    doc.add_paragraph(text, style="Scripture")


def to_docx(parts: list[Part], path: Path, title: str | None = None) -> Path:
    """Write a Word document (needs python-docx)."""
    doc = _new_docx(title)
    if title:
        doc.add_heading(title, 0)
    rows = _details(parts, title)
    if rows:
        _docx_table(doc, rows, (4.5, 11.5))
        doc.add_paragraph(HOW_MADE, style="Details")
    if not parts:
        doc.add_paragraph("Nothing to document yet: mark The Word or a Testimony "
                          "in the operator panel.")
    _docx_index(doc, parts)
    titles = dict(zip(map(id, parts), part_titles(parts)))
    for kind, group in _groups(parts):
        if kind == "testimony" or len(group) == 1:
            doc.add_heading(_group_title(kind, group), 1)
        for p in group:
            if kind == "testimony":
                doc.add_heading(titles[id(p)], 2)
            elif len(group) > 1:
                doc.add_heading(titles[id(p)], 1)
            _docx_body(doc, p)
    _docx_lists(doc, parts)
    path = Path(path)
    doc.save(path)
    return path


def part_docx(p: Part, path: Path, title: str, subtitle: str | None = None) -> Path:
    """One part (e.g. a single testimony) as its own Word document."""
    doc = _new_docx(f"{title}  ·  {subtitle}" if subtitle else title)
    doc.add_heading(title, 0)
    if subtitle:
        doc.add_paragraph(subtitle)
    doc.add_paragraph(f"{_span(p)}. {HOW_MADE}", style="Details")
    _docx_index(doc, [p])
    _docx_body(doc, p)
    _docx_lists(doc, [p])
    path = Path(path)
    doc.save(path)
    return path
