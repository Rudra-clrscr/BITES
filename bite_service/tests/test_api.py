import json
import time

import pytest

from app import create_app
from app.config import QueueSettings, Settings
from app.llm import LlmError, ScriptedClient

LONG = "GreenPack opened its second plant in Pune in March 2026 with 120 people. " * 40
GOOD = json.dumps({"headline": "\U0001F331 GreenPack opens in Pune",
                   "summary": "We opened our second plant in Pune in March 2026 with 120 people."})


def make_app(answers=(GOOD,), token=None, demo=False, **queue):
    settings = Settings()
    settings.service_token = token
    settings.demo_page = demo
    if queue:
        settings.queue = QueueSettings(**queue)
    client = ScriptedClient(list(answers))
    app = create_app(settings, client)
    return app, client


@pytest.fixture
def app_client():
    app, client = make_app()
    yield app.test_client(), client
    app.extensions["bite"].queue.stop()


@pytest.fixture
def demo_client():
    """DEMO_PAGE=1: the /bonc admin knobs and the engagement mocks exist."""
    app, client = make_app(demo=True)
    yield app.test_client(), client
    app.extensions["bite"].queue.stop()


def wait_done(c, job_id, timeout=3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        data = c.get(f"/v1/bite/summary/{job_id}").get_json()["Data"]
        if data["Status"] in ("succeeded", "failed", "cancelled"):
            return data
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in fields:
            events.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return events


def test_the_old_paths_still_work(app_client):
    """POST /v1/bite/jobs and /v1/bite/jobs/<id>[/stream] were the names until /v1/bite/summary:
    callers built on them must keep working, and get the same job back for the same content."""
    c, _ = app_client
    new = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "ContentId": 91})
    old = c.post("/v1/bite/jobs", json={"Format": "brief", "Body": LONG, "ContentId": 91})
    assert new.status_code == old.status_code == 202
    job_id = new.get_json()["Data"]["JobId"]
    assert old.get_json()["Data"]["JobId"] == job_id
    assert old.get_json()["Data"]["StreamUrl"] == f"/v1/bite/summary/{job_id}/stream"
    assert wait_done(c, job_id)["Status"] == "succeeded"
    assert c.get(f"/v1/bite/jobs/{job_id}").get_json()["Data"]["Status"] == "succeeded"
    assert "event: done" in c.get(f"/v1/bite/jobs/{job_id}/stream").get_data(as_text=True)
    assert c.delete(f"/v1/bite/jobs/{job_id}").status_code == 200


def test_create_job_then_result(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/summary", json={"Format": "brief", "Title": "Plant", "Body": LONG, "ContentId": 77, "SourceType": "article"})
    assert r.status_code == 202
    body = r.get_json()
    assert set(body) == {"Success", "Message", "Data"} and body["Success"] is True
    data = body["Data"]
    assert data["ContentId"] == "77" and data["StreamUrl"] == f"/v1/bite/summary/{data['JobId']}/stream"
    done = wait_done(c, data["JobId"])
    assert done["Status"] == "succeeded"
    result = done["Result"]
    assert result["Source"] == "model" and result["CharCount"] <= 750
    assert result["PromptVersion"] == Settings().prompts().version
    # The article's Title is the headline: the model is not asked for one.
    assert result["Headline"] == "Plant" and result["HeadlineSource"] == "author"


def test_stream_delivers_every_event_and_resumes(app_client):
    c, _ = app_client
    job_id = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG}).get_json()["Data"]["JobId"]
    wait_done(c, job_id)
    r = c.get(f"/v1/bite/summary/{job_id}/stream")
    assert r.mimetype == "text/event-stream"
    events = parse_sse(r.get_data(as_text=True))
    kinds = [k for _, k, _ in events]
    assert kinds[-1] == "done" and "started" in kinds and "summary" in kinds
    summary = "".join(d["Delta"] for _, k, d in events if k == "summary")
    assert summary == events[-1][2]["Result"]["Summary"]
    # Resume after event 3: exactly the rest.
    r2 = c.get(f"/v1/bite/summary/{job_id}/stream", headers={"Last-Event-ID": "3"})
    assert [e[0] for e in parse_sse(r2.get_data(as_text=True))] == [e[0] for e in events if e[0] > 3]


def test_short_article_keeps_its_text_and_gets_model_hashtags():
    tags = json.dumps({"key_terms": ["engineers", "Indore"], "hashtags": ["#Engineers", "#Indore"]})
    app, client = make_app(answers=[tags])
    c = app.test_client()
    try:
        r = c.post("/v1/bite/summary", json={"Format": "brief", "Title": "Hiring", "Body": "We hired 12 engineers in Indore."})
        assert r.status_code == 202   # queued like any job: the model picks the hashtags
        done = wait_done(c, r.get_json()["Data"]["JobId"])
        result = done["Result"]
        assert result["Source"] == "original" and result["Summary"] == "We hired 12 engineers in Indore."
        assert result["Hashtags"] == ["#Engineers", "#Indore"]
        assert result["KeyTerms"] == ["engineers", "Indore"]
        assert len(client.calls) == 1
    finally:
        app.extensions["bite"].queue.stop()


@pytest.mark.parametrize("payload,status,code", [
    ({"Body": ""}, 400, "invalid_field"),
    ({"Body": 5}, 400, "invalid_field"),
    ({"Body": "x", "SourceType": "video"}, 400, "invalid_field"),
    ({"Body": "x", "BodyFormat": "pdf"}, 400, "invalid_field"),
    ({"Body": "x", "ContentId": True}, 400, "invalid_field"),
    ({"Body": "x", "Title": 3}, 400, "invalid_field"),
    ({"Body": "<p> </p>"}, 422, "empty_article"),
])
def test_bad_requests_use_the_envelope(app_client, payload, status, code):
    c, _ = app_client
    r = c.post("/v1/bite/summary", json=payload)
    assert r.status_code == status
    body = r.get_json()
    assert body["Success"] is False and body["Data"]["code"] == code


def test_not_json(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/summary", data="hello", content_type="text/plain")
    assert r.status_code == 400 and r.get_json()["Data"]["code"] == "invalid_json"


def test_body_too_large(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/summary", json={"Format": "brief", "Body": "x" * 100_001})
    assert r.status_code == 413 and r.get_json()["Data"]["code"] == "body_too_large"


def test_unknown_job_is_404(app_client):
    c, _ = app_client
    for url in ("/v1/bite/summary/nope", "/v1/bite/summary/nope/stream", "/v1/bite/translate/nope"):
        r = c.get(url)
        assert r.status_code == 404 and r.get_json()["Data"]["code"] == "job_not_found"


def test_failed_generation_reports_code():
    app, _ = make_app(answers=[LlmError("unavailable", "model server is not reachable")])
    c = app.test_client()
    job_id = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG}).get_json()["Data"]["JobId"]
    done = wait_done(c, job_id)
    assert done["Status"] == "failed" and done["Error"]["code"] == "unavailable"
    app.extensions["bite"].queue.stop()


def test_queue_full_is_503_with_retry_after():
    slow = [GOOD] * 5
    app, client = make_app(answers=slow, max_waiting=1)
    client.delay = 0.05
    c = app.test_client()
    # One running (or about to), one waiting: by the third submission there is no room.
    responses = [c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "ContentId": i}) for i in range(3)]
    refused = [r for r in responses if r.status_code == 503]
    assert refused, [r.status_code for r in responses]
    assert refused[0].get_json()["Data"]["code"] == "queue_full"
    assert int(refused[0].headers["Retry-After"]) >= 30
    app.extensions["bite"].queue.stop()


def test_token_is_enforced_when_set():
    app, _ = make_app(token="s3cret")
    c = app.test_client()
    assert c.post("/v1/bite/summary", json={"Format": "brief", "Body": "x"}).status_code == 401
    assert c.post("/v1/bite/summary", json={"Format": "brief", "Body": "x"}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    ok = c.post("/v1/bite/summary", json={"Format": "brief", "Body": "Short."}, headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 202
    # Health and readiness stay open for the load balancer and the deploy check.
    assert c.get("/health").status_code == 200
    assert c.get("/ready").get_json()["Data"]["service_auth"] == "enforced"
    app.extensions["bite"].queue.stop()


def test_ready_reports_model_down():
    app, client = make_app()
    client.healthy = False
    r = app.test_client().get("/ready")
    assert r.status_code == 503 and r.get_json()["Data"]["service_auth"] == "open"
    app.extensions["bite"].queue.stop()


def test_cancel_endpoint(app_client):
    c, _ = app_client
    job_id = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG}).get_json()["Data"]["JobId"]
    r = c.delete(f"/v1/bite/summary/{job_id}")
    assert r.status_code == 200 and r.get_json()["Success"] is True


def test_settings_endpoints(demo_client):
    c, _ = demo_client
    r = c.get("/v1/bite/settings")
    assert r.status_code == 200
    data = r.get_json()["Data"]
    assert data["limits"]["max_chars"] == 750
    assert data["limits"]["headline_max_chars"] == 80

    # Update settings
    up = c.post("/v1/bite/settings", json={"limits": {"max_chars": 900, "target_chars": 800, "headline_max_chars": 100}})
    assert up.status_code == 200
    up_data = up.get_json()["Data"]
    assert up_data["limits"]["max_chars"] == 900
    assert up_data["limits"]["target_chars"] == 800
    assert up_data["limits"]["headline_max_chars"] == 100

    # Check measure now accepts up to 900
    m = c.post("/v1/bite/measure", json={"Headline": "H" * 90, "Summary": "x " * 850}).get_json()["Data"]
    assert m["Headline"]["Ok"] is True
    assert m["Summary"]["Ok"] is True
    assert m["Summary"]["Max"] == 900

    # Validation errors
    bad = c.post("/v1/bite/settings", json={"limits": {"max_chars": 10}})
    assert bad.status_code == 400 and bad.get_json()["Data"]["code"] == "invalid_field"


def test_admin_logs_and_delete(demo_client):
    c, _ = demo_client
    # Submit a job so history has entries
    c.post("/v1/bite/summary", json={"Format": "brief", "Title": "Short", "Body": "Short post."})
    logs = c.get("/v1/bite/admin/logs").get_json()["Data"]
    assert isinstance(logs, list)
    assert len(logs) >= 1

    del_res = c.delete("/v1/bite/admin/bites/b-test-123")
    assert del_res.status_code == 200
    assert del_res.get_json()["Data"]["BiteId"] == "b-test-123"


def test_engagement_auth_login(demo_client):
    c, _ = demo_client
    users = c.get("/api/userService/users").get_json()["Data"]
    assert len(users) >= 5

    res = c.post("/api/userService/login", json={"EmailId": "rudra@boncnetwork.com"}).get_json()["Data"]
    assert res["UserId"] == "u-rudra"
    assert res["User"]["name"] == "Rudra Pratap Singh"

    # Custom dynamic user
    custom = c.post("/api/userService/login", json={"name": "Kavita Rao", "role": "Supply Chain VP"}).get_json()["Data"]
    assert custom["User"]["name"] == "Kavita Rao"
    assert custom["User"]["avatar"] == "KR"


def test_engagement_like_and_view_endpoints(demo_client):
    c, _ = demo_client
    art_id = f"art-test-{int(time.time() * 1000)}"
    bite_id = f"bite-test-{int(time.time() * 1000)}"

    # Like toggle with user 1
    r1 = c.post(f"/api/Article/like/{art_id}?userId=u-rudra").get_json()["Data"]
    assert r1["TargetId"] == art_id
    assert r1["Liked"] is True
    assert r1["LikesCount"] >= 1

    # Like toggle with user 2
    r2 = c.post(f"/api/Article/like/{art_id}?userId=u-asha").get_json()["Data"]
    assert r2["Liked"] is True
    assert r2["LikesCount"] == r1["LikesCount"] + 1

    # User 1 unlikes
    r3 = c.post(f"/api/Article/like/{art_id}?userId=u-rudra").get_json()["Data"]
    assert r3["Liked"] is False
    assert r3["LikesCount"] == r2["LikesCount"] - 1

    # View endpoint (new endpoint)
    v1 = c.post(f"/api/Bite/view/{bite_id}?userId=u-rudra").get_json()["Data"]
    assert v1["TargetId"] == bite_id
    assert v1["ViewsCount"] >= 1

    # Stats endpoint
    st = c.get(f"/v1/bite/{bite_id}/stats?userId=u-rudra").get_json()["Data"]
    assert st["ViewsCount"] >= 1


DEMO_ONLY_CALLS = [
    ("get", "/v1/bite/settings"), ("post", "/v1/bite/settings"), ("get", "/v1/bite/admin/logs"),
    ("delete", "/v1/bite/admin/bites/b1"), ("post", "/api/userService/login"),
    ("get", "/api/userService/users"), ("get", "/api/userService/me"), ("post", "/api/Article/like/a1"),
    ("post", "/api/Post/togglePostLike?postId=p1"), ("post", "/api/Bite/view/b1"),
    ("get", "/v1/bite/b1/stats"), ("get", "/v1/bite/stats"),
]


@pytest.mark.parametrize("method,url", DEMO_ONLY_CALLS)
def test_demo_only_routes_do_not_exist_in_production(method, url):
    app, _ = make_app(token="s3cret")          # demo off, as on a real server
    r = getattr(app.test_client(), method)(url, json={"limits": {"max_chars": 5000}},
                                           headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 404 and r.get_json()["Data"]["code"] == "not_found"
    assert app.extensions["bite"].settings.limits.max_chars == 750
    app.extensions["bite"].queue.stop()


def test_admin_routes_need_the_token_even_in_the_demo():
    app, _ = make_app(token="s3cret", demo=True)
    c = app.test_client()
    assert c.post("/v1/bite/settings", json={"limits": {"max_chars": 900}}).status_code == 401
    assert c.get("/v1/bite/admin/logs").status_code == 401
    assert c.delete("/v1/bite/admin/bites/b1").status_code == 401
    assert app.extensions["bite"].settings.limits.max_chars == 750
    auth = {"Authorization": "Bearer s3cret"}
    assert c.post("/v1/bite/settings", json={"limits": {"max_chars": 900}}, headers=auth).status_code == 200
    # The engagement mocks hold nothing secret and /bonc calls them without the token.
    assert c.get("/api/userService/users").status_code == 200
    app.extensions["bite"].queue.stop()


@pytest.mark.parametrize("payload", [
    {"limits": {"max_chars": 300}},                          # target_chars 650 would be above it
    {"limits": {"max_chars": 900, "target_chars": 950}},
    {"limits": {"max_chars": 900, "max_emoji": "lots"}},     # one bad field refuses the lot
    {"limits": {"max_chars": True}},
    {"limits": {"count_rule": "codepoints"}},
    {"llm": {"temperature": 5}},
    {"limits": [1]},
])
def test_refused_settings_change_nothing(demo_client, payload):
    c, _ = demo_client
    before = c.get("/v1/bite/settings").get_json()["Data"]
    r = c.post("/v1/bite/settings", json=payload)
    assert r.status_code == 400 and r.get_json()["Data"]["code"] == "invalid_field"
    assert c.get("/v1/bite/settings").get_json()["Data"] == before


def test_settings_reach_the_model_client_and_read_time(demo_client):
    c, client = demo_client
    client.temperature = 0.3                    # as LlamaServerClient has it
    data = c.post("/v1/bite/settings", json={"llm": {"temperature": 0.9},
                                              "read_time": {"minimum_sec": 10}}).get_json()["Data"]
    assert client.temperature == 0.9 and data["read_time"]["minimum_sec"] == 10
    m = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "Two words."}).get_json()["Data"]
    assert m["ReadTimeSec"] == 10


def test_wait_returns_the_finished_bite_in_one_response(app_client):
    c, _ = app_client
    r = c.post("/v1/bite/summary", json={"Format": "brief", "Title": "Plant", "Body": LONG, "SourceType": "article", "Wait": True})
    assert r.status_code == 200
    data = r.get_json()["Data"]
    assert data["Status"] == "succeeded" and data["JobId"]
    assert data["Result"]["Source"] == "model" and data["Result"]["Headline"] == "Plant"
    assert data["Result"]["CharCount"] <= 750
    bad = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "Wait": "yes"})
    assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "Wait"


def test_body_can_be_sent_as_content_or_article_content():
    tags = json.dumps({"key_terms": ["engineers", "Indore"], "hashtags": ["#Engineers", "#Indore"]})
    app, _ = make_app(answers=[tags, tags])
    c = app.test_client()
    try:
        for name in ("Content", "ArticleContent"):
            r = c.post("/v1/bite/summary", json={"Format": "brief", "Title": "Hiring", name: "We hired 12 engineers in Indore.",
                                               "ContentId": name, "Wait": True})
            assert r.status_code == 200
            res = r.get_json()["Data"]["Result"]
            assert res["Source"] == "original" and res["Summary"] == "We hired 12 engineers in Indore."
            assert res["Hashtags"] == ["#Engineers", "#Indore"]
    finally:
        app.extensions["bite"].queue.stop()


def test_wait_requires_token_and_maps_errors():
    app, _ = make_app(answers=[LlmError("unavailable", "model server down")], token="s3cret")
    c = app.test_client()
    try:
        assert c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "Wait": True}).status_code == 401
        auth = {"Authorization": "Bearer s3cret"}
        bad = c.post("/v1/bite/summary", json={"Format": "brief", "Body": "<p> </p>", "Wait": True}, headers=auth)
        assert bad.status_code == 422 and bad.get_json()["Data"]["code"] == "empty_article"
        down = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "Wait": True}, headers=auth)
        assert down.status_code == 503 and down.get_json()["Data"]["code"] == "unavailable"
    finally:
        app.extensions["bite"].queue.stop()


def test_wait_works_without_background_worker():
    app = create_app(Settings(), ScriptedClient([GOOD]), start_worker=False)
    r = app.test_client().post("/v1/bite/summary", json={"Format": "brief", "Title": "Plant", "Body": LONG, "Wait": True})
    assert r.status_code == 200
    data = r.get_json()["Data"]
    assert data["Status"] == "succeeded" and data["Result"]["Headline"] == "Plant"


def test_the_old_create_endpoint_is_gone(app_client):
    c, _ = app_client
    assert c.post("/v1/bite/create", json={"Body": LONG}).status_code in (404, 405)
