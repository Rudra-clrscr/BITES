"""Counting, cutting and timing Bite text.

This module is where "at most 750 characters" gets its meaning, so read it before changing a
limit.

WHAT A CHARACTER IS (decided by product, 2026-11-21: "characters in words")
    Every character a reader sees inside the words counts as 1. Spaces and line breaks count
    0. Letters, digits, punctuation and emoji count 1 each.

        Hello world      -> 10          नमस्ते दुनिया    -> 6   (न म स्ते · दु नि या)
        क्ष              -> 1           👨‍👩‍👧            -> 1
        ₹5,00,000        -> 9           e + U+0301 (é)   -> 1

    In Unicode terms, the text is split into extended grapheme clusters (UAX #29), so a vowel
    sign stays with its letter and an emoji sequence stays whole. Then an Indic conjunct is
    joined into one character: a cluster that ends in a virama joins the cluster after it,
    when that one starts with a letter. Clusters made only of whitespace are not counted.

    The conjunct step exists because Unicode 15.1 started gluing conjuncts itself (rule GB9c).
    Python's `regex` follows 15.1, but .NET 8's `StringInfo` predates it, so on its own क्ष
    would be 1 here and 2 there. Joining after a virama on both sides gives the same answer
    whichever Unicode version a library implements. The C# that reproduces this exactly is in
    contracts/bite_summary_api.md, and contracts/bite_length_vectors.json holds the shared test
    vectors. Both suites must pass them.
"""
from __future__ import annotations

import bisect
import math
import unicodedata
from dataclasses import dataclass

import regex

# The name of the rule above, returned with every Bite so stored counts can be traced.
COUNT_RULE = "word_chars"

_CLUSTER = regex.compile(r"\X")
_ALL_SPACE = regex.compile(r"\p{White_Space}+")
# Viramas that join conjuncts: exactly the Unicode 15.1 InCB=Linker set (Devanagari, Bengali,
# Gujarati, Oriya, Telugu, Malayalam). Tamil, Kannada and Gurmukhi viramas do not join, in
# Unicode or here.
LINKERS = frozenset("्্્୍్്")
_ZWJ = "‍"

# Anything shown as a picture: default-emoji-presentation characters, a text character forced
# to emoji with VS16 (❤️), keycaps (1️⃣), flags, and ZWJ sequences. ™ and © on their own are
# NOT counted. They are Extended_Pictographic but render as text, and B2B copy uses them.
_EMOJI = regex.compile(r"\p{Emoji_Presentation}|️|⃣|\p{Regional_Indicator}")

# Characters that end a sentence: Latin, the danda and double danda (Hindi, Bengali, Odia,
# Punjabi...), the Urdu/Arabic full stop and question mark, CJK/full-width, and the ellipsis.
# A full stop ends a sentence only when whitespace or the end follows it, so "3.5" and
# "bonc.in" are never cut.
SENTENCE_END = frozenset(".!?।॥۔؟…。！？")
# Closing quotes and brackets that may sit between the full stop and the space.
_CLOSERS = frozenset("\"'”’)]}»")
# Trimmed off the end of a word-boundary cut before the ellipsis goes on.
_DANGLING = " \t\r\n,;:-–—/(\"'“‘•"

ELLIPSIS = "…"


def _ends_with_linker(cluster: str) -> bool:
    for ch in reversed(cluster):
        if ch in LINKERS:
            return True
        if ch == _ZWJ or unicodedata.category(ch) in ("Mn", "Me"):
            continue
        return False
    return False


def chars(text: str) -> list[str]:
    """`text` split into characters as defined above. Concatenating them gives `text` back.

    Cutting only ever happens between two of these, so a cut can never split an emoji,
    separate a vowel sign from its consonant, or break a conjunct.
    """
    return join_conjuncts(_CLUSTER.findall(text))


def join_conjuncts(clusters: list[str]) -> list[str]:
    """Join a cluster ending in a linking virama with the next one when that one starts with a
    letter. Whether the library already did that (Unicode 15.1+) or not, the output is the same."""
    out: list[str] = []
    for cluster in clusters:
        if out and _ends_with_linker(out[-1]) and unicodedata.category(cluster[0]).startswith("L"):
            out[-1] += cluster
        else:
            out.append(cluster)
    return out


def is_space(piece: str) -> bool:
    return bool(_ALL_SPACE.fullmatch(piece))


def _weight(piece: str) -> int:
    return 0 if is_space(piece) else 1


def length(text: str) -> int:
    """How many characters `text` is: visible characters, spaces not counted."""
    return sum(_weight(p) for p in chars(text))


def _prefix_lengths(pieces: list[str]) -> list[int]:
    """lengths[i] = length of "".join(pieces[:i])."""
    out = [0]
    for p in pieces:
        out.append(out[-1] + _weight(p))
    return out


def is_emoji(piece: str) -> bool:
    return bool(_EMOJI.search(piece))


def emoji_count(text: str) -> int:
    return sum(1 for c in _CLUSTER.findall(text) if is_emoji(c))


def keep_first_emoji(text: str, max_emoji: int) -> str:
    """`text` with every emoji after the first `max_emoji` removed, spacing tidied."""
    seen = 0
    kept: list[str] = []
    for c in _CLUSTER.findall(text):
        if is_emoji(c):
            seen += 1
            if seen > max_emoji:
                continue
        kept.append(c)
    return regex.sub(r"[ \t]{2,}", " ", "".join(kept)).strip()


@dataclass(frozen=True)
class Cut:
    text: str
    how: str  # "none" | "sentence" | "word" | "hard"


def truncate(text: str, max_len: int, *, min_sentence_ratio: float = 0.5,
             ellipsis: str = ELLIPSIS) -> Cut:
    """`text` cut down to at most `max_len` characters, at the best boundary available.

    1. Already short enough: returned unchanged (`how="none"`).
    2. The last sentence end that fits, if keeping it keeps at least `min_sentence_ratio` of
       the limit (`how="sentence"`). Without that floor, a 40-character first sentence
       followed by one long one would throw away almost everything.
    3. Otherwise the last word boundary that leaves room for an ellipsis (`how="word"`).
    4. Only when the text is one unbroken run longer than the limit (no space at all): a cut
       between two characters, never inside one (`how="hard"`). Real summaries never get
       here. This case exists so the function can promise its result fits.

    The result is ALWAYS at most `max_len` long. The rest of the service relies on that
    guarantee, and the tests check it on every path.
    """
    if max_len < 1:
        raise ValueError("max_len must be at least 1")
    text = text.strip()
    if length(text) <= max_len:
        return Cut(text, "none")

    pieces = chars(text)
    lengths = _prefix_lengths(pieces)

    best_sentence = 0
    for i, piece in enumerate(pieces):
        if lengths[i] >= max_len:
            break
        if piece[0] not in SENTENCE_END:
            continue
        j = i + 1
        while j < len(pieces) and pieces[j][0] in _CLOSERS:
            j += 1
        if lengths[j] <= max_len and (j == len(pieces) or is_space(pieces[j])):
            best_sentence = j
    if best_sentence and lengths[best_sentence] >= min_sentence_ratio * max_len:
        return Cut("".join(pieces[:best_sentence]).rstrip(), "sentence")

    room = max_len - length(ellipsis)
    if room < 1:
        # A limit too small to hold even the ellipsis: cut without one.
        room, ellipsis = max_len, ""
    space_at = 0
    for i, piece in enumerate(pieces):
        if lengths[i] > room:
            break
        if is_space(piece):
            space_at = i
    if space_at:
        head = "".join(pieces[:space_at]).rstrip(_DANGLING)
        if head and length(head) <= room:
            return Cut(head + ellipsis, "word")

    keep = 0
    while keep < len(pieces) and lengths[keep + 1] <= room:
        keep += 1
    return Cut("".join(pieces[:keep]).rstrip() + ellipsis, "hard")


def word_count(text: str) -> int:
    return len(text.split())


def read_time_sec(text: str, *, words_per_minute: int = 200, step_sec: int = 5,
                  minimum_sec: int = 5) -> int:
    """The "20 sec read" label: whitespace-separated words at a reading speed, rounded UP to
    the next `step_sec`. With the defaults, the 410-character sample in the design (about 65
    words) comes out at 20 seconds."""
    seconds = word_count(text) * 60 / words_per_minute
    return max(minimum_sec, math.ceil(seconds / step_sec) * step_sec)


# Unicode blocks of the scripts the service tells apart: (first, last, script id), sorted.
_SCRIPT_RANGES = sorted([
    (0x0041, 0x024F, "latin"), (0x1E00, 0x1EFF, "latin"),
    (0x0370, 0x03FF, "greek"), (0x0400, 0x052F, "cyrillic"), (0x0590, 0x05FF, "hebrew"),
    (0x0600, 0x06FF, "arabic"), (0x0750, 0x077F, "arabic"), (0x08A0, 0x08FF, "arabic"),
    (0xFB50, 0xFDFF, "arabic"), (0xFE70, 0xFEFF, "arabic"),
    (0x0900, 0x097F, "devanagari"), (0xA8E0, 0xA8FF, "devanagari"),
    (0x0980, 0x09FF, "bengali"), (0x0A00, 0x0A7F, "gurmukhi"), (0x0A80, 0x0AFF, "gujarati"),
    (0x0B00, 0x0B7F, "oriya"), (0x0B80, 0x0BFF, "tamil"), (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"), (0x0D00, 0x0D7F, "malayalam"), (0x0D80, 0x0DFF, "sinhala"),
    (0x0E00, 0x0E7F, "thai"),
    (0x1100, 0x11FF, "hangul"), (0xAC00, 0xD7AF, "hangul"),
    (0x3040, 0x30FF, "cjk"), (0x3400, 0x4DBF, "cjk"), (0x4E00, 0x9FFF, "cjk"),
])
_SCRIPT_STARTS = [r[0] for r in _SCRIPT_RANGES]
# Every value script_of can return other than "mixed" and "unknown".
SCRIPTS = frozenset(r[2] for r in _SCRIPT_RANGES) | {"other"}
# How a prompt names each script: "written in Tamil script".
SCRIPT_NAMES = {
    "latin": "Latin", "greek": "Greek", "cyrillic": "Cyrillic", "hebrew": "Hebrew",
    "arabic": "Arabic", "devanagari": "Devanagari", "bengali": "Bengali", "gurmukhi": "Gurmukhi",
    "gujarati": "Gujarati", "oriya": "Odia", "tamil": "Tamil", "telugu": "Telugu",
    "kannada": "Kannada", "malayalam": "Malayalam", "sinhala": "Sinhala", "thai": "Thai",
    "hangul": "Hangul", "cjk": "Chinese/Japanese",
}


def _script_of_char(cp: int) -> str:
    i = bisect.bisect_right(_SCRIPT_STARTS, cp) - 1
    if i >= 0 and cp <= _SCRIPT_RANGES[i][1]:
        return _SCRIPT_RANGES[i][2]
    return "other"


def script_of(text: str) -> str:
    """The script of the letters in `text`: a script id ("latin", "devanagari", "tamil",
    "bengali", "arabic", ... - see SCRIPTS) when at least 80% of the letters are in it,
    "mixed" when no script has that share, "unknown" when there are no letters.

    This is a script, not a language: Hinglish written in Latin letters reads as "latin", and
    Hindi and Marathi both read as "devanagari" (app/language.py tells those apart). It's
    reported so a Bite that came back in a different script from the one asked for is caught,
    and so the bake-off can score language match.
    """
    counts = script_counts(text)
    total = sum(counts.values())
    if total == 0:
        return "unknown"
    script, n = max(counts.items(), key=lambda kv: kv[1])
    return script if n / total >= 0.8 else "mixed"


def script_counts(text: str) -> dict[str, int]:
    """How many letters (and marks) of `text` are in each script."""
    counts: dict[str, int] = {}
    for ch in text:
        # Letters AND marks: an Indic vowel sign (ा, ி) is a mark, and without them a Hindi
        # Bite that keeps a brand name in English letters ("GreenPack ने...") reads as mixed.
        if unicodedata.category(ch)[0] in "LM":
            s = _script_of_char(ord(ch))
            counts[s] = counts.get(s, 0) + 1
    return counts


# A text "mixed" by script_of whose non-Latin script has at least this share of the letters is
# in that script, for its LANGUAGE: a Hindi article about "Agentic AI" and "Sovereign Compute"
# keeps those terms in English letters, and can be a third or more Latin.
WRITTEN_IN_SHARE = 0.3


def written_in(text: str) -> str:
    """The script a text's LANGUAGE is written in: script_of, except that a text in one
    non-Latin script with English words in Latin letters among it is that script, not
    "mixed". What the language checks use (app/language.py); script_of is what is reported."""
    script = script_of(text)
    if script != "mixed":
        return script
    counts = script_counts(text)
    others = {s: n for s, n in counts.items() if s not in ("latin", "other") and s in SCRIPTS}
    if not others:
        return script
    main, n = max(others.items(), key=lambda kv: kv[1])
    # One non-Latin script (not two mixed together), with a real share of the text.
    if n >= WRITTEN_IN_SHARE * sum(counts.values()) and n >= 0.8 * sum(others.values()):
        return main
    return script
