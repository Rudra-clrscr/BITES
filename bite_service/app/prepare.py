"""Turning an article into the text the model sees.

Prompt processing is the slow part on a CPU (planned ~30 tokens/s, so every 300 tokens is ten
seconds before the first word appears). So the model never sees the whole article: it gets
the title, the section headings, the head of the body up to `input.body_tokens`, and - when
the body was cut - the last paragraph up to `input.tail_tokens`, because that is where a call
to action usually sits.

The article is untrusted text. It goes inside <article> delimiters, and any delimiter-looking
tag already in it is defused first, so an article cannot close the block and start talking to
the model in the system's voice.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from html.parser import HTMLParser

import regex

from app.config import InputBudget

_HTML_HINT = regex.compile(r"<\s*/?\s*(p|div|br|h[1-6]|ul|ol|li|span|strong|em|b|i|a|blockquote|figure|img|table)\b",
                           regex.IGNORECASE)
_BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr",
               "blockquote", "figure", "figcaption", "section", "article", "header", "footer", "hr", "table"}
_HEADING_TAGS = {"h1", "h2", "h3", "h4"}
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
_OUR_TAGS = regex.compile(r"<(\s*/?\s*)(article|title|headings|body)\b", regex.IGNORECASE)
_SENTENCE_SPLIT = regex.compile(r"(?<=[.!?।॥…])\s+")


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.headings: list[str] = []
        self._skip = 0
        self._heading: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag in _HEADING_TAGS:
            self._heading = []

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag in _HEADING_TAGS and self._heading is not None:
            text = " ".join("".join(self._heading).split())
            if text:
                self.headings.append(text)
            self._heading = None

    def handle_data(self, data):
        if self._skip:
            return
        self.parts.append(data)
        if self._heading is not None:
            self._heading.append(data)


def normalize(text: str) -> str:
    """Spaces collapsed inside lines, blank lines collapsed to one paragraph break."""
    lines = [" ".join(line.split()) for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out: list[str] = []
    for line in lines:
        if line:
            out.append(line)
        elif out and out[-1] != "":
            out.append("")
    return "\n".join(out).strip()


def to_plain_text(body: str, body_format: str = "auto") -> tuple[str, list[str]]:
    """(plain text, headings). `body_format` is "html", "text" or "auto" (sniffed)."""
    is_html = body_format == "html" or (body_format == "auto" and _HTML_HINT.search(body))
    if not is_html:
        return normalize(body), []
    parser = _TextExtractor()
    parser.feed(body)
    parser.close()
    return normalize("".join(parser.parts)), parser.headings


def estimate_tokens(text: str, budget: InputBudget) -> int:
    deva = latin = other = 0
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            deva += 1
        elif cp < 0x0250:
            latin += 1
        else:
            other += 1
    return math.ceil(deva / budget.devanagari_chars_per_token
                     + latin / budget.latin_chars_per_token
                     + other / budget.other_chars_per_token)


def _take_head(text: str, max_tokens: int, budget: InputBudget) -> str:
    """Whole sentences from the start, up to `max_tokens`. If even the first sentence is too
    long, its words up to the budget."""
    kept: list[str] = []
    used = 0
    for para in text.split("\n"):
        for sentence in _SENTENCE_SPLIT.split(para) if para else [""]:
            cost = estimate_tokens(sentence, budget) + 1
            if used + cost > max_tokens:
                if not kept:
                    return _take_words(sentence, max_tokens, budget)
                return _join(kept)
            kept.append(sentence)
            used += cost
        kept.append("\n")
    return _join(kept)


def _take_words(text: str, max_tokens: int, budget: InputBudget, from_end: bool = False) -> str:
    words = text.split()
    if from_end:
        words.reverse()
    kept, used = [], 0
    for w in words:
        cost = estimate_tokens(w, budget) + 1
        if used + cost > max_tokens:
            break
        kept.append(w)
        used += cost
    if from_end:
        kept.reverse()
    return " ".join(kept)


def _take_tail(text: str, max_tokens: int, budget: InputBudget) -> str:
    """The last paragraph (or the end of it) up to `max_tokens`."""
    paras = [p for p in text.split("\n") if p.strip()]
    if not paras or max_tokens <= 0:
        return ""
    last = paras[-1]
    if estimate_tokens(last, budget) <= max_tokens:
        return last
    sentences = _SENTENCE_SPLIT.split(last)
    kept: list[str] = []
    used = 0
    for s in reversed(sentences):
        cost = estimate_tokens(s, budget) + 1
        if used + cost > max_tokens:
            break
        kept.insert(0, s)
        used += cost
    return " ".join(kept) if kept else _take_words(last, max_tokens, budget, from_end=True)


def _join(pieces: list[str]) -> str:
    out = ""
    for p in pieces:
        if p == "\n":
            out = out.rstrip(" ") + "\n"
        elif p:
            out += ("" if not out or out.endswith("\n") else " ") + p
    return normalize(out)


def defuse(text: str) -> str:
    """Make any <article>/<title>/<headings>/<body> tag in member text inert by swapping its
    angle bracket for a look-alike, so it reads the same and delimits nothing."""
    return _OUR_TAGS.sub(lambda m: "‹" + m.group(1) + m.group(2), text)


@dataclass(frozen=True)
class PreparedInput:
    prompt_text: str        # what goes in the user message
    plain_body: str         # the whole body as plain text (for checks against the source)
    title: str
    truncated: bool
    estimated_tokens: int


def prepare(title: str, body: str, budget: InputBudget, body_format: str = "auto") -> PreparedInput:
    title = " ".join((title or "").split())
    plain, headings = to_plain_text(body or "", body_format)
    title_short = _take_words(title, budget.title_tokens, budget) if title else ""

    full_cost = estimate_tokens(plain, budget)
    truncated = full_cost > budget.body_tokens + budget.tail_tokens
    if truncated:
        head = _take_head(plain, budget.body_tokens, budget)
        tail = _take_tail(plain, budget.tail_tokens, budget)
        selected = head + (f"\n[…]\n{tail}" if tail and tail not in head else "")
    else:
        selected = plain

    heading_line = ""
    if headings and truncated:
        kept, used = [], 0
        for h in headings:
            if h == title:
                continue
            cost = estimate_tokens(h, budget) + 1
            if used + cost > budget.heading_tokens:
                break
            kept.append(h)
            used += cost
        heading_line = "; ".join(kept)

    parts = ["<article>"]
    if title_short:
        parts.append(f"<title>{defuse(title_short)}</title>")
    if heading_line:
        parts.append(f"<headings>{defuse(heading_line)}</headings>")
    parts.append(f"<body>\n{defuse(selected)}\n</body>")
    parts.append("</article>")
    prompt_text = "\n".join(parts)
    return PreparedInput(prompt_text=prompt_text, plain_body=plain, title=title,
                         truncated=truncated, estimated_tokens=estimate_tokens(prompt_text, budget))
