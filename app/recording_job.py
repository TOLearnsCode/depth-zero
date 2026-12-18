"""'Transcribe a recording': helpers for turning an uploaded file (copied from another Mac)
into the same dated folder a normal service produces. The worker itself is on the Hub
(app/server.py), next to the after-service pass it reuses."""
from __future__ import annotations

from datetime import date, timedelta

from .sections import Section, Sections
from .transcript import Segment

FIRST_YEAR = 2000
# a spoken cue this early is the start of the recording: no Word section before it
EARLY_SECONDS = 10.0


def parse_day(value: str | None, today: date | None = None) -> date:
    """The service date the volunteer chose ('2026-12-13'); today when none was sent.
    ValueError carries a plain-English reason."""
    today = today or date.today()
    value = (value or "").strip()
    if not value:
        return today
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ValueError("That isn't a date Scripture understands. Pick the day from the calendar.") from None
    if day.year < FIRST_YEAR:
        raise ValueError("That date looks wrong. Pick the day the service was on.")
    if day > today + timedelta(days=1):
        raise ValueError("That date is in the future. Pick the day the service was on.")
    return day


def day_label(day: date) -> str:
    """'Sunday 13 December 2026': the same words package.py names the folder and files with."""
    return f"{day:%A} {day.day} {day:%B %Y}"


def too_big_message(cap: int) -> str:
    gb, mb = cap / 1024 ** 3, cap / 1024 ** 2
    size = f"{gb:g} GB" if gb >= 1 else f"{mb:g} MB" if mb >= 1 else f"{cap} bytes"
    return f"That file is too big (the limit is {size})."


def guess_sections(segments: list[Segment]) -> list[Section]:
    """Nobody marked the parts of an uploaded recording, so: everything is the Word, unless
    the speaker announced a testimony or announcements out loud ("it's testimony time"),
    which is how the live app switches section too (app/sections.py). The Word is never
    announced out loud, so it is only guessed: everything before the first cue."""
    found = Sections()
    previous = ""
    for seg in segments:
        found.cue(f"{previous} {seg.text}".strip(), seg.start, seg.end)
        previous = seg.text
    sections = list(found.items)
    if not sections:
        return [Section(1, "word", 0.0)]
    if sections[0].start >= EARLY_SECONDS:
        sections.insert(0, Section(0, "word", 0.0))
    return sections
