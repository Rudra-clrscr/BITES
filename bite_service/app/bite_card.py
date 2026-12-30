"""The small pieces of a Bite's card that the model writes on request (POST /v1/bite/card).

From the designs of 29 Dec 2026 (design/bte posiioning theme): besides the image and the key
points (app/bite_layout.py), a card can carry

    a tag          "Market pulse", "Playbook": the kind of story, a chip above the title
    a callout      a label and one line: "Key metric: 70-80% AI resolution"
    a comparison   two sides, before and after ("Legacy ops" | "AI-driven"), point by point
    steps          2-4 numbered steps, each a short title and a line

They are written from the FINISHED Bite (after the author's edits), never from the article, so
they say only what the Bite says - and only when asked: the summary's own prompt is unchanged
and a Bite is no slower. Three kinds of request, each one short model call in the same
one-at-a-time queue as Bites (app/jobs.py):

    extras       the tag and the callout (the demo asks right after the draft is written)
    comparison   the two sides, and the change between them as a "Key shift" callout
    steps        the steps, and a "Takeaway" callout

The grammar holds the model to the shape; lengths are clipped here at a word boundary. A figure
the card has and its source does not is asked for again once (number_fix); still there, it is a
number_not_in_source warning. The author can change every word before posting; POST
/v1/bite/draft/save keeps it in Layout.

Format comparison / steps of a new Bite (app/card_formats.py) send the article too (`source`):
their block is written from it, so the steps are the article's own, in its order.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from app.language import resolve
from app.llm import Completion, LlmError
from app.output import clean

if TYPE_CHECKING:
    from app.summarizer import OnEvent, Summarizer

PROMPT_FILE = Path(__file__).resolve().parent.parent / "config" / "prompts" / "bite_card.yaml"
KINDS = ("extras", "comparison", "steps")
FROM_ARTICLE = ("comparison", "steps")   # kinds with a *_article prompt
# The labels the model picks a callout's from. An author may type their own (bite_layout).
CALLOUT_LABELS = ("Key metric", "Highlight", "Takeaway", "Key shift")
TAG_MAX = 30
CALLOUT_LABEL_MAX = 24
CALLOUT_MAX = 120
SIDE_LABEL_MAX = 24
SIDE_ITEMS = (1, 4)       # points per side: at least, at most
ITEM_MAX = 60
STEPS = (2, 5)            # steps: at least, at most
STEP_TITLE_MAX = 50
STEP_TEXT_MAX = 100


@dataclass
class CardRequest:
    headline: str
    summary: str
    kind: str                       # one of KINDS, checked by the API
    source_type: str = "article"
    content_id: str | None = None
    source: str = ""                # the article, as the summary saw it (card formats only)
    # Read by app/jobs.py for every job: a card is not a format or an Advanced Bite.
    format: str | None = None
    advanced: bool = False
    include_facts: tuple = ()


@dataclass
class CardResult:
    Kind: str
    Tag: str | None = None
    Callout: dict | None = None             # {"Label": ..., "Text": ...}
    Comparison: dict | None = None          # {"Left": {"Label", "Items"}, "Right": {...}}
    Steps: list | None = None               # [{"Title": ..., "Text": ...}]
    Language: str | None = None
    Warnings: list[dict] = field(default_factory=list)
    Attempts: int = 1
    Model: str | None = None
    PromptVersion: str | None = None
    Timing: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def clip(text, limit: int) -> str:
    """One clean line of at most `limit` characters, cut at a word with "…" when longer."""
    text = clean(str(text or ""), max_emoji=0).strip(" .;,:-")
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else head
    return cut.rstrip(" ,;:-") + "…"


def _strings(n: tuple[int, int]) -> dict:
    return {"type": "array", "items": {"type": "string"}, "minItems": n[0], "maxItems": n[1]}


def _schema(kind: str) -> dict:
    if kind == "extras":
        props = {"tag": {"type": "string"}, "callout_label": {"type": "string", "enum": list(CALLOUT_LABELS)},
                 "callout": {"type": "string"}}
    elif kind == "comparison":
        props = {"left_label": {"type": "string"}, "right_label": {"type": "string"},
                 "left": _strings((2, 3)), "right": _strings((2, 3)),
                 "shift": {"type": "string"}}
    else:
        step = {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}},
                "required": ["title", "text"], "additionalProperties": False}
        props = {"steps": {"type": "array", "items": step, "minItems": STEPS[0], "maxItems": 4},
                 "takeaway": {"type": "string"}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


class CardOutputError(ValueError):
    pass


def shape(kind: str, out: dict) -> dict:
    """The model's JSON -> the card's fields, clipped. Raises CardOutputError when too little
    is left to show (an empty tag, a side with no point, fewer than two steps)."""
    if kind == "extras":
        tag, text = clip(out.get("tag"), TAG_MAX), clip(out.get("callout"), CALLOUT_MAX)
        label = out.get("callout_label") if out.get("callout_label") in CALLOUT_LABELS else "Highlight"
        if not tag and not text:
            raise CardOutputError("no tag and no callout")
        return {"Tag": tag or None, "Callout": {"Label": label, "Text": text} if text else None}
    if kind == "comparison":
        left = [clip(x, ITEM_MAX) for x in out.get("left") or []]
        right = [clip(x, ITEM_MAX) for x in out.get("right") or []]
        left, right = [x for x in left if x], [x for x in right if x]
        n = min(len(left), len(right), SIDE_ITEMS[1])
        if n < 1:
            raise CardOutputError("a side has no points")
        shift = clip(out.get("shift"), CALLOUT_MAX)
        return {"Comparison": {"Left": {"Label": clip(out.get("left_label"), SIDE_LABEL_MAX) or "Before",
                                        "Items": left[:n]},
                               "Right": {"Label": clip(out.get("right_label"), SIDE_LABEL_MAX) or "After",
                                         "Items": right[:n]}},
                "Callout": {"Label": "Key shift", "Text": shift} if shift else None}
    steps = []
    for s in out.get("steps") or []:
        if isinstance(s, dict):
            title, text = clip(s.get("title"), STEP_TITLE_MAX), clip(s.get("text"), STEP_TEXT_MAX)
            if title or text:
                steps.append({"Title": title or text, "Text": text if title else ""})
    if len(steps) < STEPS[0]:
        raise CardOutputError("fewer than two steps")
    takeaway = clip(out.get("takeaway"), CALLOUT_MAX)
    return {"Steps": steps[:STEPS[1]], "Callout": {"Label": "Takeaway", "Text": takeaway} if takeaway else None}


def sides_alike(comparison: dict | None) -> bool:
    """Whether at least half the points are the same on both sides: no real before and after."""
    if not comparison:
        return False
    left = [" ".join(x.casefold().split()) for x in comparison["Left"]["Items"]]
    right = [" ".join(x.casefold().split()) for x in comparison["Right"]["Items"]]
    same = sum(1 for a, b in zip(left, right) if a == b)
    return same * 2 >= max(len(left), 1)


def _texts(fields: dict) -> str:
    """Every word the card shows, for the figure check."""
    parts = [fields.get("Tag") or ""]
    if fields.get("Callout"):
        parts.append(fields["Callout"]["Text"])
    if fields.get("Comparison"):
        for side in ("Left", "Right"):
            parts += [fields["Comparison"][side]["Label"], *fields["Comparison"][side]["Items"]]
    for s in fields.get("Steps") or []:
        parts += [s["Title"], s["Text"]]
    return " ".join(parts)


@lru_cache(maxsize=1)
def prompts() -> dict:
    """config/prompts/bite_card.yaml, read once. Raises ValueError when a prompt is missing."""
    raw = yaml.safe_load(PROMPT_FILE.read_text(encoding="utf-8")) or {}
    missing = [k for k in ("version", "system", *KINDS, *(f"{k}_article" for k in FROM_ARTICLE),
                           "number_fix", "takeaway_short") if not raw.get(k)]
    if missing:
        raise ValueError(f"{PROMPT_FILE}: missing {', '.join(missing)}")
    return {k: str(v) for k, v in raw.items()}


def short_takeaway(s: "Summarizer", text: str, cancel: threading.Event | None = None) -> str | None:
    """`text` said again in one sentence that fits a callout (CALLOUT_MAX), by one short model
    call. None when the model fails or its sentence is still too long; a cancel is raised."""
    p = prompts()
    language = resolve(None, text)
    messages = [{"role": "system", "content": p["system"].format(language=language.name)},
                {"role": "user", "content": p["takeaway_short"].format(takeaway=text, language=language.name)}]
    schema = {"type": "object", "properties": {"takeaway": {"type": "string"}},
              "required": ["takeaway"], "additionalProperties": False}
    try:
        out = json.loads(s.client.complete(messages, schema=schema, cancel=cancel).text)
    except LlmError as e:
        if e.code == "cancelled" or (cancel is not None and cancel.is_set()):
            raise
        return None
    except ValueError:
        return None
    short = clean(str(out.get("takeaway") or "") if isinstance(out, dict) else "", max_emoji=0).strip(" ;,:-")
    return short if 0 < len(short) <= CALLOUT_MAX else None


def write_card(s: "Summarizer", req: CardRequest, on_event: "OnEvent | None" = None,
               cancel: threading.Event | None = None) -> CardResult:
    from app.summarizer import SummaryFailed, numbers_not_in_source

    p = prompts()
    language = resolve(None, req.summary)
    bite = f"{req.headline}\n{req.summary}".strip()
    from_article = bool(req.source.strip()) and req.kind in FROM_ARTICLE
    prompt = (p[f"{req.kind}_article"].format(article=req.source, bite=bite, language=language.name)
              if from_article else p[req.kind].format(bite=bite, language=language.name))
    messages = [{"role": "system", "content": p["system"].format(language=language.name)},
                {"role": "user", "content": prompt}]
    checked_against = f"{req.source}\n{bite}" if from_article else bite
    schema = _schema(req.kind)
    completions: list[Completion] = []
    attempts, left, fix_left = 0, s.settings.retries.invalid_output, 1
    best = None                     # (figures not in the source, fields): the fewest wins
    while True:
        attempts += 1
        if attempts > 1:
            (on_event or (lambda k, d: None))("reset", {"Attempt": attempts, "Reason": "invalid_output"})
        try:
            completion = s.client.complete(messages, schema=schema, cancel=cancel)
        except LlmError as e:
            if best is None or e.code == "cancelled" or (cancel is not None and cancel.is_set()):
                raise
            break                   # the model gone during the figures' retry: keep the first card
        completions.append(completion)
        try:
            out = json.loads(completion.text)
            if not isinstance(out, dict):
                raise CardOutputError("not a JSON object")
            fields = shape(req.kind, out)
        except (ValueError, CardOutputError) as e:
            if best is not None:
                break               # the figures' retry came back unusable: keep the first card
            if left > 0:
                left -= 1
                continue
            raise SummaryFailed("invalid_output", f"the model's card could not be used ({e})") from None
        added = numbers_not_in_source(_texts(fields), checked_against)
        if best is None or len(added) < len(best[0]):
            best = (added, fields)
        if added and fix_left > 0:
            # "67%" for the article's "two-thirds": asked once more, with the figures named.
            fix_left -= 1
            messages = [*messages, {"role": "assistant", "content": completion.text},
                        {"role": "user", "content": p["number_fix"].format(numbers=", ".join(added))}]
            continue
        break
    added, fields = best
    warnings = []
    if added:
        warnings.append({"Code": "number_not_in_source", "Values": added})
    if sides_alike(fields.get("Comparison")):
        # A Bite with no before and after: the 2B model then writes the same points on both sides
        # (a craft gin's botanicals, 29 Dec). Say so: the author writes it or picks another card.
        warnings.append({"Code": "sides_alike", "Values": []})
    return CardResult(
        Kind=req.kind, Language=language.code, Warnings=warnings, Attempts=attempts,
        Model=s.settings.llm.name, PromptVersion=p["version"], **fields,
        Timing={"TtftMs": completions[0].ttft_ms, "TotalMs": sum(c.total_ms or 0 for c in completions),
                "PromptTokens": completions[0].prompt_tokens,
                "CompletionTokens": sum(c.completion_tokens or 0 for c in completions) or None})
