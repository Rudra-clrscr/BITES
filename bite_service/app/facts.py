"""Advanced Bite: the facts the model copied from the article, checked.

An Advanced Bite is for articles where the plain Bite came out "about" the topic and left the
numbers out. The model first lists the article's concrete facts (`facts`, see
app/formats.FACTS_PROPERTY), then writes the Bite from them. Nothing it lists is trusted:

    - a fact with a figure the article does not have is dropped (the model made it up or
      changed it), and so is a fact with no figure that shares no word with the article;
    - each fact left is marked `used` when the Bite carries it: all of its figures for a fact
      with figures, else at least half of its words (compared on their first 5 letters).

The summarizer retries once (retries.facts) when the Bite uses too few of the figure facts or
has a number that is not in the article, and returns the checked list as Result.Facts so the
author sees what is in and what was left out.

The author can then ask for facts the Bite left out (`IncludeFacts`): those are `asked`, come
first, are checked against the article the same way, and must ALL be in the new Bite.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import regex

from app.formats import MAX_FACTS
from app.hashtags import relevant

# Any decimal digits: ASCII, Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu,
# Kannada, Malayalam, Arabic-Indic and Urdu (Extended Arabic-Indic) ones.
_NUMBER = regex.compile(r"\p{Nd}+(?:[.,٫٬]\p{Nd}+)*")
_GROUPING = str.maketrans({",": None, "٬": None, "٫": "."})


def _ascii_digits(figure: str) -> str:
    return "".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in figure)
_WORD = regex.compile(r"[\p{L}\p{M}]{4,}")
MAX_PLAIN_FACT_WORDS = 12


def numbers(text: str) -> set[str]:
    """The figures in `text`, normalised: any script's digits to ASCII and grouping commas
    dropped, so "2,50,000", "250,000", "२५००००" and "২৫০০০০" are the same figure."""
    return {_ascii_digits(m.group(0)).translate(_GROUPING) for m in _NUMBER.finditer(text or "")}


@dataclass(frozen=True)
class Fact:
    text: str
    figures: frozenset
    used: bool
    asked: bool = False     # the author asked for it (IncludeFacts)

    def as_dict(self) -> dict:
        return {"Text": self.text, "Used": self.used, "Asked": self.asked}


def _words_in(text: str, bite: str) -> bool:
    words = [w.casefold()[:5] for w in _WORD.findall(text)]
    return bool(words) and 2 * sum(w in bite for w in words) >= len(words)


def check(raw_facts, source: str, bite: str, asked=()) -> list[Fact]:
    """The model's facts that are really in `source`, deduplicated, each marked with whether
    `bite` (headline + summary) carries it. `asked` facts (the author's) come first."""
    asked_keys = {" ".join(a.split()).strip(" -•.;,").casefold() for a in asked if isinstance(a, str)}
    raw_facts = [*asked, *(raw_facts or [])]
    have, in_bite, bite_cf = numbers(source), numbers(bite), (bite or "").casefold()
    out: list[Fact] = []
    seen: set[str] = set()
    for raw in raw_facts or []:
        if not isinstance(raw, str):
            continue
        text = " ".join(raw.split()).strip(" -•.;,")
        if not text or text.casefold() in seen:
            continue
        figures = frozenset(numbers(text))
        if figures:
            if not figures <= have:
                continue
            used = figures <= in_bite
        else:
            # A fact without a figure must be a name, place or result, not a copied sentence
            # or an opinion ("lead time has been a constant problem").
            if len(text.split()) > MAX_PLAIN_FACT_WORDS or not relevant(text, source):
                continue
            used = _words_in(text, bite_cf)
        seen.add(text.casefold())
        out.append(Fact(text, figures, used, text.casefold() in asked_keys))
        if len(out) >= MAX_FACTS:
            break
    return out


def figure_facts(facts: list[Fact]) -> list[Fact]:
    return [f for f in facts if f.figures]


def left_out(facts: list[Fact]) -> list[Fact]:
    """What the Bite should carry and does not: figure facts, and anything the author asked for."""
    return [f for f in facts if not f.used and (f.figures or f.asked)]
