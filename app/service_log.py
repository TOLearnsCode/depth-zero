"""Service log: when each scripture was mentioned and when it went live.

Times are stored both as wall-clock (ISO) and as elapsed seconds since the service
started, so the log lines up with a recording / livestream (e.g. YouTube chapters).
Each session is saved to data/logs/<start time>.json after every change, and the
live transcript is appended to data/logs/<start time>.transcript.jsonl as it arrives.
"""
from __future__ import annotations

import csv
import io
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .config import settings
from .sections import Sections
from .transcript import Marker, Segment, fmt_elapsed, to_srt, to_text, to_vtt

GROUP_CONFIDENT = "Read or quoted"
GROUP_PARAPHRASE = "Possible paraphrases"
MERGE_WINDOW = 60.0  # repeat mentions of the same verse within this many seconds update one entry


@dataclass
class LogEntry:
    id: int
    key: str
    reference: str
    text: str
    elapsed: float  # seconds since service start, first mention
    at: str  # ISO wall-clock time of first mention
    confidence: float
    sources: list[str]
    book: int
    chapter: int
    verse_start: int
    verse_end: int
    chapter_only: bool = False
    trigger: str = ""
    mentions: list[float] = field(default_factory=list)  # elapsed of every mention
    live_at: list[float] = field(default_factory=list)  # elapsed of every send-live

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time"] = fmt_elapsed(self.elapsed)
        d["live_times"] = [fmt_elapsed(t) for t in self.live_at]
        return d


CONFIDENT_SOURCES = {"reference", "quote"}


def is_confident(e: LogEntry) -> bool:
    """Said aloud as a reference, heard as a quote, or sent live: not a paraphrase guess."""
    return bool(e.live_at) or bool(CONFIDENT_SOURCES & set(e.sources))


def how_found(sources: list[str], live_at: list[float]) -> str:
    """Plain words for how a scripture was found."""
    how = []
    if "reference" in sources:
        how.append("said aloud")
    if "quote" in sources:
        how.append("quoted")
    if live_at:
        how.append("sent live")
    return ", ".join(how) or "possible paraphrase"


class ServiceLog:
    def __init__(self, directory: Path | None = None):
        self.directory = directory
        self.entries: list[LogEntry] = []
        self.segments: list[Segment] = []
        self.started_at: float | None = None
        self.test = False  # a played-back recording ('Test with a recording'), not a real service
        self.sections = Sections()
        self._next_id = 1

    # ----------------------------------------------------------------- session

    def start(self, now: float | None = None, test: bool = False) -> None:
        """Begin a new service (clears the log). `test`: marked TEST in every title and
        folder name so it can never be mistaken for a real service."""
        self.test = test
        self.entries.clear()
        self.segments.clear()
        self.sections.clear()
        self._next_id = 1
        self.started_at = time.time() if now is None else now

    def ensure_started(self, now: float | None = None) -> None:
        if self.started_at is None:
            self.start(now)

    def elapsed(self, now: float | None = None) -> float:
        now = time.time() if now is None else now
        return 0.0 if self.started_at is None else now - self.started_at

    # ----------------------------------------------------------------- events

    def _find_recent(self, key: str, elapsed: float) -> LogEntry | None:
        for e in reversed(self.entries):
            if e.key == key and elapsed - (e.mentions[-1] if e.mentions else e.elapsed) <= MERGE_WINDOW:
                return e
        return None

    def add_text(self, text: str, now: float | None = None, max_len: float = 8.0) -> Segment | None:
        """Record newly transcribed words. The segment runs from the end of the
        previous one to now, but after a silence no longer than the words take to say
        (about 2 a second, at most `max_len`), so text after a pause is not dated back
        into the silence (or into the previous part of the service)."""
        text = text.strip()
        if not text:
            return None
        now = time.time() if now is None else now
        self.ensure_started(now)
        end = round(self.elapsed(now), 2)
        prev_end = self.segments[-1].end if self.segments else 0.0
        spoken = min(max_len, max(1.0, len(text.split()) / 2.0))
        seg = Segment(max(prev_end, end - spoken, 0.0), end, text)
        self.segments.append(seg)
        path = self._path(".transcript.jsonl")
        if path:
            with path.open("a") as f:
                f.write(json.dumps(seg.to_dict()) + "\n")
        return seg

    def markers(self) -> list[Marker]:
        """Every mention, flagged `confident` per verse (a verse that was confidently
        found anywhere counts everywhere), with its verse text and how it was found."""
        by_key: dict[str, list[LogEntry]] = {}
        for e in self.entries:
            by_key.setdefault(e.key, []).append(e)
        out = []
        for e in self.entries:
            same = by_key[e.key]
            sources = sorted({s for x in same for s in x.sources})
            sure = any(is_confident(x) for x in same)
            best = max(x.confidence for x in same)
            live = any(x.live_at for x in same)
            out += [Marker(t, e.reference, e.text, sure, e.chapter_only, e.book, e.chapter,
                           sources, best, live) for t in e.mentions]
        return out

    def title(self) -> str | None:
        if self.started_at is None:
            return None
        return (f"Service transcript — {self.date_label()}, "
                f"{datetime.fromtimestamp(self.started_at):%H:%M}")

    def date_label(self) -> str | None:
        """'Sunday 13 December 2026': the day of this service ('TEST - ...' for a test)."""
        if self.started_at is None:
            return None
        d = datetime.fromtimestamp(self.started_at)
        return ("TEST - " if self.test else "") + f"{d:%A} {d.day} {d:%B %Y}"

    def document_title(self) -> str | None:
        return None if self.started_at is None else "Service — " + self.date_label()

    def transcript_text(self, timestamps: bool = True) -> str:
        return to_text(self.segments, self.markers(), timestamps=timestamps, title=self.title(),
                       quote_min=settings.document_quote_min_confidence)

    def transcript_srt(self) -> str:
        return to_srt(self.segments)

    def transcript_vtt(self) -> str:
        return to_vtt(self.segments)

    def mention(self, item: dict, now: float | None = None) -> LogEntry:
        """Record a detected scripture (a Suggestion dict)."""
        now = time.time() if now is None else now
        self.ensure_started(now)
        el = self.elapsed(now)
        e = self._find_recent(item["key"], el)
        if e:
            e.confidence = max(e.confidence, item["confidence"])
            e.sources = sorted(set(e.sources) | set(item["sources"]))
            if el - e.mentions[-1] > 5:
                e.mentions.append(round(el, 1))
        else:
            e = self._new(item, el, now)
        self.save()
        return e

    def went_live(self, item: dict, now: float | None = None) -> LogEntry:
        """Record that a verse was sent to the screen (detected or typed in)."""
        now = time.time() if now is None else now
        self.ensure_started(now)
        el = self.elapsed(now)
        key = item.get("key") or ""
        e = next((x for x in reversed(self.entries) if x.key == key), None)
        if e is None:
            e = self._new({**item, "sources": item.get("sources") or ["manual"]}, el, now)
        e.live_at.append(round(el, 1))
        self.save()
        return e

    def _new(self, item: dict, el: float, now: float) -> LogEntry:
        e = LogEntry(
            id=self._next_id, key=item.get("key") or "", reference=item["reference"],
            text=item.get("text", ""), elapsed=round(el, 1),
            at=datetime.fromtimestamp(now).isoformat(timespec="seconds"),
            confidence=item.get("confidence", 1.0), sources=list(item.get("sources") or []),
            book=item.get("book", 0), chapter=item.get("chapter", 0),
            verse_start=item.get("verse_start", 0), verse_end=item.get("verse_end", 0),
            chapter_only=item.get("chapter_only", False), trigger=item.get("trigger", ""),
            mentions=[round(el, 1)],
        )
        self._next_id += 1
        self.entries.append(e)
        return e

    # ----------------------------------------------------------------- output

    def to_list(self) -> list[dict]:
        return [e.to_dict() for e in self.entries]

    def scripture_rows(self) -> list[dict]:
        """One row per reference, oldest first: repeats merged (times, sources, best
        confidence). 'Read or quoted' = said aloud, quoted or sent live; the rest are
        possible paraphrases. A chapter-only mention ("turn to John 3") is dropped when
        a verse of that chapter was confidently found too."""
        merged: dict[str, dict] = {}
        for e in self.entries:
            r = merged.get(e.key)
            if r is None:
                r = merged[e.key] = {
                    "key": e.key, "reference": e.reference, "text": e.text, "elapsed": e.elapsed,
                    "at": e.at, "confidence": e.confidence, "sources": set(), "mentions": set(),
                    "live_at": set(), "chapter_only": e.chapter_only, "book": e.book,
                    "chapter": e.chapter}
            r["elapsed"] = min(r["elapsed"], e.elapsed)
            r["confidence"] = max(r["confidence"], e.confidence)
            r["sources"] |= set(e.sources)
            r["mentions"] |= set(e.mentions) | {e.elapsed}
            r["live_at"] |= set(e.live_at)
        rows = sorted(merged.values(), key=lambda r: r["elapsed"])
        for r in rows:
            r["sources"] = sorted(r["sources"])
            r["mentions"] = sorted(r["mentions"])
            r["live_at"] = sorted(r["live_at"])
            r["confident"] = bool(r["live_at"]) or bool(CONFIDENT_SOURCES & set(r["sources"]))
            r["how_found"] = how_found(r["sources"], r["live_at"])
            r["group"] = GROUP_CONFIDENT if r["confident"] else GROUP_PARAPHRASE
        specific = {(r["book"], r["chapter"]) for r in rows if r["confident"] and not r["chapter_only"]}
        return [r for r in rows
                if not (r["chapter_only"] and r["confident"] and (r["book"], r["chapter"]) in specific)]

    def to_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["time", "elapsed_seconds", "wall_clock", "reference", "confidence",
                    "sources", "mentions", "sent_live_at", "text", "how_found", "group"])
        for r in self.scripture_rows():
            w.writerow([fmt_elapsed(r["elapsed"]), r["elapsed"], r["at"], r["reference"],
                        r["confidence"], " ".join(r["sources"]),
                        " ".join(fmt_elapsed(t) for t in r["mentions"]),
                        " ".join(fmt_elapsed(t) for t in r["live_at"]), r["text"],
                        r["how_found"], r["group"]])
        return buf.getvalue()

    def to_scriptures_txt(self) -> str:
        """The tidy scripture list: 'Read or quoted', then 'Possible paraphrases'. Each entry
        is time, reference, how it was found and confidence, with the verse under it."""
        rows = self.scripture_rows()
        out: list[str] = []
        for group in (GROUP_CONFIDENT, GROUP_PARAPHRASE):
            mine = [r for r in rows if r["group"] == group]
            if not mine:
                continue
            out += [group, "=" * len(group), ""]
            for r in mine:
                line = (f"{fmt_elapsed(r['elapsed'])} {r['reference']} · {r['how_found']}"
                        f" · {round(r['confidence'] * 100)}%")
                later = [t for t in r["mentions"] if t != r["elapsed"]]
                if later:
                    line += " · also at " + ", ".join(fmt_elapsed(t) for t in later)
                out.append(line)
                if r["text"] and not r["chapter_only"]:
                    out.append("    " + r["text"])
                out.append("")
        return "\n".join(out).rstrip() + "\n" if out else ""

    def to_chapters(self, live_only: bool = False) -> str:
        """'MM:SS Reference' lines, ready to paste as YouTube chapters / sermon notes."""
        lines = []
        for e in self.entries:
            if e.chapter_only or (live_only and not e.live_at):
                continue
            t = e.live_at[0] if live_only else e.elapsed
            lines.append(f"{fmt_elapsed(t)} {e.reference}")
        return "\n".join(lines) + ("\n" if lines else "")

    def path(self, suffix: str) -> Path | None:
        """data/logs/<start time><suffix> for this service (None without a directory)."""
        return self._path(suffix)

    def _path(self, suffix: str) -> Path | None:
        if not self.directory or self.started_at is None:
            return None
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(self.started_at).strftime("%Y-%m-%d_%H%M%S")
        return self.directory / f"{stamp}{suffix}"

    def save(self) -> None:
        path = self._path(".json")
        if not path:
            return
        data = {"started_at": datetime.fromtimestamp(self.started_at).isoformat(timespec="seconds"),
                "test": self.test, "entries": self.to_list(), "sections": self.sections.to_list()}
        path.write_text(json.dumps(data, indent=1))
