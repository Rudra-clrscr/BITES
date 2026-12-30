"""A Bite card's own pieces: written by the model on request (POST /v1/bite/card,
app/bite_card.py), edited by the author, saved in Layout (app/bite_layout.py)."""
import json

import pytest

from app import bite_card, bite_layout
from tests.test_api import make_app
from tests.test_bite_details import BITE_ID
from tests.test_bite_save import BODY, jwt, saving  # noqa: F401 - fixture
from tests.test_source_link import SourceDb, store

BITE = {"Headline": "AI Disruption in BPO",
        "Summary": "AI voice agents now resolve 70-80% of routine calls.\n• Back-office teams cut by 30-60%\n"
                   "• 600,000 roles exposed by 2027"}
EXTRAS = json.dumps({"tag": "Market pulse", "callout_label": "Key metric", "callout": "70-80% of calls resolved by AI"})
COMPARISON = json.dumps({"left_label": "Legacy ops", "right_label": "AI-driven",
                         "left": ["Manual inbound calls", "Large back-office teams"],
                         "right": ["70-80% calls automated", "30-60% smaller teams", "an extra point"],
                         "shift": "Automation absorbs routine work"})
STEPS = json.dumps({"steps": [{"title": "Automate the first line", "text": "AI agents take 70-80% of routine calls"},
                              {"title": "Trim the back office", "text": "Teams shrink by 30-60%"}],
                    "takeaway": "Reskill before 2027"})


def post(c, kind, **body):
    return c.post("/v1/bite/card", json={**BITE, "Kind": kind, "Wait": True, **body})


@pytest.fixture
def card():
    def make(*answers):
        app, client = make_app(list(answers))
        made.append(app)
        return app.test_client(), client
    made = []
    yield make
    for app in made:
        app.extensions["bite"].queue.stop()


# ------------------------------------------------------------------ the model's pieces
def test_extras_are_a_tag_and_a_callout(card):
    c, client = card(EXTRAS)
    r = post(c, "extras")
    assert r.status_code == 200, r.get_json()
    res = r.get_json()["Data"]["Result"]
    assert r.get_json()["Data"]["Kind"] == "card" and r.get_json()["Data"]["BiteId"] is None
    assert res["Tag"] == "Market pulse" and res["Callout"] == {"Label": "Key metric", "Text": "70-80% of calls resolved by AI"}
    assert res["Comparison"] is None and res["Steps"] is None and res["Warnings"] == []
    assert res["PromptVersion"] == bite_card.prompts()["version"]
    # written from the Bite, not an article; the grammar holds the label to the four
    assert BITE["Summary"] in client.calls[0][1]["content"]
    assert client.schemas[0]["properties"]["callout_label"]["enum"] == list(bite_card.CALLOUT_LABELS)


def test_a_comparison_has_two_sides_of_equal_length_and_a_key_shift(card):
    c, _ = card(COMPARISON)
    res = post(c, "comparison").get_json()["Data"]["Result"]
    assert res["Comparison"] == {"Left": {"Label": "Legacy ops", "Items": ["Manual inbound calls", "Large back-office teams"]},
                                 "Right": {"Label": "AI-driven", "Items": ["70-80% calls automated", "30-60% smaller teams"]}}
    assert res["Callout"] == {"Label": "Key shift", "Text": "Automation absorbs routine work"}


def test_a_comparison_with_no_real_change_is_flagged(card):
    same = json.dumps({"left_label": "Old process", "right_label": "New process", "left": ["Small-batch gin", "Tulsi"],
                       "right": ["Small-batch gin", "Tulsi"], "shift": "Small-batch production"})
    c, _ = card(same)
    assert post(c, "comparison").get_json()["Data"]["Result"]["Warnings"] == [{"Code": "sides_alike", "Values": []}]


def test_steps_and_a_takeaway(card):
    c, _ = card(STEPS)
    res = post(c, "steps").get_json()["Data"]["Result"]
    assert [s["Title"] for s in res["Steps"]] == ["Automate the first line", "Trim the back office"]
    assert res["Callout"] == {"Label": "Takeaway", "Text": "Reskill before 2027"}


def test_a_figure_the_bite_does_not_have_is_asked_again_then_flagged(card):
    wrong = json.dumps({"tag": "Market pulse", "callout_label": "Key metric", "callout": "95% of calls automated"})
    c, client = card(wrong, wrong)
    res = post(c, "extras").get_json()["Data"]["Result"]
    assert res["Warnings"] == [{"Code": "number_not_in_source", "Values": ["95"]}]
    assert res["Attempts"] == 2 and "95" in client.calls[1][-1]["content"]


def test_a_figure_put_right_on_the_second_answer_is_kept(card):
    wrong = json.dumps({"tag": "Market pulse", "callout_label": "Key metric", "callout": "95% of calls automated"})
    c, _ = card(wrong, EXTRAS)
    res = post(c, "extras").get_json()["Data"]["Result"]
    assert res["Warnings"] == [] and res["Callout"]["Text"] == "70-80% of calls resolved by AI"


def test_an_unusable_second_answer_keeps_the_first_card(card):
    wrong = json.dumps({"tag": "Market pulse", "callout_label": "Key metric", "callout": "95% of calls automated"})
    c, _ = card(wrong, "not json")
    res = post(c, "extras").get_json()["Data"]["Result"]
    assert res["Tag"] == "Market pulse" and res["Warnings"][0]["Values"] == ["95"]


def test_an_unusable_answer_is_asked_again_then_fails(card):
    one_step = json.dumps({"steps": [{"title": "Only one", "text": "x"}], "takeaway": ""})
    c, _ = card(one_step, STEPS)
    r = post(c, "steps")
    assert r.status_code == 200 and r.get_json()["Data"]["Result"]["Attempts"] == 2
    c, _ = card("not json", "still not json")
    r = post(c, "steps")
    assert r.status_code == 422 and r.get_json()["Data"]["code"] == "invalid_output"


def test_long_pieces_are_cut_at_a_word():
    out = bite_card.shape("extras", {"tag": "A very long category label for this story", "callout_label": "Nope",
                                     "callout": "word " * 40})
    assert len(out["Tag"]) <= bite_card.TAG_MAX and out["Tag"].endswith("…")
    assert len(out["Callout"]["Text"]) <= bite_card.CALLOUT_MAX and out["Callout"]["Label"] == "Highlight"


@pytest.mark.parametrize("body, field", [
    ({"Kind": "poster"}, "Kind"),
    ({"Summary": ""}, "Summary"),
    ({"Summary": "x" * 900}, "Summary"),
    ({"SourceType": "tweet"}, "SourceType"),
])
def test_the_request_is_checked(card, body, field):
    c, client = card()
    r = post(c, "extras", **body) if "Kind" not in body else c.post("/v1/bite/card", json={**BITE, **body})
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == field and client.calls == []


def test_without_wait_it_is_a_job_followed_under_card(card):
    c, _ = card(EXTRAS)
    r = c.post("/v1/bite/card", json={**BITE, "Kind": "extras"})
    assert r.status_code in (200, 202)
    data = r.get_json()["Data"]
    assert data["StreamUrl"].endswith(f"/v1/bite/card/{data['JobId']}/stream")
    c.application.extensions["bite"].queue.wait_done(c.application.extensions["bite"].queue.get(data["JobId"]), 5)
    got = c.get(f"/v1/bite/card/{data['JobId']}").get_json()["Data"]
    assert got["Status"] == "succeeded" and got["Result"]["Tag"] == "Market pulse"


# ------------------------------------------------------------------ the layout carries them
CARD_LAYOUT = {"Image": "top", "KeyPoints": "start", "Style": "comparison", "Tag": "Market pulse",
               "Callout": {"Label": "Key shift", "Text": "Automation absorbs routine work"},
               "Comparison": {"Left": {"Label": "Legacy ops", "Items": ["Manual calls"]},
                              "Right": {"Label": "AI-driven", "Items": ["70-80% automated"]}}}


def test_a_layout_with_a_comparison_is_saved_and_read_back(saving):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": CARD_LAYOUT}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["Data"]
    # Not picked: the block takes the key points' place (KeyPoints start).
    assert data["Layout"] == bite_layout.full({**CARD_LAYOUT, "BlockPosition": "start"})
    assert r.get_json()["Message"] == "Bite posted."
    image, kp, style, tag, label, text, blocks = db.layouts[data["BiteId"]]
    assert (style, tag, label, text) == ("comparison", "Market pulse", "Key shift", "Automation absorbs routine work")
    assert json.loads(blocks) == {"Comparison": CARD_LAYOUT["Comparison"], "Position": "start"}


def test_before_the_card_script_only_the_positions_are_saved(saving):
    c, db, _ = saving
    db.card_columns = False
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": CARD_LAYOUT}, headers={"X-Bonc-Token": jwt()})
    data = r.get_json()["Data"]
    assert r.status_code == 200 and db.layouts[data["BiteId"]] == ("top", "start")
    assert data["Layout"] == bite_layout.full({"Image": "top", "KeyPoints": "start"})
    assert "db/bite_card.sql" in r.get_json()["Message"]


def test_key_points_in_the_middle_are_saved_and_read_back(saving):
    c, db, _ = saving
    lay = {"Image": "middle", "KeyPoints": "Middle"}
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": lay}, headers={"X-Bonc-Token": jwt()})
    data = r.get_json()["Data"]
    assert r.status_code == 200 and db.layouts[data["BiteId"]][:2] == ("middle", "middle")
    assert data["Layout"] == bite_layout.full({"Image": "middle", "KeyPoints": "middle"})
    assert r.get_json()["Message"] == "Bite posted."


def test_before_the_card_script_key_points_in_the_middle_are_saved_at_the_start(saving):
    c, db, _ = saving
    db.card_columns = False
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": {"Image": "middle", "KeyPoints": "middle"}},
               headers={"X-Bonc-Token": jwt()})
    data = r.get_json()["Data"]
    assert r.status_code == 200 and db.layouts[data["BiteId"]] == ("middle", "start")
    assert data["Layout"]["KeyPoints"] == "start"
    assert 'Key points "middle" was saved as "start"' in r.get_json()["Message"]


@pytest.mark.parametrize("change, error", [
    ({"Style": "poster"}, "Layout.Style must be one of"),
    ({"Comparison": None}, "Layout.Comparison is required"),
    ({"Comparison": {"Left": {"Label": "A", "Items": []}, "Right": {"Label": "B", "Items": ["x"]}}}, "1 to 4 points"),
    ({"Tag": "x" * 31}, "Layout.Tag can be at most 30"),
    ({"Style": "steps", "Steps": [{"Title": "Only one"}]}, "2 to 5 steps"),
    ({"Callout": "Key metric"}, "Layout.Callout must be an object"),
])
def test_bad_card_pieces_are_refused(change, error):
    with pytest.raises(ValueError, match=error):
        bite_layout.parse({**CARD_LAYOUT, **change})


def test_a_standard_layout_drops_a_block_it_does_not_show():
    out = bite_layout.parse({**CARD_LAYOUT, "Style": "standard"})
    assert out["Comparison"] is None and out["Tag"] == "Market pulse"


def test_the_card_pieces_are_read_back_for_a_feed():
    db = SourceDb()
    db.layouts = {BITE_ID: ("top", "start", {"Style": "steps", "Tag": "Playbook", "CalloutLabel": "Takeaway",
                                             "CalloutText": "Reskill early",
                                             "Blocks": json.dumps({"Steps": [{"Title": "A", "Text": "a"},
                                                                             {"Title": "B", "Text": "b"}]})})}
    got = store(db).layouts([BITE_ID])[BITE_ID]
    assert got["Style"] == "steps" and got["Tag"] == "Playbook" and len(got["Steps"]) == 2
    assert got["Callout"] == {"Label": "Takeaway", "Text": "Reskill early"} and got["Comparison"] is None


def test_the_block_has_its_own_place_kept_in_the_blocks_json():
    lay = bite_layout.parse({**CARD_LAYOUT, "KeyPoints": "inline", "BlockPosition": "End"})
    assert lay["BlockPosition"] == "end" and lay["KeyPoints"] == "inline"
    blocks = bite_layout.to_columns(lay)[4]
    assert json.loads(blocks)["Position"] == "end"
    row = {"ImagePosition": "top", "KeyPointsPosition": "inline", "Style": "comparison", "Blocks": blocks}
    assert bite_layout.from_row(row)["BlockPosition"] == "end"
    # saved before it existed: the key points' place
    old = {**row, "KeyPointsPosition": "end", "Blocks": json.dumps({"Comparison": CARD_LAYOUT["Comparison"]})}
    assert bite_layout.from_row(old)["BlockPosition"] == "end"
    with pytest.raises(ValueError, match="Layout.BlockPosition must be one of"):
        bite_layout.parse({**CARD_LAYOUT, "BlockPosition": "left"})
    # a standard card has no block, so no place for one
    assert bite_layout.parse({"Image": "top", "KeyPoints": "end", "BlockPosition": "end"})["BlockPosition"] is None
