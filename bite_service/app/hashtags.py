"""Hashtags: a Bite's topic tags, a field of their own next to the headline and summary.

The model suggests 3 to 5 with every Bite. The summary and headline themselves still never
carry a hashtag (output.clean strips them); tags live only here, so the 750 limit is about the
text a reader reads, and the app can render tags as chips and make them tappable.

WHAT A VALID HASHTAG IS (the .NET server checks the author's edits with the same rule):
    - "#" then one or more letters, marks, digits or underscores, no spaces: #CompostablePackaging,
      #पैकेजिंग, #FY26_Results. At least one letter: #2026 is not a tag.
    - at most HASHTAG_MAX_CHARS characters after the "#", counted with app/textlen.length.
    - at most MAX_HASHTAGS per Bite, no duplicates (case-insensitive).
Regex: ^#(?=[\\p{L}\\p{M}\\p{N}_]*\\p{L})[\\p{L}\\p{M}\\p{N}_]+$
"""
from __future__ import annotations

import regex

from app.textlen import length

MAX_HASHTAGS = 5
# When none of the model's hashtags is about the article, this many are made from its key
# terms instead (app/summarizer.py).
KEY_TERM_HASHTAGS = 4
HASHTAG_MAX_CHARS = 30

_WORD = regex.compile(r"[\p{L}\p{M}\p{N}_]+")
_VALID = regex.compile(r"^#(?=[\p{L}\p{M}\p{N}_]*\p{L})[\p{L}\p{M}\p{N}_]+$")
# A hashtag written in the article itself: "#" not glued to a word, entity or another "#".
_IN_TEXT = regex.compile(r"(?<![\p{L}\p{M}\p{N}_&#/])#([\p{L}\p{M}\p{N}_]+)")


def is_valid(tag: str) -> bool:
    return bool(_VALID.match(tag)) and length(tag[1:]) <= HASHTAG_MAX_CHARS


def _camel(word: str) -> str:
    return word[:1].upper() + word[1:]


def normalize(raw: list, *, limit: int = MAX_HASHTAGS) -> list[str]:
    """Clean what the model (or anyone) offered as hashtags into valid, distinct tags.

    "#compostable packaging" -> "#CompostablePackaging" (several words are joined in CamelCase;
    a single word keeps its own casing), "Pune" -> "#Pune", "#2026" and "" are dropped, and so
    is anything still over HASHTAG_MAX_CHARS. Never more than `limit`.
    """
    out: list[str] = []
    seen: set[str] = set()
    for item in raw or []:
        if not isinstance(item, str):
            continue
        words = _WORD.findall(item)
        if not words:
            continue
        tag = "#" + (words[0] if len(words) == 1 else "".join(_camel(w) for w in words))
        key = tag.casefold()
        if key in seen or not is_valid(tag):
            continue
        seen.add(key)
        out.append(tag)
        if len(out) >= limit:
            break
    return out


# Where a tag splits into words: "SupplyChain2026" -> Supply, Chain, 2026.
_PARTS = regex.compile(r"\p{Lu}?\p{Ll}+|\p{Lu}+(?!\p{Ll})|\p{N}+|[\p{L}\p{M}]+")


def relevant(tag: str, source: str) -> bool:
    """Whether a suggested tag is about THIS article: at least one of its words (3+ letters)
    appears in the article, compared on its first 5 letters so "#IndustrialPumps" matches
    "industrial pump". Catches the model copying a tag from elsewhere (an example, a habit)."""
    text = (source or "").casefold()
    for part in _PARTS.findall(tag.lstrip("#")):
        if len(part) < 3 or part.isdigit():
            continue
        if part.casefold()[:5] in text:
            return True
    return False


def from_text(text: str, *, limit: int = MAX_HASHTAGS) -> list[str]:
    """The hashtags an author already wrote in their article, in order, valid ones only.
    Used when the Bite is the author's own short text and no model runs."""
    return normalize(["#" + m.group(1) for m in _IN_TEXT.finditer(text or "")], limit=limit)


def check(tags) -> dict:
    """The rule above applied to an author's list, for /v1/bite/measure."""
    if not isinstance(tags, list):
        return {"Count": 0, "Max": MAX_HASHTAGS, "Ok": False, "Invalid": [], "Duplicates": [],
                "Error": "Hashtags must be a list of strings"}
    invalid = [t for t in tags if not isinstance(t, str) or not is_valid(t.strip())]
    seen: set[str] = set()
    dupes = []
    for t in tags:
        if isinstance(t, str):
            k = t.strip().casefold()
            if k in seen:
                dupes.append(t)
            seen.add(k)
    ok = len(tags) <= MAX_HASHTAGS and not invalid and not dupes
    return {"Count": len(tags), "Max": MAX_HASHTAGS, "Ok": ok, "Invalid": invalid, "Duplicates": dupes}
