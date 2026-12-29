"""Bite layouts: where the card shows the image and the key points (app/bite_layout.py).

The draft suggests one from the Bite's text, the author changes it, POST /v1/bite/draft/save
keeps it in dbo.BiteLayouts, and GET /v1/bites/{id} and GET /v1/bites/layouts give it back."""
import pytest

import app.api as api
from app import bite_layout
from app.bite_post import bite_post
from tests.test_api import make_app
from tests.test_bite_details import BACKEND, BITE_ID, Answer, backend_bite
from tests.test_bite_save import BODY, jwt, saving  # noqa: F401 - fixture
from tests.test_source_link import SourceDb, store

OTHER = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
NEVER = "11111111-2222-4333-8444-555555555555"
F = bite_layout.full   # a layout with every field: the positions, and no card pieces


# ------------------------------------------------------------------ the suggestion
@pytest.mark.parametrize("summary, layout", [
    # a Brief: no bullets, nothing to move
    ("GreenPack opened its second plant in Pune.", {"Image": "top", "KeyPoints": "inline"}),
    # Highlights only: no text to put them before or after
    ("• 120 jobs\n• Second plant\n• Pune", {"Image": "top", "KeyPoints": "inline"}),
    # the numbers are the news: key points first, the image under them (design 03)
    ("AI is reshaping BPO.\n• 70-80% of calls automated\n• 30% fewer back-office staff\n• Hiring slows",
     {"Image": "middle", "KeyPoints": "start"}),
    # words, not figures: the standard card
    ("A craft gin from India.\n• Small-batch distillation\n• Tulsi and juniper\n• Best neat",
     {"Image": "top", "KeyPoints": "end"}),
    # one point is not a list to lead with, even with a figure
    ("GreenPack opened a plant.\n• 120 jobs", {"Image": "top", "KeyPoints": "end"}),
    ("", {"Image": "top", "KeyPoints": "inline"}),
])
def test_the_suggestion_comes_from_the_bites_text(summary, layout):
    assert bite_layout.suggest(summary) == F(layout)


def test_the_suggestion_is_always_a_layout_the_save_accepts():
    for summary in ("x", "x\n• 1\n• 2", "x\n• a\n• b", "• a"):
        assert bite_layout.parse(bite_layout.suggest(summary)) == bite_layout.suggest(summary)
    for preset in bite_layout.PRESETS.values():
        assert bite_layout.parse(preset) == F(preset)


def test_the_draft_carries_the_suggestion():
    post = bite_post({"Kind": "bite", "BiteId": BITE_ID, "Result": {
        "Headline": "AI in BPO", "Summary": "AI is reshaping BPO.\n• 70% automated\n• 30% fewer staff"}})
    assert post["Layout"] == F({"Image": "middle", "KeyPoints": "start"})


def test_split_separates_the_key_points_from_the_text():
    assert bite_layout.split("Intro line.\n• One\n•  \n\n• Two\nClosing.") == (["Intro line.", "Closing."], ["One", "Two"])


@pytest.mark.parametrize("value, error", [
    ("top", "must be an object"),
    ({"Image": "left", "KeyPoints": "end"}, "Layout.Image must be one of: top, middle, hidden"),
    ({"Image": "top"}, "Layout.KeyPoints must be one of: start, middle, end, inline"),
    ({"Image": "top", "KeyPoints": 1}, "Layout.KeyPoints"),
])
def test_a_bad_layout_is_refused_with_what_is_allowed(value, error):
    with pytest.raises(ValueError, match=error):
        bite_layout.parse(value)


def test_any_case_is_accepted():
    assert bite_layout.parse({"Image": " Middle ", "KeyPoints": "START"}) == F({"Image": "middle", "KeyPoints": "start"})
    assert bite_layout.parse(None) is None


# ------------------------------------------------------------------ saving it
def test_the_layout_is_saved_with_the_bite(saving):
    c, db, _ = saving
    body = {**BODY, "Layout": {"Image": "Hidden", "KeyPoints": "inline"}}
    r = c.post("/v1/bite/draft/save", json=body, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["Data"]
    assert data["Layout"] == F({"Image": "hidden", "KeyPoints": "inline"})
    assert db.layouts == {data["BiteId"]: ("hidden", "inline", "standard", None, None, None, None)}
    assert r.get_json()["Message"] == "Bite posted."
    # a Bite just posted has its layout at once, without asking the database again
    r = c.get(f"/v1/bites/layouts?ids={data['BiteId'].upper()}")
    assert r.get_json()["Data"]["Layouts"] == {data["BiteId"]: F({"Image": "hidden", "KeyPoints": "inline"})}


def test_without_a_layout_nothing_is_written(saving):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and r.get_json()["Data"]["Layout"] is None
    assert db.layouts == {} and len(db.bites) == 1


def test_before_the_sql_script_the_bite_is_saved_without_its_layout(saving):
    c, db, _ = saving
    db.can_layout = False
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": {"Image": "middle", "KeyPoints": "start"}},
               headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and len(db.bites) == 1 and db.layouts == {}
    assert r.get_json()["Data"]["Layout"] is None
    assert "db/bite_layout.sql" in r.get_json()["Message"]


def test_a_bad_layout_saves_nothing(saving):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "Layout": {"Image": "side", "KeyPoints": "end"}},
               headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "Layout"
    assert db.bites == [] and db.layouts == {}


def test_a_dry_run_keeps_no_layout(saving):
    c, db, _ = saving
    svc = c.application.extensions["bite"]
    from app.bite_store import parse
    saved = svc.store.save("adedd200-b6a3-4d12-86a2-6d383f178865",
                           parse({**BODY, "Layout": {"Image": "top", "KeyPoints": "end"}}), dry_run=True)
    assert saved["Layout"] == F({"Image": "top", "KeyPoints": "end"}) and db.layouts == {} and svc.store._layouts == {}


# ------------------------------------------------------------------ reading it
@pytest.fixture
def layouts():
    app, _ = make_app()
    db = SourceDb()
    db.layouts = {BITE_ID: ("middle", "start"), OTHER: ("top", "end")}
    app.extensions["bite"].store = store(db)
    yield app.test_client(), db, app
    app.extensions["bite"].queue.stop()


def test_a_feed_gets_many_layouts_in_one_query(layouts):
    c, db, _ = layouts
    r = c.get(f"/v1/bites/layouts?ids={BITE_ID.upper()},{NEVER}&ids={OTHER}&ids={BITE_ID}")
    assert r.status_code == 200
    assert r.get_json()["Data"]["Layouts"] == {
        BITE_ID: F({"Image": "middle", "KeyPoints": "start"}),
        NEVER: None,                                  # none saved: the standard card
        OTHER: F({"Image": "top", "KeyPoints": "end"}),
    }
    assert db.layout_queries == 1 and r.headers["Cache-Control"] == "public, max-age=60"
    # asked again: kept, no query
    c.get(f"/v1/bites/layouts?ids={BITE_ID},{NEVER}")
    assert db.layout_queries == 1


@pytest.mark.parametrize("query", ["", "?ids=", "?ids=not-a-guid", "?ids=" + ",".join([NEVER[:-2] + f"{i:02d}" for i in range(51)])])
def test_the_ids_are_checked(layouts, query):
    c, db, _ = layouts
    r = c.get("/v1/bites/layouts" + query)
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "ids" and db.layout_queries == 0


def test_before_the_sql_script_every_card_is_the_standard_one(layouts):
    c, db, _ = layouts
    db.layouts_set_up = False
    r = c.get(f"/v1/bites/layouts?ids={BITE_ID}")
    assert r.status_code == 200 and r.get_json()["Data"]["Layouts"] == {BITE_ID: None}


def test_a_database_failure_still_answers(layouts):
    c, db, _ = layouts
    db.fail = True
    r = c.get(f"/v1/bites/layouts?ids={BITE_ID}")
    assert r.status_code == 200 and r.get_json()["Data"]["Layouts"] == {BITE_ID: None}


def test_without_a_database_layouts_are_off():
    app, _ = make_app()
    try:
        r = app.test_client().get(f"/v1/bites/layouts?ids={BITE_ID}")
        assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"
    finally:
        app.extensions["bite"].queue.stop()


def test_the_bite_details_carry_the_layout(layouts, monkeypatch):
    c, db, app = layouts
    app.extensions["bite"].settings.backend_url = BACKEND
    monkeypatch.setattr(api, "_backend_get", lambda url, **kw: Answer(body=backend_bite(SourceType="Quick BONC")))
    data = c.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]
    assert data["Layout"] == F({"Image": "middle", "KeyPoints": "start"})
