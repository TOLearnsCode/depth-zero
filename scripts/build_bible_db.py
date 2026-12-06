"""Download a public-domain Bible and write data/bible.sqlite.

Default source: scrollmapper/bible_databases CSVs (columns Book,Chapter,Verse,Text),
which include KJV, ASV, YLT, Webster, BSB. For the World English Bible (WEB) or any
other public-domain text, pass --csv with a file in the same 4-column format.

    python scripts/build_bible_db.py --translation KJV
    python scripts/build_bible_db.py --csv path/to/web.csv --translation WEB
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.bible import create_db  # noqa: E402
from app.books import BOOKS  # noqa: E402
from app.config import settings  # noqa: E402

SOURCE = "https://raw.githubusercontent.com/scrollmapper/bible_databases/master/formats/csv/{}.csv"


def clean(text: str) -> str:
    """Drop Psalm 119 acrostic headings ('נ NUN.') and editorial brackets."""
    text = re.sub(r"^[\u0590-\u05FF]+\s+[A-Z]+\.\s*", "", text.strip())
    return text.replace("[", "").replace("]", "")


def read_rows(text: str) -> list[tuple[int, int, int, str]]:
    """Books are identified by order of first appearance (canonical order), so the
    source's naming ('I Samuel', 'Revelation of John', ...) doesn't matter."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader)
    if [h.strip().lower() for h in header[:4]] != ["book", "chapter", "verse", "text"]:
        raise SystemExit(f"Unexpected CSV header: {header}")
    order: dict[str, int] = {}
    rows = []
    for rec in reader:
        if len(rec) < 4:
            continue
        name = rec[0].strip()
        if name not in order:
            order[name] = len(order) + 1
        book_id = order[name]
        if book_id > 66:
            continue  # skip apocrypha if present
        rows.append((book_id, int(rec[1]), int(rec[2]), clean(rec[3])))
    if len(order) < 66:
        raise SystemExit(f"Expected 66 books, found {len(order)}")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--translation", default="KJV")
    ap.add_argument("--csv", type=Path, help="local CSV instead of downloading")
    ap.add_argument("--out", type=Path, default=settings.db_path)
    args = ap.parse_args()

    if args.csv:
        text = args.csv.read_text(encoding="utf-8-sig")
    else:
        url = SOURCE.format(args.translation)
        print(f"Downloading {url}")
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8-sig")

    rows = read_rows(text)
    n = create_db(args.out, rows, args.translation)
    chapters = {(b, c) for b, c, _, _ in rows}
    expected = sum(b.chapters for b in BOOKS)
    print(f"Wrote {n} verses, {len(chapters)} chapters (expected {expected}) to {args.out}")


if __name__ == "__main__":
    main()
