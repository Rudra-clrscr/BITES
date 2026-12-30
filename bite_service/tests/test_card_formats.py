"""Comparison and Steps as Bite formats (app/card_formats.py): picked before the Bite is
written; the Bite, then its block, in one job. The card: brief, block, takeaway."""
import json

import pytest

from app import bite_layout
from app.card_formats import base_format, callout_text, split_takeaway, write_card_format
from app.config import Settings
from app.formats import BULLET
from app.llm import LlmError, ScriptedClient
from app.summarizer import Article, Summarizer
from app.textlen import length

from tests.test_api import make_app
from tests.test_formats import POINTS
from tests.test_summarizer import LONG_BODY

HEAD = "GreenPack opens a second plant in Pune"
INTRO = "GreenPack has opened a second plant in Pune."
TAKEAWAY = "Visit our stall at PackExpo Mumbai to see samples."
COMPARISON = json.dumps({"left_label": "Before", "right_label": "Now", "left": ["One plant", "60 people"],
                         "right": ["Two plants", "120 people"], "shift": "Capacity doubles in Pune"})
STEPS = json.dumps({"steps": [{"title": "Open the plant", "text": "Second site in Pune, March 2026"},
                              {"title": "Hire", "text": "120 people on the line"}],
                    "takeaway": "Book a visit"})


def bite(brief=False, takeaway=False):
    out = {"headline": HEAD, "points": POINTS[1:]}
    if brief:
        out["intro"] = INTRO
    if takeaway:
        out["takeaway"] = TAKEAWAY
    return json.dumps(out)


def run(fmt, *answers, brief=False, takeaway=False, events=None):
    client = ScriptedClient(list(answers))
    s = Summarizer(Settings(), client)
    on_event = (lambda k, d: events.append((k, d))) if events is not None else None
    r = write_card_format(s, Article(title="", body=LONG_BODY, format=fmt, add_brief=brief, add_takeaway=takeaway),
                          on_event=on_event)
    return r, client


@pytest.mark.parametrize("brief, takeaway, base", [
    (False, False, "highlights"), (True, False, "brief_highlights"),
    (False, True, "highlights_takeaway"), (True, True, "brief_highlights_takeaway")])
def test_the_ticks_pick_the_format_the_bite_is_written_in(brief, takeaway, base):
    assert base_format(brief, takeaway) == base


def test_a_comparison_with_brief_and_takeaway_reads_brief_then_block_then_takeaway():
    events = []
    r, client = run("comparison", bite(True, True), COMPARISON, brief=True, takeaway=True, events=events)
    # The intro and the points stay in the Summary; the takeaway moves to the callout.
    assert r.Summary.split("\n")[0] == INTRO and TAKEAWAY not in r.Summary
    assert r.Summary.split("\n")[1].startswith(BULLET) and r.CharCount == length(r.Summary)
    assert r.Format == "comparison" and r.Layout["Style"] == "comparison"
    assert r.Layout["KeyPoints"] == "end"   # the block after the text (the brief)
    assert r.Layout["Comparison"]["Left"] == {"Label": "Before", "Items": ["One plant", "60 people"]}
    assert r.Layout["Callout"] == {"Label": "Takeaway", "Text": TAKEAWAY.rstrip(".")}
    assert bite_layout.parse(r.Layout) == r.Layout   # saves as it is
    assert "card" in [k for k, _ in events]
    # The Bite was written in the format with both, and the card from that Bite.
    assert '"takeaway"' in json.dumps(client.schemas[0]) and '"intro"' in json.dumps(client.schemas[0])
    assert POINTS[1] in client.calls[1][-1]["content"]


def test_steps_without_ticks_is_the_block_alone():
    r, _ = run("steps", bite(), STEPS)
    assert all(line.startswith(BULLET) for line in r.Summary.split("\n"))
    assert r.Layout["Style"] == "steps" and len(r.Layout["Steps"]) == 2
    assert r.Layout["Callout"] is None   # no takeaway asked for: the card's own is not used


def test_a_failed_block_still_gives_the_bite_as_a_standard_card():
    r, _ = run("steps", bite(takeaway=True), "not json", "still not json", takeaway=True)
    assert r.Layout["Style"] == "standard" and TAKEAWAY in r.Summary
    assert "card_not_written" in [w["Code"] for w in r.Warnings]


def test_the_model_gone_during_the_block_still_gives_the_bite():
    r, _ = run("comparison", bite(), LlmError("unavailable", "down"))
    assert r.Layout["Style"] == "standard" and "card_not_written" in [w["Code"] for w in r.Warnings]


def test_split_takeaway_and_a_long_takeaway_keeps_its_first_sentence():
    assert split_takeaway(f"{INTRO}\n• a\n• b\n{TAKEAWAY}") == (f"{INTRO}\n• a\n• b", TAKEAWAY)
    assert split_takeaway("• a\n• b") == ("• a\n• b", "")
    long = "Book a visit to the Pune plant this month. " + "It runs " + "very " * 40 + "well."
    assert callout_text(long) == "Book a visit to the Pune plant this month"


def test_the_block_is_written_from_the_article_and_the_takeaway_asked_short():
    r, client = run("steps", bite(takeaway=True), STEPS, takeaway=True)
    summary_ask, card_ask = client.calls[0][-1]["content"], client.calls[1][-1]["content"]
    assert "at most 15 words" in summary_ask                  # the takeaway fits its callout
    assert "<article>" in card_ask and LONG_BODY.split()[0] in card_ask   # the article's own steps
    assert '"First"' in card_ask and POINTS[1] in card_ask     # with the Bite beside it
    # a plain Bite is not asked for a short takeaway
    _, plain = run("steps", bite(), STEPS)
    assert "at most 15 words" not in plain.calls[0][-1]["content"]


def test_a_takeaway_too_long_for_the_callout_is_said_again_not_cut():
    long = "Clinics that " + "keep " * 30 + "logs live save doses"
    out = json.loads(bite(takeaway=True))
    out["takeaway"] = long
    r, client = run("steps", json.dumps(out), STEPS, json.dumps({"takeaway": "Live logs save doses."}), takeaway=True)
    assert r.Layout["Callout"] == {"Label": "Takeaway", "Text": "Live logs save doses"}
    assert long in client.calls[2][-1]["content"]
    # the model failing that too: cut, as before
    assert callout_text(long, lambda t: None).endswith("…")


def test_the_draft_answer_carries_the_card_in_bite_post():
    app, _ = make_app([bite(True, True), COMPARISON])
    c = app.test_client()
    r = c.post("/v1/bite/draft", json={"Format": "comparison", "AddBrief": True, "AddTakeaway": True,
                                       "Body": LONG_BODY, "Wait": True})
    data = r.get_json()["Data"]
    assert r.status_code == 200, data
    assert data["Result"]["Format"] == "comparison"
    post = data["BitePost"]
    assert post["Layout"]["Style"] == "comparison" and post["Layout"]["Callout"]["Label"] == "Takeaway"
    assert post["Summary"] == data["Result"]["Summary"] and TAKEAWAY not in post["Summary"]
    app.extensions["bite"].queue.stop()


def test_the_ticks_are_checked_and_ignored_for_other_formats():
    app, client = make_app([json.dumps({"headline": HEAD, "points": POINTS})])
    c = app.test_client()
    bad = c.post("/v1/bite/draft", json={"Format": "steps", "AddBrief": "yes", "Body": LONG_BODY})
    assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "AddBrief"
    r = c.post("/v1/bite/draft", json={"Format": "highlights", "AddTakeaway": True, "Body": LONG_BODY, "Wait": True})
    assert r.status_code == 200 and r.get_json()["Data"]["BitePost"]["Layout"]["Style"] == "standard"
    assert '"takeaway"' not in json.dumps(client.schemas[0])
    app.extensions["bite"].queue.stop()
