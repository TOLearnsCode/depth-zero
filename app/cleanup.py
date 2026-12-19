"""One cleanup for every Whisper text (live window, background chunk, whole-file pass).

During worship Whisper writes "Music Music Music ..." (or "[Music]", "(upbeat music)", "♪"), and
it can loop on a word or phrase. None of that belongs in the transcript, the document or the
detector. `clean_text` removes the non-speech tags and caps runaway repetition; "" means the
segment is empty and must be dropped."""
from __future__ import annotations

import re

# A bracketed/parenthesised description counts as a sound tag when it has one of these words.
_SOUND_WORDS = {
    "music", "musical", "applause", "laughter", "laughing", "laughs", "clapping", "cheering",
    "singing", "sings", "silence", "blank", "audio", "inaudible", "noise", "instrumental",
    "playing", "upbeat", "crowd", "cheers", "sound", "sounds", "static", "background",
}
_BRACKETS = re.compile(r"\[([^\]]*)\]|\(([^)]*)\)")
_SYMBOLS = re.compile(r"[♪♫♬♩]+")
MAX_REPEATS = 3
MAX_PHRASE = 6


def _norm(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def _strip_tags(text: str) -> str:
    def tag(m: re.Match) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        words = re.findall(r"[a-z]+", inner.lower())
        return " " if 0 < len(words) <= 5 and _SOUND_WORDS & set(words) else m.group(0)
    return _SYMBOLS.sub(" ", _BRACKETS.sub(tag, text))


def _collapse(words: list[str]) -> list[str]:
    keys = [_norm(w) for w in words]
    out: list[str] = []
    i = 0
    while i < len(words):
        for n in range(1, MAX_PHRASE + 1):
            phrase = keys[i:i + n]
            if len(phrase) < n or not any(phrase):
                continue
            count = 1
            while keys[i + count * n:i + (count + 1) * n] == phrase:
                count += 1
            if count > MAX_REPEATS:
                out.extend(words[i:i + n * MAX_REPEATS])
                i += n * count
                break
        else:
            out.append(words[i])
            i += 1
    return out


def clean_text(text: str) -> str:
    """The text without non-speech tags and runaway repetition; "" if nothing real is left."""
    words = _strip_tags(text).split()
    if all(_norm(w) in ("", "music") for w in words):  # only music (or nothing)
        return ""
    return " ".join(_collapse(words))
