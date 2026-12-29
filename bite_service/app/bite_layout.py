"""Where a Bite's image and key points sit on its card: the author's choice before posting.

From the designs of 29 Dec 2026 (design/bte posiioning theme): the same Bite, its pieces in a
different order. Nothing is rewritten - the model writes the Bite as always, and the layout only
says where each piece goes:

    Image       top      above the title (the standard card)
                middle   between the title and the text
                hidden   not shown, even when the Bite has an ImageUrl
    KeyPoints   start    a "Key takeaways" box right under the title (a TL;DR)
                end      the box after the text (a takeaway summary)
                inline   no box: the bullet lines stay in the text where they are
                         (the design's "Hidden"; nothing the author wrote is ever dropped)

The key points are the Bite's own KeyPoints (up to 3, typed by the author) when it has any;
otherwise the Summary's bullet lines (those starting with "• ", app/formats.py), which then leave
the text. With "inline", own KeyPoints are shown as the first bullets of the text. A Bite with no
ImageUrl shows no image wherever Image says it goes.

The four named presets are the design's cards (Bites Updated 1, 01-04):

    standard          Image top,     KeyPoints end
    title_first       Image middle,  KeyPoints end
    key_points_first  Image middle,  KeyPoints start
    text_only         Image hidden,  KeyPoints inline

The draft comes with a suggested layout (`suggest`): a rule on the Bite the model wrote, not a
question to the model - the model never sees the image, and the author picks anyway. A Bite saved
without a layout (and every Bite from before) is the standard card.
"""
from __future__ import annotations

from app.formats import BULLET

IMAGE_POSITIONS = ("top", "middle", "hidden")
KEY_POINTS_POSITIONS = ("start", "end", "inline")
PRESETS: dict[str, dict] = {
    "standard": {"Image": "top", "KeyPoints": "end"},
    "title_first": {"Image": "middle", "KeyPoints": "end"},
    "key_points_first": {"Image": "middle", "KeyPoints": "start"},
    "text_only": {"Image": "hidden", "KeyPoints": "inline"},
}
STANDARD = PRESETS["standard"]
# Key points open the card when at least this share of them carry a figure ("70-80%", "₹10 Cr",
# "2027"): the numbers are the news, as on the design's "Key points at the start" card.
FIGURES_SHARE = 0.5


def split(summary: str) -> tuple[list[str], list[str]]:
    """(text lines, key points) of a Bite's Summary: bullet lines are its key points."""
    text, points = [], []
    for line in (summary or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(BULLET):
            point = line[len(BULLET):].strip()
            if point:
                points.append(point)
        else:
            text.append(line)
    return text, points


def suggest(summary: str) -> dict:
    """The layout a Bite starts with, from its text alone. Only bullets, or no bullets: there
    is nothing to move, so they stay in the text. Mostly figures: key points first, the image
    under them. Otherwise the standard card."""
    text, points = split(summary)
    if not text or not points:
        return dict(PRESETS["standard"], KeyPoints="inline")
    with_figures = sum(any(ch.isdigit() for ch in p) for p in points)
    if len(points) >= 2 and with_figures >= FIGURES_SHARE * len(points):
        return dict(PRESETS["key_points_first"])
    return dict(STANDARD)


def parse(value) -> dict | None:
    """The `Layout` of a save body, checked: {"Image": ..., "KeyPoints": ...}, any case, or None
    when not sent. Raises ValueError with the message for the author."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('Layout must be an object: {"Image": "top", "KeyPoints": "end"}.')
    out = {}
    for name, allowed in (("Image", IMAGE_POSITIONS), ("KeyPoints", KEY_POINTS_POSITIONS)):
        raw = value.get(name)
        if not isinstance(raw, str) or raw.strip().lower() not in allowed:
            raise ValueError(f"Layout.{name} must be one of: {', '.join(allowed)}.")
        out[name] = raw.strip().lower()
    return out
