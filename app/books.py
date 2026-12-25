"""The 66 books of the Protestant canon, their spoken aliases, and spoken-number parsing."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Book:
    id: int  # 1..66
    name: str
    chapters: int
    aliases: tuple[str, ...] = ()


# (name, chapter count, extra aliases). Numbered books get "first/1st/1/i" forms automatically.
_BOOKS: list[tuple[str, int, tuple[str, ...]]] = [
    ("Genesis", 50, ("gen",)),
    ("Exodus", 40, ("exod", "ex")),
    ("Leviticus", 27, ("lev",)),
    ("Numbers", 36, ("num",)),
    ("Deuteronomy", 34, ("deut",)),
    ("Joshua", 24, ("josh",)),
    ("Judges", 21, ("judg",)),
    ("Ruth", 4, ()),
    ("1 Samuel", 31, ()),
    ("2 Samuel", 24, ()),
    ("1 Kings", 22, ()),
    ("2 Kings", 25, ()),
    ("1 Chronicles", 29, ()),
    ("2 Chronicles", 36, ()),
    ("Ezra", 10, ()),
    ("Nehemiah", 13, ("neh",)),
    ("Esther", 10, ("esth",)),
    ("Job", 42, ()),
    ("Psalms", 150, ("psalm", "ps", "psa")),
    ("Proverbs", 31, ("prov", "proverb")),
    ("Ecclesiastes", 12, ("eccl", "eccles")),
    ("Song of Solomon", 8, ("song of songs", "songs of solomon", "song")),
    ("Isaiah", 66, ("isa",)),
    ("Jeremiah", 52, ("jer",)),
    ("Lamentations", 5, ("lam",)),
    ("Ezekiel", 48, ("ezek",)),
    ("Daniel", 12, ("dan",)),
    ("Hosea", 14, ("hos",)),
    ("Joel", 3, ()),
    ("Amos", 9, ()),
    ("Obadiah", 1, ("obad",)),
    ("Jonah", 4, ()),
    ("Micah", 7, ("mic",)),
    ("Nahum", 3, ("nah",)),
    ("Habakkuk", 3, ("hab",)),
    ("Zephaniah", 3, ("zeph",)),
    ("Haggai", 2, ("hag",)),
    ("Zechariah", 14, ("zech",)),
    ("Malachi", 4, ("mal",)),
    ("Matthew", 28, ("matt", "mat")),
    ("Mark", 16, ()),
    ("Luke", 24, ()),
    ("John", 21, ()),
    ("Acts", 28, ("acts of the apostles",)),
    ("Romans", 16, ("rom",)),
    ("1 Corinthians", 16, ()),
    ("2 Corinthians", 13, ()),
    ("Galatians", 6, ("gal",)),
    ("Ephesians", 6, ("eph",)),
    ("Philippians", 4, ("phil",)),
    ("Colossians", 4, ("col",)),
    ("1 Thessalonians", 5, ()),
    ("2 Thessalonians", 3, ()),
    ("1 Timothy", 6, ()),
    ("2 Timothy", 4, ()),
    ("Titus", 3, ()),
    ("Philemon", 1, ("philem",)),
    ("Hebrews", 13, ("heb",)),
    ("James", 5, ("jas",)),
    ("1 Peter", 5, ()),
    ("2 Peter", 3, ()),
    ("1 John", 5, ()),
    ("2 John", 1, ()),
    ("3 John", 1, ()),
    ("Jude", 1, ()),
    ("Revelation", 22, ("revelations", "rev", "revelation of john")),
]

_ORDINALS = {
    "1": ("1", "1st", "first", "i", "one"),
    "2": ("2", "2nd", "second", "ii", "two"),
    "3": ("3", "3rd", "third", "iii", "three"),
}


def _expand(name: str, extra: tuple[str, ...]) -> tuple[str, ...]:
    forms = {name.lower(), *extra}
    m = re.match(r"([123]) (.+)", name)
    if m:
        num, base = m.groups()
        for o in _ORDINALS[num]:
            forms.add(f"{o} {base.lower()}")
            if base.endswith("s"):  # heard as "First King chapter 8"
                forms.add(f"{o} {base.lower()[:-1]}")
    return tuple(sorted(forms))


BOOKS: list[Book] = [
    Book(i + 1, name, ch, _expand(name, extra)) for i, (name, ch, extra) in enumerate(_BOOKS)
]
BY_ID: dict[int, Book] = {b.id: b for b in BOOKS}
ALIAS_TO_BOOK: dict[str, Book] = {a: b for b in BOOKS for a in b.aliases}


def book_pattern() -> str:
    """Regex alternation of every alias, longest first so 'song of solomon' beats 'song'."""
    aliases = sorted(ALIAS_TO_BOOK, key=len, reverse=True)
    return "|".join(re.escape(a).replace(r"\ ", r"\s+") for a in aliases)


# ---------------------------------------------------------------- spoken numbers

_UNITS = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}


def words_to_int(words: list[str]) -> int | None:
    """Parse ['one','hundred','and','nineteen'] -> 119, ['twenty','three'] -> 23."""
    total, current, seen = 0, 0, False
    for w in words:
        w = w.lower().replace("-", "")
        if w.isdigit():
            current += int(w)
            seen = True
        elif w in _UNITS:
            current += _UNITS[w]
            seen = True
        elif w in _TENS:
            current += _TENS[w]
            seen = True
        elif w == "hundred":
            current = (current or 1) * 100
            seen = True
        elif w == "and":
            continue
        else:
            return None
    return total + current if seen else None
