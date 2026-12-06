"""SQLite verse store.

Schema:
    verses(id INTEGER PRIMARY KEY, book INTEGER, chapter INTEGER, verse INTEGER, text TEXT)
    meta(key TEXT PRIMARY KEY, value TEXT)

id = book*1_000_000 + chapter*1_000 + verse.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from .books import BY_ID


def verse_id(book: int, chapter: int, verse: int) -> int:
    return book * 1_000_000 + chapter * 1_000 + verse


@dataclass(frozen=True)
class Verse:
    id: int
    book: int
    chapter: int
    verse: int
    text: str

    @property
    def reference(self) -> str:
        return f"{BY_ID[self.book].name} {self.chapter}:{self.verse}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS verses (
    id INTEGER PRIMARY KEY,
    book INTEGER NOT NULL,
    chapter INTEGER NOT NULL,
    verse INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bcv ON verses(book, chapter, verse);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def create_db(path: Path | str, rows: Iterable[tuple[int, int, int, str]], translation: str) -> int:
    """Write a fresh DB from (book, chapter, verse, text) rows. Returns verse count."""
    path = Path(path)
    if path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    data = [(verse_id(b, c, v), b, c, v, t.strip()) for b, c, v, t in rows]
    con.executemany("INSERT INTO verses VALUES (?,?,?,?,?)", data)
    con.execute("INSERT INTO meta VALUES ('translation', ?)", (translation,))
    con.commit()
    con.close()
    return len(data)


class Bible:
    """Loads every verse into memory (≈31k rows, a few MB) for fast matching."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(
                f"{self.path} not found. Run: python scripts/build_bible_db.py"
            )
        con = sqlite3.connect(self.path)
        rows = con.execute("SELECT id, book, chapter, verse, text FROM verses ORDER BY id").fetchall()
        meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
        con.close()
        self.translation = meta.get("translation", "?")
        self.verses: list[Verse] = [Verse(*r) for r in rows]
        self.by_id: dict[int, Verse] = {v.id: v for v in self.verses}
        self.position: dict[int, int] = {v.id: i for i, v in enumerate(self.verses)}

    def __len__(self) -> int:
        return len(self.verses)

    def __iter__(self) -> Iterator[Verse]:
        return iter(self.verses)

    def get(self, book: int, chapter: int, verse: int) -> Verse | None:
        return self.by_id.get(verse_id(book, chapter, verse))

    def passage(self, book: int, chapter: int, start: int, end: int | None = None) -> list[Verse]:
        end = end or start
        return [v for n in range(start, end + 1) if (v := self.get(book, chapter, n))]

    def chapter(self, book: int, chapter: int) -> list[Verse]:
        out, n = [], 1
        while v := self.get(book, chapter, n):
            out.append(v)
            n += 1
        return out
