"""The shapes a Bite can take: a paragraph, bullet points, or the two together.

    brief                one paragraph                             (the default)
    highlights           bullet points
    brief_highlights     1-2 sentences, then bullet points
    highlights_takeaway  bullet points, then 1-2 sentences to close
    brief_highlights_takeaway  an intro, bullet points, then a takeaway

Comparison and Steps are formats too (app/card_formats.py): a Bite in one of these, then its
block written from it.

How many bullet points is the model's call, from what the article holds: the prompt asks for 5
or 6 when the article has that many, at most 6 (MAX_POINTS, decided 2026-12-24: Bites kept
coming back with 4). The grammar enforces the bounds; the prompt asks it never to pad.

An intro or a takeaway the model left empty is filled with the first (or last) point when the
text is cleaned, so a Brief + Highlights Bite always opens with a sentence, not a bullet.

The model writes each piece as its own JSON field (`summary`, `intro`, `points`, `takeaway`),
so the grammar holds it to the shape: a list of points cannot come back as one run-on
paragraph. The service then joins the pieces into ONE text, the Bite's `Summary`:

    Pune pump maker starts a six-month supplier pilot.
    • Two Maharashtra suppliers, stainless impellers and seals.
    • Goal: median lead time from 9 to 10 days.
    • No cost savings or hiring expected.

Pieces are separated by a line break, and a bullet point is a line starting with BULLET. That
keeps the contract the same for every format: the length rule counts the text as it is (line
breaks are spaces and count 0, each "•" counts 1), the stream still sends `summary` deltas, and
the .NET server stores one string. The app renders any line that starts with "• " as a bullet,
whatever the format, so an author who adds or removes a bullet while editing just works.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import regex

from app.hashtags import MAX_HASHTAGS

BULLET = "•"
# The format a request gets when it names none (user decided 2026-12-15: Brief + Highlights,
# on /v1/bite/summary and /v1/bite/draft alike, short articles included).
DEFAULT_FORMAT = "brief_highlights"
# One paragraph: the only shape an article can be used in as it is, so the short-article path
# (Summarizer.original_if_short) is taken only when a request asks for it by name.
PARAGRAPH_FORMAT = "brief"
MAX_POINTS = 6
# A point sharing this much of its words with an earlier line is a repeat and is dropped. A 2B
# model sometimes loops on a point, more in Indic languages: qwen3.5:2b wrote the same Bengali
# point three times in a row.
DUPLICATE_POINT_OVERLAP = 0.8
_POINT_WORDS = regex.compile(r"[\p{L}\p{M}\p{N}]+")


def _words(text: str) -> frozenset:
    return frozenset(w.casefold() for w in _POINT_WORDS.findall(text))


def _repeats(words: frozenset, earlier: list) -> bool:
    return bool(words) and any(len(words & e) >= DUPLICATE_POINT_OVERLAP * len(words | e) for e in earlier)
MAX_KEY_TERMS = 8
MAX_FACTS = 12

# ADVANCED BITE (any format): the model first copies the article's concrete facts - figures
# with their units, dates, names, places - into `facts`, and only then writes the Bite, which
# must be built on them. Generated FIRST so the facts are on the page before the Bite is.
FACTS_PROPERTY: dict = {
    "facts": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_FACTS},
}

# Hashtags in two steps, in this order: the model first lists the article's important terms
# (key_terms), then picks the hashtags FROM them. Writing the terms down first is what keeps
# the tags about this article instead of generic or copied ones.
TAG_PROPERTIES: dict = {
    "key_terms": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_KEY_TERMS},
    "hashtags": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_HASHTAGS},
}
# Last in every answer: the article's language as the model names it (app/language.resolve).
# NOT first: asked to name the language before writing, qwen3.5:2b answered "Hindi" for an
# English article and then wrote the Bite in Hindi (3 runs in 4). Last, it writes as before.
LANGUAGE_PROPERTY: dict = {"language": {"type": "string", "maxLength": 40}}
# For an article short enough to be its own Bite: no summary, only the terms and tags.
TAGS_ONLY_SCHEMA: dict = {"type": "object", "properties": {**TAG_PROPERTIES, **LANGUAGE_PROPERTY},
                          "required": [*TAG_PROPERTIES, *LANGUAGE_PROPERTY], "additionalProperties": False}


@dataclass(frozen=True)
class Part:
    name: str                       # the JSON field the model writes
    kind: str                       # "text" | "points"
    min_items: int = 0              # points only: what the grammar allows. Within it the model
    max_items: int = 0              # picks the count from the article (prompt: usually 3-5).


@dataclass(frozen=True)
class Format:
    id: str
    label: str                      # what the author sees on the format picker
    parts: tuple[Part, ...]

    @property
    def has_points(self) -> bool:
        return any(p.kind == "points" for p in self.parts)

    def schema(self, advanced: bool = False, headline: bool = True) -> dict:
        """The JSON schema llama-server constrains decoding to. Properties are generated in
        this order, which the streaming composer relies on. Lengths are deliberately not in
        it - see app/output.py. `advanced` puts the `facts` list first; `language` is last.
        `headline=False` when the author wrote the title: the model does not write one."""
        props: dict = dict(FACTS_PROPERTY) if advanced else {}
        if headline:
            props["headline"] = {"type": "string"}
        for p in self.parts:
            if p.kind == "points":
                props[p.name] = {"type": "array", "items": {"type": "string"},
                                 "minItems": p.min_items, "maxItems": p.max_items}
            else:
                props[p.name] = {"type": "string"}
        # Last, so the summary streams first. Not part of the text: see app/hashtags.py.
        props.update(TAG_PROPERTIES)
        props.update(LANGUAGE_PROPERTY)
        return {"type": "object", "properties": props, "required": list(props),
                "additionalProperties": False}

    def _fill_empty_text(self, fields: dict, clean: Callable[[str], str]) -> dict:
        """`fields` with an empty intro or takeaway filled by the nearest point: the first
        point for a text piece before the points, the last for one after them. Only while at
        least one point is left, so the Bite keeps its bullets."""
        points_at = next((i for i, p in enumerate(self.parts) if p.kind == "points"), None)
        if points_at is None:
            return fields
        name = self.parts[points_at].name
        out = dict(fields)
        for i, p in enumerate(self.parts):
            if p.kind != "text" or clean(str(out.get(p.name) or "")):
                continue
            raw = out.get(name)
            points = [x for x in raw if clean(str(x))] if isinstance(raw, list) else []
            if len(points) < 2:
                continue
            moved = points.pop(0 if i < points_at else -1)
            out[p.name], out[name] = moved, points
        return out

    def repeated_points(self, fields: dict, clean: Callable[[str], str]) -> int:
        """How many points `compose` drops as repeats of an earlier line: the model looped."""
        fields = self._fill_empty_text(fields, clean)
        earlier: list[frozenset] = []
        repeated = 0
        for p in self.parts:
            value = fields.get(p.name)
            if value is None:
                continue
            items = value if p.kind == "points" and isinstance(value, list) else [value]
            for item in items:
                text = clean(str(item))
                if not text:
                    continue
                words = _words(text)
                if p.kind == "points" and _repeats(words, earlier):
                    repeated += 1
                    continue
                earlier.append(words)
        return repeated

    def compose(self, fields: dict, clean: Callable[[str], str] | None = None) -> str:
        """The Bite text from the model's fields, in this format's order.

        With `clean`, every piece is cleaned, and empty pieces and repeated points are
        dropped: that is the final text. Without it, this is the raw text for the live preview, and it only ever GROWS
        as `fields` grows: pieces are taken in order and composing stops at the first one
        that has not started, so the stream can send it as appended deltas.
        """
        if clean:
            fields = self._fill_empty_text(fields, clean)
        lines: list[str] = []
        earlier: list[frozenset] = []   # the words of each line so far, to catch a repeated point
        for p in self.parts:
            value = fields.get(p.name)
            if value is None:
                if clean is None:
                    break
                continue
            items = value if p.kind == "points" else [value]
            if not isinstance(items, list):
                items = [str(items)]
            for item in items:
                text = clean(item) if clean else item
                if clean and not text:
                    continue
                if clean:
                    words = _words(text)
                    if p.kind == "points" and _repeats(words, earlier):
                        continue
                    earlier.append(words)
                lines.append(f"{BULLET} {text}" if p.kind == "points" else text)
        return "\n".join(lines)


FORMATS: dict[str, Format] = {f.id: f for f in (
    Format("brief", "Brief", (Part("summary", "text"),)),
    Format("highlights", "Highlights", (Part("points", "points", 3, MAX_POINTS),)),
    # With an intro or a takeaway carrying part of the story, two points can be enough.
    Format("brief_highlights", "Brief + Highlights",
           (Part("intro", "text"), Part("points", "points", 2, MAX_POINTS))),
    Format("highlights_takeaway", "Highlights + Takeaway",
           (Part("points", "points", 2, MAX_POINTS), Part("takeaway", "text"))),
    # Comparison / Steps with both ticks (app/card_formats.py), and usable on its own.
    Format("brief_highlights_takeaway", "Brief + Highlights + Takeaway",
           (Part("intro", "text"), Part("points", "points", 2, MAX_POINTS), Part("takeaway", "text"))),
)}


def get_format(format_id: str | None) -> Format:
    """The format with this id (the default for None). KeyError for an unknown id."""
    return FORMATS[format_id or DEFAULT_FORMAT]
