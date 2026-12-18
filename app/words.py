"""Menu > Word list: names and church words Whisper should spell right.

One word or name per line, saved in data/words.json and added to Whisper's prompt everywhere
(live, the background worker, the after-service pass, 'Transcribe a recording').

Never a verse reference: Whisper can echo its prompt during silence, and an echoed
"John three sixteen" would be detected as a scripture. So any line with a number (digits or
spelled out), a chapter/verse word, or anything the reference spotter would read as a
reference is left out, and the volunteer is told which lines and why.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings

# Whisper keeps the last ~224 tokens of its prompt, and the live text follows the list, so
# the list stays short: about 40 names.
MAX_CHARS = 320
MAX_LINE_WORDS = 4  # a name, not a sentence (a long line could echo a verse)

DEFAULT_TEXT = """\
# One word or name per line. Lines starting with # are notes.
# Add your pastor's name here (for example: Pastor Adeyemi)

Habakkuk
Zerubbabel
Melchizedek
Nebuchadnezzar
Jehoshaphat
Ecclesiastes
Deuteronomy
Thessalonians
Philippians
Hallelujah
Hosanna
Holy Ghost
anointing
tithe
offering
"""

_NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
    "ninety hundred thousand first second third fourth fifth sixth seventh eighth ninth tenth "
    "eleventh twelfth once twice").split()
_NUMBER = re.compile(r"\d|\b(?:" + "|".join(_NUMBER_WORDS) + r")\b", re.I)
_CHAPTER = re.compile(r"\b(?:chapters?|verses?|vs|colon)\b", re.I)


@dataclass
class Dropped:
    line: str
    reason: str


@dataclass
class Parsed:
    kept: list[str] = field(default_factory=list)
    dropped: list[Dropped] = field(default_factory=list)
    too_many: list[str] = field(default_factory=list)  # fine, but the list was already full


def _problem(item: str) -> str | None:
    if _NUMBER.search(item):
        return "it has a number in it"
    if _CHAPTER.search(item):
        return "it has a chapter or verse word in it"
    if len(item.split()) > MAX_LINE_WORDS:
        return f"it is too long (keep each one to {MAX_LINE_WORDS} words or fewer)"
    from .references import ReferenceSpotter  # belt and braces: the real spotter's opinion
    if ReferenceSpotter().find(item) or ReferenceSpotter().find(f"turn to {item}"):
        return "it looks like a Bible reference"
    return None


def parse(text: str) -> Parsed:
    """Split `text` into the words that go to Whisper and the lines that were left out."""
    out = Parsed()
    seen: set[str] = set()
    full = False
    for raw in re.split(r"[\n,;]+", text or ""):
        item = " ".join(raw.split())
        if not item or item.startswith("#") or item.lower() in seen:
            continue
        seen.add(item.lower())
        why = _problem(item)
        if why:
            out.dropped.append(Dropped(item, why))
        elif full or len(", ".join([*out.kept, item])) > MAX_CHARS:
            full = True  # the top of the list wins; everything after it is told "no room"
            out.too_many.append(item)
        else:
            out.kept.append(item)
    return out


# ------------------------------------------------------------------ saved list

def load_text() -> str:
    """What the dialog shows: the saved text, or the starter list if nothing was saved."""
    try:
        data = json.loads(Path(settings.words_path).read_text())
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            return data["text"]
    except (OSError, ValueError):
        pass
    return DEFAULT_TEXT


def save(text: str) -> Parsed:
    path = Path(settings.words_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps({"text": text}, indent=1))
    tmp.replace(path)
    return parse(text)


def current() -> list[str]:
    return parse(load_text()).kept


def effective_prompt(base: str | None = None) -> str:
    """Whisper's initial prompt: the usual one, then the word list (minus names it already
    has). Same words, same prompt, everywhere."""
    base = settings.whisper_prompt if base is None else base
    extra = [w for w in current()
             if not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", base, re.I)]
    return f"{base} {', '.join(extra)}.".strip() if extra else base
