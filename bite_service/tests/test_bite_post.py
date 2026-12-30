"""POST /v1/bite/draft: the clone of /v1/bite/summary whose answers carry Data.BitePost, the
body of the backend's POST /api/bites."""
import json
import uuid

from app.bite_post import TITLE_MAX, bite_post
from tests.test_api import GOOD, LONG, app_client, make_app, parse_sse  # noqa: F401 - fixture

GUID = "08219d55-e228-40a5-a9ba-f1f60038481e"
TAGGED = json.dumps({"headline": "GreenPack opens in Pune",
                     "summary": "We opened our second plant in Pune in March 2026 with 120 people.",
                     "key_terms": ["GreenPack", "Pune"], "hashtags": ["#GreenPack", "#Pune"]})


def test_wait_returns_the_bite_and_its_post_body():
    app, _ = make_app([TAGGED])
    c = app.test_client()
    try:
        r = c.post("/v1/bite/draft", json={"Format": "brief", "Body": LONG, "ContentId": GUID.upper(),
                                            "SourceType": "post", "Wait": True})
        assert r.status_code == 200
        data = r.get_json()["Data"]
        post = data["BitePost"]
        assert post == {"BiteId": data["BiteId"], "Title": data["Result"]["Headline"], "Summary": data["Result"]["Summary"],
                        "KeyPoints": [], "Hashtags": [t.lstrip("#") for t in data["Result"]["Hashtags"]],
                        "SourcePostId": GUID, "SourceType": "Quick BONC", "SourceSlug": None,
                        "BiteSlug": "greenpack-opens-in-pune-" + data["BiteId"][:8],
                        # a Brief has no bullets to move: they stay in the text (app/bite_layout.py)
                        "Layout": {"Image": "top", "KeyPoints": "inline", "Style": "standard", "Tag": None,
                                   "Callout": None, "Comparison": None, "Steps": None, "BlockPosition": None}}
        assert data["StreamUrl"] == f"/v1/bite/draft/{data['JobId']}/stream"
    finally:
        app.extensions["bite"].queue.stop()


def test_queued_job_is_followed_under_create(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/draft", json={"Format": "brief", "Body": LONG, "ContentId": 5})
    assert r.status_code == 202
    data = r.get_json()["Data"]
    job_id = data["JobId"]
    assert data["StreamUrl"].startswith("/v1/bite/draft/")
    events = parse_sse(c.get(f"/v1/bite/draft/{job_id}/stream").get_data(as_text=True))
    done = [e for e in events if e[1] == "done"][0][2]
    # A ContentId that is not a GUID is no BONC post id: posted as a Bite made from scratch.
    assert done["BitePost"]["SourcePostId"] is None and done["BitePost"]["SourceType"] is None
    assert done["BitePost"]["Summary"] == done["Result"]["Summary"]
    snap = c.get(f"/v1/bite/draft/{job_id}").get_json()["Data"]
    assert snap["Status"] == "succeeded" and snap["BitePost"] == done["BitePost"]
    assert c.delete(f"/v1/bite/draft/{job_id}").status_code == 200


def test_the_summary_api_is_unchanged(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "Wait": True})
    data = r.get_json()["Data"]
    assert "BitePost" not in data
    assert "BitePost" not in c.get(f"/v1/bite/summary/{data['JobId']}").get_json()["Data"]


def test_bad_request_is_refused_like_the_summary_api(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/draft", json={"Format": "brief", "Body": ""})
    assert r.status_code == 400 and r.get_json()["Data"]["code"] == "invalid_field"


def test_long_author_title_is_cut_to_the_backend_limit():
    title = "Word " * 60
    post = bite_post({"Kind": "bite", "ContentId": None, "SourceType": "article",
                      "Result": {"Headline": title, "Summary": "x", "Hashtags": []}})
    assert len(post["Title"]) <= TITLE_MAX and post["Title"].endswith("…")
    assert bite_post({"Kind": "bite", "Result": None}) is None
    assert bite_post({"Kind": "translate", "Result": {"Headline": "h"}}) is None


def test_source_types_map_to_the_backend_names():
    def source(kind):
        return bite_post({"Kind": "bite", "ContentId": GUID, "SourceType": kind,
                          "Result": {"Headline": "h", "Summary": "s"}})["SourceType"]
    assert [source(k) for k in ("article", "network_article", "post", "group_post")] == \
        ["Article", "NetworkArticle", "Quick BONC", "Quick BONC"]


def test_every_bite_job_reserves_its_bite_id(app_client):
    """Yash, 18 Dec: the create call's answer carries the BiteId the Bite will be saved under."""
    c, _ = app_client
    r = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "ContentId": GUID})
    data = r.get_json()["Data"]
    assert r.status_code == 202 and str(uuid.UUID(data["BiteId"])) == data["BiteId"]
    assert c.get(f"/v1/bite/summary/{data['JobId']}").get_json()["Data"]["BiteId"] == data["BiteId"]
    # a second tap returns the same job, so the same BiteId
    again = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "ContentId": GUID}).get_json()["Data"]
    assert again["JobId"] == data["JobId"] and again["BiteId"] == data["BiteId"]
    other = c.post("/v1/bite/draft", json={"Format": "highlights", "Body": LONG}).get_json()["Data"]
    assert other["BiteId"] not in (None, data["BiteId"])


def test_a_translation_has_no_bite_id(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/translate", json={"Summary": "GreenPack opened its second plant in Pune.",
                                          "TargetLanguage": "hi"})
    assert r.get_json()["Data"]["BiteId"] is None


def test_the_stream_done_event_names_the_bite_id():
    app, _ = make_app([GOOD, GOOD])
    c = app.test_client()
    for path in ("summary", "draft"):
        data = c.post(f"/v1/bite/{path}", json={"Format": "brief", "Body": LONG}).get_json()["Data"]
        events = parse_sse(c.get(f"/v1/bite/{path}/{data['JobId']}/stream").get_data(as_text=True))
        done = [e for e in events if e[1] == "done"][0][2]
        assert done["BiteId"] == data["BiteId"]
        if path == "draft":
            assert done["BitePost"]["BiteId"] == data["BiteId"]
        else:
            assert "BitePost" not in done
    app.extensions["bite"].queue.stop()
