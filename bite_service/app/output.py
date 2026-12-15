"""What the model must return, and turning what it did return into a Bite.

The model is asked for a headline plus the pieces of the chosen format (app/formats.py): for
the default `brief`, `{"headline": "...", "summary": "..."}`; for a bulleted format, a
`points` list as well or instead. llama-server constrains decoding to the format's schema, so
in normal operation the text always parses. `parse` still does
not trust that: a server started without grammar support, a different backend behind the
same client, or a cut-off stream all produce something else, and each becomes an
`OutputError` with a stable code instead of a half-filled Bite.

Lengths are deliberately NOT in the schema. llama.cpp would enforce a `maxLength` by stopping
the string mid-word; the limit is applied afterwards by textlen.truncate, which cuts at a
sentence or a word.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import regex

from app.formats import FORMATS, PARAGRAPH_FORMAT, Format
from app.textlen import keep_first_emoji

# The one-paragraph format's schema, kept under its old name.
SUMMARY_SCHEMA: dict = FORMATS[PARAGRAPH_FORMAT].schema()

FIELDS = ("headline", "summary")


class OutputError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ModelOutput:
    headline: str
    parts: dict          # field name -> str (a text piece) or list[str] (points)
    hashtags: list = None  # raw, as the model wrote them; app/hashtags.normalize cleans them
    key_terms: list = None  # the important terms the model found, that the hashtags come from
    facts: list = None      # Advanced Bite only: the facts the model copied from the article
    language: str = ""      # the article's language as the model named it (app/language.resolve)

    @property
    def summary(self) -> str:
        """The `summary` field of the default format ("" for the others)."""
        value = self.parts.get("summary", "")
        return value if isinstance(value, str) else ""


_FENCE = regex.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", regex.IGNORECASE)


def parse(raw: str, fmt: Format | None = None, headline: bool = True) -> ModelOutput:
    """The model's text as a headline and the pieces of `fmt` (default: brief), or OutputError.
    `headline=False`: none was asked for (the author wrote the title), so none is required.

    Codes: `empty_output`, `invalid_json`, `not_an_object`, `missing_field`, `wrong_type`,
    `empty_field`.
    """
    fmt = fmt or FORMATS[PARAGRAPH_FORMAT]   # the service always names one; this is for direct callers
    if not raw or not raw.strip():
        raise OutputError("empty_output", "the model returned nothing")
    text = _FENCE.sub("", raw.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Tolerate prose around the object (unconstrained backends do this), but only take
        # the outermost braces - never try to repair the JSON itself.
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise OutputError("invalid_json", "the model output is not JSON") from None
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            raise OutputError("invalid_json", "the model output is not JSON") from None
    if not isinstance(data, dict):
        raise OutputError("not_an_object", "the model output is not a JSON object")
    if not headline:
        data = {**data, "headline": data.get("headline") if isinstance(data.get("headline"), str) else ""}
    if "headline" not in data:
        raise OutputError("missing_field", "the model output has no 'headline'")
    if not isinstance(data["headline"], str):
        raise OutputError("wrong_type", "'headline' in the model output is not a string")
    parts = {}
    for part in fmt.parts:
        name = part.name
        if name not in data:
            raise OutputError("missing_field", f"the model output has no {name!r}")
        value = data[name]
        if part.kind == "points":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise OutputError("wrong_type", f"{name!r} in the model output is not a list of strings")
        elif not isinstance(value, str):
            raise OutputError("wrong_type", f"{name!r} in the model output is not a string")
        parts[name] = value
    # Hashtags are a suggestion on the side: missing or malformed ones never fail the Bite.
    tags, terms = string_list(data.get("hashtags")), string_list(data.get("key_terms"))
    language = data.get("language")
    return ModelOutput(headline=data["headline"], parts=parts, hashtags=tags, key_terms=terms,
                       facts=string_list(data.get("facts")),
                       language=language if isinstance(language, str) else "")


def string_list(value) -> list[str]:
    """The strings in a JSON list ([] for anything else)."""
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def parse_json_object(raw: str) -> dict:
    """The JSON object in `raw` (tolerating fences and prose around it), or {} - for the
    tags-only answer, where nothing is required."""
    text = _FENCE.sub("", (raw or "").strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


_HASHTAG = regex.compile(r"(?<![\p{L}\p{N}&])#(?=\p{L})")
_BOLD = regex.compile(r"(\*\*|__)(.+?)\1", regex.DOTALL)
_ITALIC = regex.compile(r"(?<![\p{L}\p{N}*])\*(?!\s)(.+?)(?<!\s)\*(?![\p{L}\p{N}*])", regex.DOTALL)
_CODE = regex.compile(r"`+")
_LINE_MARKUP = regex.compile(r"(?m)^\s*(?:#{1,6}\s+|[-*•]\s+|\d+[.)]\s+|>\s*)")
_LINK = regex.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_SPACE = regex.compile(r"\s+")


def clean(text: str, *, max_emoji: int) -> str:
    """Remove what the prompt forbids but a model sometimes produces anyway.

    Markdown (bold, italics, code ticks, headings, bullets, quote marks, links -> their text)
    and hashtags (`#Sustainability` -> `Sustainability`; `#1` is left alone) are stripped,
    emoji after the first `max_emoji` are dropped, and all whitespace becomes single spaces:
    this cleans ONE piece (a paragraph or one bullet point). Line breaks between pieces are
    added afterwards by Format.compose. Words are never changed.
    """
    text = _LINK.sub(r"\1", text)
    text = _LINE_MARKUP.sub("", text)
    text = _BOLD.sub(r"\2", text)
    text = _ITALIC.sub(r"\1", text)
    text = _CODE.sub("", text)
    text = _HASHTAG.sub("", text)
    text = _SPACE.sub(" ", text).strip()
    text = keep_first_emoji(text, max_emoji)
    return text.strip().strip('"').strip()


# --- streaming --------------------------------------------------------------------------

_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def _read_string(buf: str, i: int) -> tuple[str, int, bool]:
    """Decode the JSON string starting at the quote at buf[i].

    Returns (decoded so far, index after it, complete). Stops cleanly before an escape that
    has not fully arrived, so what it returns only ever grows as the buffer grows.
    """
    assert buf[i] == '"'
    out: list[str] = []
    i += 1
    n = len(buf)
    while i < n:
        ch = buf[i]
        if ch == '"':
            return "".join(out), i + 1, True
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            break
        esc = buf[i + 1]
        if esc in _ESCAPES:
            out.append(_ESCAPES[esc])
            i += 2
            continue
        if esc != "u" or i + 6 > n:
            break
        try:
            code = int(buf[i + 2:i + 6], 16)
        except ValueError:
            break
        if 0xD800 <= code <= 0xDBFF:  # high surrogate: wait for its pair
            if i + 12 > n or buf[i + 6:i + 8] != "\\u":
                break
            try:
                low = int(buf[i + 8:i + 12], 16)
            except ValueError:
                break
            out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
            i += 12
            continue
        out.append(chr(code))
        i += 6
    return "".join(out), i, False


def _skip_ws(buf: str, i: int) -> int:
    while i < len(buf) and buf[i] in " \t\r\n":
        i += 1
    return i


def _read_string_list(buf: str, i: int, out: list[str]) -> tuple[int, bool]:
    """Read the array of strings starting at the bracket at buf[i] into `out` (the last item
    may be partial). Returns (index after it, complete)."""
    i += 1
    while True:
        i = _skip_ws(buf, i)
        if i < len(buf) and buf[i] == ",":
            i = _skip_ws(buf, i + 1)
        if i >= len(buf):
            return i, False
        if buf[i] == "]":
            return i + 1, True
        if buf[i] != '"':
            return i, False      # not a list of strings: not ours
        value, i, done = _read_string(buf, i)
        out.append(value)
        if not done:
            return i, False


def partial_fields(buf: str) -> dict[str, str | list[str]]:
    """The string and string-list values of a JSON object that may still be arriving.

    Walks the object properly rather than searching for `"summary":`, so a summary that
    happens to contain the text `"headline": "` cannot be mistaken for a key. A list holds
    the items so far, the last one possibly partial.
    """
    out: dict[str, str] = {}
    i = _skip_ws(buf, 0)
    if i >= len(buf) or buf[i] != "{":
        return out
    i += 1
    while True:
        i = _skip_ws(buf, i)
        if i < len(buf) and buf[i] == ",":
            i = _skip_ws(buf, i + 1)
        if i >= len(buf) or buf[i] != '"':
            return out
        key, i, done = _read_string(buf, i)
        if not done:
            return out
        i = _skip_ws(buf, i)
        if i >= len(buf) or buf[i] != ":":
            return out
        i = _skip_ws(buf, i + 1)
        if i < len(buf) and buf[i] == "[":
            items: list[str] = []
            out[key] = items
            i, done = _read_string_list(buf, i, items)
            if not done:
                return out
            continue
        if i >= len(buf) or buf[i] != '"':
            return out  # the schemas only have strings and lists of strings; not ours
        value, i, done = _read_string(buf, i)
        out[key] = value
        if not done:
            return out


class StreamReader:
    """Turns raw model tokens into `headline` and `summary` text deltas for the preview.

    For a bulleted format, the `summary` deltas are the pieces composed as they arrive
    (Format.compose without cleaning), bullets and line breaks included, so the stream has
    the same two events whatever the format.

    An Advanced Bite starts with its `facts` list, before any headline: each fact is sent
    as a `fact` event ({"Text": ...}) once it is complete, so the preview shows progress.
    """

    def __init__(self, fmt: Format | None = None):
        self.fmt = fmt or FORMATS[PARAGRAPH_FORMAT]
        self.fields = FIELDS
        self.buffer = ""
        self._sent: dict[str, str] = {f: "" for f in FIELDS}
        self._facts_sent = 0

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        self.buffer += chunk
        deltas = []
        fields = partial_fields(self.buffer)
        facts = fields.get("facts")
        if isinstance(facts, list):
            # The last item may still be arriving, until the next key (the headline, or the
            # first piece of the Bite when the author wrote the title) starts.
            following = "headline" in fields or any(p.name in fields for p in self.fmt.parts)
            done = len(facts) if following else len(facts) - 1
            for fact in facts[self._facts_sent:done]:
                deltas.append(("fact", fact))
            self._facts_sent = max(self._facts_sent, done)
        headline = fields.get("headline")
        current = {"headline": headline if isinstance(headline, str) else None,
                   "summary": self.fmt.compose(fields) or None}
        for name in self.fields:
            value = current.get(name)
            if value is None:
                continue
            sent = self._sent[name]
            if len(value) > len(sent) and value.startswith(sent):
                deltas.append((name, value[len(sent):]))
                self._sent[name] = value
        return deltas
