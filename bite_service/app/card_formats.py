"""Comparison and Steps as Bite formats: picked BEFORE the model writes the Bite (the format
picker of 30 Dec 2026), not added to it afterwards.

    comparison   the Bite's key points as two sides, before | after
    steps        the Bite's key points as numbered steps

Two ticks go with them: AddBrief (an intro of 1-2 sentences) and AddTakeaway (a closing
takeaway). One job, two model calls, in this order:

  1. the Bite, in the base format the ticks give (BASE): its points carry the article's facts;
  2. the block, written from that Bite by app/bite_card.py, as POST /v1/bite/card does.

On the card they come in the order picked: the brief, then the block, then the takeaway. So the
answer's Layout has Style and the block, KeyPoints "end" (the block after the text, and the
text is the brief), and the takeaway as the "Takeaway" callout, drawn right under the block and
moving with it (a Takeaway callout goes with the key points; any other closes the card). The
takeaway leaves the Summary, as the callout says it; the intro and the points stay, so a reader
that knows no Layout still has the whole Bite. The author can move the block afterwards like
any key points, and edit every piece.

When the block cannot be written, the Bite still comes back: a standard card, the takeaway left
in the text, and a card_not_written warning.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import replace

from app.bite_card import CALLOUT_MAX, CardRequest, clip, write_card
from app.bite_layout import full, suggest
from app.formats import BULLET
from app.llm import LlmError
from app.summarizer import Article, BiteResult, Summarizer, SummaryFailed
from app.textlen import read_time_sec

log = logging.getLogger("bite.card_formats")

CARD_FORMATS = ("comparison", "steps")
# (AddBrief, AddTakeaway) -> the format the Bite itself is written in.
BASE = {
    (False, False): "highlights",
    (True, False): "brief_highlights",
    (False, True): "highlights_takeaway",
    (True, True): "brief_highlights_takeaway",
}
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def base_format(add_brief: bool, add_takeaway: bool) -> str:
    return BASE[(bool(add_brief), bool(add_takeaway))]


def split_takeaway(summary: str) -> tuple[str, str]:
    """(the Summary without its closing lines, those lines): what comes after the last bullet."""
    lines = summary.split("\n")
    marks = [line.strip().startswith(BULLET) for line in lines]
    if True not in marks:
        return summary, ""
    last = len(marks) - 1 - marks[::-1].index(True)
    return "\n".join(lines[:last + 1]), " ".join(line.strip() for line in lines[last + 1:] if line.strip())


def callout_text(takeaway: str) -> str:
    """The takeaway as a callout line: whole when it fits, else its first sentence, else cut."""
    takeaway = " ".join(takeaway.split())
    if len(takeaway) > CALLOUT_MAX:
        takeaway = _SENTENCE_END.split(takeaway, maxsplit=1)[0]
    return clip(takeaway, CALLOUT_MAX)


def write_card_format(s: Summarizer, article: Article, on_event=None,
                      cancel: threading.Event | None = None) -> BiteResult:
    emit = on_event or (lambda kind, data: None)
    bite = s.summarize(replace(article, format=base_format(article.add_brief, article.add_takeaway)),
                       on_event=on_event, cancel=cancel)
    image = suggest(bite.Summary)["Image"]
    emit("card", {"Kind": article.format})
    try:
        card = write_card(s, CardRequest(headline=bite.Headline, summary=bite.Summary, kind=article.format,
                                         source_type=article.source_type, content_id=article.content_id),
                          on_event=None, cancel=cancel)
    except (SummaryFailed, LlmError) as e:
        if e.code == "cancelled" or (cancel is not None and cancel.is_set()):
            raise
        log.warning("card format %s: the block was not written (%s)", article.format, e.code)
        return replace(bite, Format=article.format, Layout=suggest(bite.Summary),
                       Warnings=[*bite.Warnings, {"Code": "card_not_written", "Values": []}])
    summary, takeaway = split_takeaway(bite.Summary) if article.add_takeaway else (bite.Summary, "")
    callout = None
    if article.add_takeaway:
        text = callout_text(takeaway) if takeaway else ((card.Callout or {}).get("Text") or "")
        callout = {"Label": "Takeaway", "Text": text} if text else None
    layout = full({"Image": image, "KeyPoints": "end", "Style": article.format, "Callout": callout,
                   "Comparison": card.Comparison, "Steps": card.Steps})
    rt = s.settings.read_time
    timing = dict(bite.Timing)
    timing["TotalMs"] = (timing.get("TotalMs") or 0) + (card.Timing.get("TotalMs") or 0)
    timing["CardMs"] = card.Timing.get("TotalMs")
    return replace(bite, Summary=summary, CharCount=s._len(summary),
                   ReadTimeSec=read_time_sec(summary, words_per_minute=rt.words_per_minute,
                                             step_sec=rt.step_sec, minimum_sec=rt.minimum_sec),
                   Format=article.format, Layout=layout, Attempts=bite.Attempts + card.Attempts,
                   Warnings=[*bite.Warnings, *card.Warnings], Timing=timing)
