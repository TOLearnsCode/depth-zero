"""Parts of the service: the Word, testimonies, announcements, everything else.

The operator marks the parts with buttons. Some parts are announced out loud ("it's
testimony time", "a few announcements"), so those spoken cues switch section on
their own; the Word never is, so it is always a button press, and spoken cues never
end the Word (the pastor may well say "testimony" in the sermon).

During testimonies the testifier's name is picked up from what is said ("my name is
Grace Okafor", "let's welcome Sister Grace"). A new name heard a while into a
testimony starts the next testimony. Anything the operator types wins over a guess.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .transcript import fmt_elapsed

KINDS = {"word": "The Word", "testimony": "Testimony",
         "announcements": "Announcements", "other": "Other"}
DOCUMENTED = ("word", "testimony")  # what goes in the service document

NEXT_TESTIFIER_AFTER = 60.0  # a different name this far into a testimony = next testifier
MANUAL_QUIET = 20.0  # ignore spoken cues this long after the operator changes section

_TESTIMONY_CUE = re.compile(
    r"\b(testimony time|time for (?:our |the |some )?testimon(?:y|ies)|time to testify"
    r"|(?:come|step) (?:up |forward )?(?:and|to) (?:testify|share (?:a|your|her|his) testimony)"
    r"|(?:who|anyone) (?:has|have|got) a testimony)\b", re.I)
_ANNOUNCE_CUE = re.compile(
    r"\b(announcements? time|time for (?:the |our |some )?announcements"
    r"|(?:a few|some|our|the) (?:quick |church )?announcements)\b", re.I)

_TITLE = (r"(?i:Brother|Sister|Bro|Sis|Pastor|Deacon|Deaconess|Elder|Minister|Evangelist"
          r"|Mr|Mrs|Miss|Ms|Dr|Mummy|Daddy|Mama|Papa|Auntie|Aunty|Uncle)\.?")
_NAME = r"[A-Z][a-zA-Z'\-]+(?: [A-Z][a-zA-Z'\-]+){0,2}"
_NOT_NAMES = {"I", "And", "The", "So", "But", "Jesus", "God", "Lord", "Christ", "Amen",
              "Today", "This", "Here", "Very", "Really", "Just", "Not", "Going", "From"}
_NAME_CUES = [
    re.compile(rf"\b(?i:my name(?: is|'s)|they call me) (?P<title>{_TITLE} )?(?P<name>{_NAME})"),
    re.compile(rf"\b(?i:I am|I'm) (?P<title>{_TITLE}) (?P<name>{_NAME})"),
    re.compile(rf"\b(?i:welcome|give it up for|put your hands together for|come (?:up|forward),?"
               rf"|call(?:ing)? (?:up|on)|next (?:we have|is)) (?i:our )?"
               rf"(?P<title>{_TITLE}) (?P<name>{_NAME})"),
]


def guess_name(text: str) -> str:
    """'... my name is Sister Grace Okafor and ...' -> 'Sister Grace Okafor' ('' if none)."""
    for rx in _NAME_CUES:
        for m in rx.finditer(text):
            words = m.group("name").split()
            while words and words[-1] in _NOT_NAMES:
                words.pop()
            if not words or words[0] in _NOT_NAMES:
                continue
            title = (m.group("title") or "").strip().rstrip(".")
            return " ".join(([title.capitalize()] if title else []) + words)
    return ""


@dataclass
class Section:
    id: int
    kind: str
    start: float  # seconds since the service started
    name: str = ""  # testifier
    named_by: str = ""  # "", "auto" (heard) or "operator" (typed)
    auto: bool = False  # started by a spoken cue rather than a button

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time"] = fmt_elapsed(self.start)
        d["label"] = KINDS.get(self.kind, self.kind)
        return d


class Sections:
    def __init__(self) -> None:
        self.items: list[Section] = []
        self._next = 1
        self._manual_at = -1e9

    def clear(self) -> None:
        self.items.clear()
        self._next = 1
        self._manual_at = -1e9

    @property
    def current(self) -> Section | None:
        return self.items[-1] if self.items else None

    def begin(self, kind: str, t: float, name: str = "", auto: bool = False) -> Section:
        if kind not in KINDS:
            raise ValueError(f"unknown section {kind!r}")
        s = Section(self._next, kind, round(max(0.0, t), 1), name.strip(),
                    "operator" if name.strip() and not auto else ("auto" if name else ""), auto)
        self._next += 1
        self.items.append(s)
        if not auto:
            self._manual_at = t
        return s

    def rename(self, sid: int, name: str) -> Section | None:
        s = next((x for x in self.items if x.id == sid), None)
        if s:
            s.name = name.strip()
            s.named_by = "operator" if s.name else ""
        return s

    def cue(self, text: str, start: float, end: float | None = None) -> bool:
        """Look at newly transcribed text (spoken between `start` and `end`) for section
        cues and testifier names. Returns True if the sections changed."""
        end = start if end is None else end
        cur = self.current
        if end - self._manual_at < MANUAL_QUIET or (cur and cur.kind == "word"):
            return False
        if _TESTIMONY_CUE.search(text) and (not cur or cur.kind != "testimony"):
            self.begin("testimony", start, auto=True)
            self._name(guess_name(text), start)
            return True
        if _ANNOUNCE_CUE.search(text) and (not cur or cur.kind != "announcements"):
            self.begin("announcements", start, auto=True)
            return True
        return self._name(guess_name(text), start)

    def _name(self, name: str, t: float) -> bool:
        cur = self.current
        if not name or not cur or cur.kind != "testimony":
            return False
        if not cur.name:
            cur.name, cur.named_by = name, "auto"
            return True
        if name.lower() not in cur.name.lower() and cur.name.lower() not in name.lower() \
                and t - cur.start >= NEXT_TESTIFIER_AFTER:
            self.begin("testimony", t, name=name, auto=True)
            return True
        return False

    def to_list(self) -> list[dict]:
        return [s.to_dict() for s in self.items]

    @classmethod
    def from_list(cls, data: list[dict]) -> "Sections":
        out = cls()
        for d in data:
            out.items.append(Section(d["id"], d["kind"], d["start"], d.get("name", ""),
                                     d.get("named_by", ""), d.get("auto", False)))
        out._next = max((s.id for s in out.items), default=0) + 1
        return out
