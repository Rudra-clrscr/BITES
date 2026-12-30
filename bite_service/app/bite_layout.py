"""Where a Bite's image and key points sit on its card: the author's choice before posting.

From the designs of 29 Dec 2026 (design/bte posiioning theme): the same Bite, its pieces in a
different order. Nothing is rewritten - the model writes the Bite as always, and the layout only
says where each piece goes:

    Image       top      above the title (the standard card)
                middle   between the title and the text
                hidden   not shown, even when the Bite has an ImageUrl
    KeyPoints   start    a "Key takeaways" box right under the title (a TL;DR): with the image
                         in the middle, the box is above the image (the app's "At the top")
                middle   the box right under the image, before the text (the app's "In the
                         middle"); with the image on top or hidden it is where start is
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

THE CARD'S OWN PIECES (since 29 Dec, the rest of the designs). A layout can also carry what the
model writes on request from the finished Bite (POST /v1/bite/card, app/bite_card.py), edited by
the author:

    Style       standard     the Bite as above
                comparison   the key points shown as two sides (Comparison), before | after
                steps        the key points shown as numbered steps (Steps)
    Tag         a chip above the title: "Market pulse"
    Callout     {"Label": "Key metric", "Text": "70-80% AI resolution"}: a box at the card's end

With Style comparison or steps the Summary's bullet lines are not shown - the block says them -
and the block has its own place, BlockPosition (start | middle | end, as KeyPoints; 30 Dec 2026).
Not sent, it takes the key points' place as before: end with KeyPoints end, else start. Kept in
the Blocks JSON ({"Comparison": ..., "Position": "end"}), so no column for it.

A "Takeaway" callout counts as a key point: it goes where KeyPoints says, right under the key
points box (or alone in that place when the block says the points), and with KeyPoints inline it
is the last line of the text, with no box. Any other callout closes the card.
"""
from __future__ import annotations

import json

from app.bite_card import (CALLOUT_LABEL_MAX, CALLOUT_MAX, ITEM_MAX, SIDE_ITEMS, SIDE_LABEL_MAX, STEP_TEXT_MAX,
                           STEP_TITLE_MAX, STEPS, TAG_MAX)
from app.formats import BULLET

IMAGE_POSITIONS = ("top", "middle", "hidden")
KEY_POINTS_POSITIONS = ("start", "middle", "end", "inline")
PRESETS: dict[str, dict] = {
    "standard": {"Image": "top", "KeyPoints": "end"},
    "title_first": {"Image": "middle", "KeyPoints": "end"},
    "key_points_first": {"Image": "middle", "KeyPoints": "start"},
    "text_only": {"Image": "hidden", "KeyPoints": "inline"},
}
STANDARD = PRESETS["standard"]
STYLES = ("standard", "comparison", "steps")
EMPTY_CONTENT = {"Style": "standard", "Tag": None, "Callout": None, "Comparison": None, "Steps": None,
                 "BlockPosition": None}
BLOCK_POSITIONS = ("start", "middle", "end")


def default_block_position(key_points: str | None) -> str:
    """Where a block goes when its place was not picked: the key points' (inline is start)."""
    return "end" if key_points == "end" else "middle" if key_points == "middle" else "start"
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
        return full(dict(PRESETS["standard"], KeyPoints="inline"))
    with_figures = sum(any(ch.isdigit() for ch in p) for p in points)
    if len(points) >= 2 and with_figures >= FIGURES_SHARE * len(points):
        return full(dict(PRESETS["key_points_first"]))
    return full(dict(STANDARD))


def full(layout: dict | None) -> dict | None:
    """A layout with every field: the positions, and the card's pieces (null when it has none)."""
    return None if layout is None else {"Image": layout.get("Image"), "KeyPoints": layout.get("KeyPoints"),
                                       **EMPTY_CONTENT, **layout}


def has_content(layout: dict | None) -> bool:
    """Whether a layout carries more than the two positions."""
    return bool(layout) and any(layout.get(k) not in (None, "standard") for k in EMPTY_CONTENT)


def _line(value, name: str, limit: int, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise ValueError(f"Layout.{name} is required.")
        return None
    if not isinstance(value, str):
        raise ValueError(f"Layout.{name} must be text.")
    value = " ".join(value.split())
    if not value and required:
        raise ValueError(f"Layout.{name} is required.")
    if len(value) > limit:
        raise ValueError(f"Layout.{name} can be at most {limit} characters.")
    return value or None


def _side(value, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f'Layout.{name} must be an object: {{"Label": "Before", "Items": ["..."]}}.')
    items = value.get("Items")
    if not isinstance(items, list):
        raise ValueError(f"Layout.{name}.Items must be a list of text.")
    items = [x for x in (_line(i, f"{name}.Items", ITEM_MAX) for i in items) if x]
    if not SIDE_ITEMS[0] <= len(items) <= SIDE_ITEMS[1]:
        raise ValueError(f"Layout.{name}.Items must have {SIDE_ITEMS[0]} to {SIDE_ITEMS[1]} points.")
    return {"Label": _line(value.get("Label"), f"{name}.Label", SIDE_LABEL_MAX, required=True), "Items": items}


def parse(value) -> dict | None:
    """The `Layout` of a save body, checked, with every field (see `full`), or None when not
    sent. Positions any case; the card's pieces are optional, except the block its Style needs.
    Raises ValueError with the message for the author."""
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
    style = value.get("Style") or "standard"
    if not isinstance(style, str) or style.strip().lower() not in STYLES:
        raise ValueError(f"Layout.Style must be one of: {', '.join(STYLES)}.")
    out["Style"] = style.strip().lower()
    out["Tag"] = _line(value.get("Tag"), "Tag", TAG_MAX)
    callout = value.get("Callout")
    out["Callout"] = None
    if callout is not None:
        if not isinstance(callout, dict):
            raise ValueError('Layout.Callout must be an object: {"Label": "Key metric", "Text": "..."}.')
        text = _line(callout.get("Text"), "Callout.Text", CALLOUT_MAX)
        if text:
            out["Callout"] = {"Label": _line(callout.get("Label"), "Callout.Label", CALLOUT_LABEL_MAX) or "Highlight",
                              "Text": text}
    out["Comparison"] = out["Steps"] = None
    if out["Style"] == "comparison":
        block = value.get("Comparison")
        if not isinstance(block, dict):
            raise ValueError("Layout.Comparison is required with Style comparison: "
                             '{"Left": {"Label", "Items"}, "Right": {"Label", "Items"}}.')
        out["Comparison"] = {"Left": _side(block.get("Left"), "Comparison.Left"),
                             "Right": _side(block.get("Right"), "Comparison.Right")}
    elif out["Style"] == "steps":
        steps = value.get("Steps")
        if not isinstance(steps, list):
            raise ValueError('Layout.Steps is required with Style steps: [{"Title": "...", "Text": "..."}].')
        out["Steps"] = []
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError('Each of Layout.Steps must be an object: {"Title": "...", "Text": "..."}.')
            title = _line(step.get("Title"), "Steps.Title", STEP_TITLE_MAX)
            text = _line(step.get("Text"), "Steps.Text", STEP_TEXT_MAX)
            if title or text:
                out["Steps"].append({"Title": title or text, "Text": text if title else ""})
        if not STEPS[0] <= len(out["Steps"]) <= STEPS[1]:
            raise ValueError(f"Layout.Steps must have {STEPS[0]} to {STEPS[1]} steps.")
    out["BlockPosition"] = None
    if out["Style"] != "standard":
        place = value.get("BlockPosition")
        if place is None or place == "":
            place = default_block_position(out["KeyPoints"])
        if not isinstance(place, str) or place.strip().lower() not in BLOCK_POSITIONS:
            raise ValueError(f"Layout.BlockPosition must be one of: {', '.join(BLOCK_POSITIONS)}.")
        out["BlockPosition"] = place.strip().lower()
    return out


def to_columns(layout: dict) -> tuple:
    """(Style, Tag, CalloutLabel, CalloutText, Blocks) of dbo.BiteLayouts for a parsed layout."""
    callout = layout.get("Callout") or {}
    block = ({"Comparison": layout["Comparison"]} if layout.get("Comparison")
             else {"Steps": layout["Steps"]} if layout.get("Steps") else None)
    if block:
        block["Position"] = layout.get("BlockPosition") or default_block_position(layout.get("KeyPoints"))
    return (layout.get("Style") or "standard", layout.get("Tag"), callout.get("Label"), callout.get("Text"),
            json.dumps(block, ensure_ascii=False) if block else None)


def from_row(row: dict) -> dict:
    """A dbo.BiteLayouts row (as FOR JSON gives it: the content columns may be missing) -> a full layout."""
    out = {"Image": str(row.get("ImagePosition")), "KeyPoints": str(row.get("KeyPointsPosition")), **EMPTY_CONTENT}
    out["Style"] = row.get("Style") or "standard"
    out["Tag"] = row.get("Tag") or None
    if row.get("CalloutText"):
        out["Callout"] = {"Label": row.get("CalloutLabel") or "Highlight", "Text": row["CalloutText"]}
    try:
        block = json.loads(row["Blocks"]) if row.get("Blocks") else {}
    except ValueError:
        block = {}
    if out["Style"] == "comparison" and isinstance(block.get("Comparison"), dict):
        out["Comparison"] = block["Comparison"]
    elif out["Style"] == "steps" and isinstance(block.get("Steps"), list):
        out["Steps"] = block["Steps"]
    else:
        out["Style"] = "standard" if out["Style"] in ("comparison", "steps") else out["Style"]
    if out["Style"] != "standard":
        place = block.get("Position")
        out["BlockPosition"] = place if place in BLOCK_POSITIONS else default_block_position(out["KeyPoints"])
    return out
