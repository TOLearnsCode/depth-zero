import pytest

from app.books import ALIAS_TO_BOOK, BOOKS, words_to_int
from app.references import ReferenceSpotter, normalise


def labels(text, spotter=None):
    return [r.label for r in (spotter or ReferenceSpotter()).find(text)]


def test_66_books_and_chapters():
    assert len(BOOKS) == 66
    assert sum(b.chapters for b in BOOKS) == 1189
    assert ALIAS_TO_BOOK["first corinthians"].name == "1 Corinthians"
    assert ALIAS_TO_BOOK["psalm"].name == "Psalms"


@pytest.mark.parametrize("text,expected", [
    ("Turn with me to John 3:16.", ["John 3:16"]),
    ("Romans 8:28-30 tells us", ["Romans 8:28-30"]),
    ("Romans 8:28–30", ["Romans 8:28-30"]),
    ("john three sixteen", ["John 3:16"]),
    ("first Corinthians chapter thirteen verse four through seven", ["1 Corinthians 13:4-7"]),
    ("1st John 1:9", ["1 John 1:9"]),
    ("I John 1:9", ["1 John 1:9"]),
    ("Psalm one hundred and nineteen verse one oh five", ["Psalms 119:105"]),
    ("Psalm 23", ["Psalms 23"]),
    ("Song of Solomon 2:4", ["Song of Solomon 2:4"]),
    ("Philippians chapter 4 verse 13", ["Philippians 4:13"]),
    ("Isaiah forty verse thirty one", ["Isaiah 40:31"]),
    ("Revelation 30", []),  # only 22 chapters
    ("we had a good time in the park", []),
])
def test_explicit(text, expected):
    assert labels(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Read First Samuel chapter 2 verse 9, then First King chapter 8 verse 15",
     ["1 Samuel 2:9", "1 Kings 8:15"]),
    ("second Chronicle chapter 20 verse 21", ["2 Chronicles 20:21"]),
    ("first Corinthian 13 verse 4", ["1 Corinthians 13:4"]),
])
def test_numbered_book_heard_without_its_s(text, expected):
    assert [r.label for r in ReferenceSpotter().find(text)] == expected


def test_verse_follow_up_uses_last_chapter():
    s = ReferenceSpotter()
    assert labels("turn to John 3", s) == ["John 3"]
    assert labels("now look at verse sixteen", s) == ["John 3:16"]
    assert labels("and chapter four verse two", s) == ["John 4:2"]


def test_follow_up_binds_to_preceding_reference():
    s = ReferenceSpotter()
    labels("John 3", s)
    assert labels("verse 16 and now turn to Romans 8 verse 2", s) == [
        "John 3:16", "Romans 8:2"]


def test_numbers():
    assert normalise("twenty three") == "23"
    assert normalise("three sixteen") == "3 16"
    assert normalise("one hundred nineteen") == "119"
    assert words_to_int(["one", "hundred", "and", "five"]) == 105
