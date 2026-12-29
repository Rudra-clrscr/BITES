"""A Bite's source: BitePost.SourceSlug, and GET /v1/bite/source/<id> ("Read full article")."""
import json
import pytest

from app.bite_store import SOURCE_CACHE_SEC, BiteStore
from app.config import DbSettings
from tests.test_api import LONG, app_client, make_app, parse_sse  # noqa: F401 (app_client: a fixture)
from tests.test_bite_post import TAGGED

ARTICLE = "71c4f934-2456-4bf1-b10b-37ea5b216c3f"
NETWORK = "2e979669-5a43-46cc-b42a-33e9c17649a4"
POST = "ecc53a28-b38f-4e7a-9257-8357a7d04243"
NO_SLUG = "11111111-2222-4333-8444-555555555555"
SOURCES = {ARTICLE: ("Article", "greenpack-opens-second-pune-plant"),
           NETWORK: ("NetworkArticle", "annual-report-for-the-fy-25-26-211ceb11"),
           POST: ("Quick BONC", None),
           NO_SLUG: ("Article", None)}


class SourceDb:
    """Answers the source look-up the way SQL Server would, counting the queries."""

    def __init__(self, fail=False):
        self.queries, self.fail = 0, fail
        self.layouts = {}        # dbo.BiteLayouts: BiteId -> (ImagePosition, KeyPointsPosition[, {card columns}])
        self.layout_queries = 0
        self.layouts_set_up = True

    def connect(self):
        return self

    def cursor(self):
        return self

    def close(self):
        pass

    def execute(self, sql, params):
        if "dbo.BiteLayouts" in sql:              # app/bite_store._LAYOUTS_SQL
            assert "HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'SELECT')" in sql
            assert sql.count("%s") == len(params)
            self.layout_queries += 1
            if self.fail:
                raise OSError("database down")
            assert "SELECT *" in sql and "FOR JSON PATH" in sql   # reads the table before and after db/bite_card.sql
            rows = []
            for b in params:
                if b in self.layouts:
                    image, key_points, *card = self.layouts[b]
                    rows.append({"BiteId": b.upper(), "ImagePosition": image, "KeyPointsPosition": key_points,
                                 **(card[0] if card else {})})
            self.row = (json.dumps(rows) if rows else None,) if self.layouts_set_up else (None,)
            return
        assert "FROM dbo.NetworkArticles" in sql
        self.queries += 1
        if self.fail:
            raise OSError("database down")
        self.row = SOURCES.get(params[0])

    def fetchone(self):
        return self.row

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


def store(db):
    return BiteStore(DbSettings(server="db", database="d", user="u"), connect=db.connect)


@pytest.fixture
def linked():
    app, _ = make_app([TAGGED] * 4)
    db = SourceDb()
    app.extensions["bite"].store = store(db)
    yield app.test_client(), db, app
    app.extensions["bite"].queue.stop()


def test_the_look_up_finds_each_kind_and_keeps_what_it_found():
    db = SourceDb()
    s = store(db)
    assert s.source(ARTICLE) == SOURCES[ARTICLE]
    assert s.source(ARTICLE.upper()) == SOURCES[ARTICLE]       # one query: the id is kept
    assert db.queries == 1
    assert s.source(POST) == ("Quick BONC", None)
    assert s.source("00000000-0000-4000-8000-000000000000") is None
    assert s.source("00000000-0000-4000-8000-000000000000") is None   # not found: asked again
    assert db.queries == 4


def test_a_kept_answer_is_asked_again_after_ten_minutes():
    db, now = SourceDb(), [0.0]
    s = BiteStore(DbSettings(server="db", database="d", user="u"), connect=db.connect, clock=lambda: now[0])
    s.source(ARTICLE)
    now[0] = SOURCE_CACHE_SEC + 1
    s.source(ARTICLE)
    assert db.queries == 2


@pytest.mark.parametrize("source_id, url", [
    (ARTICLE, "https://boncnetwork.com/article/greenpack-opens-second-pune-plant"),
    (NETWORK, "https://boncnetwork.com/article/annual-report-for-the-fy-25-26-211ceb11?source=network"),
    (POST, f"https://boncnetwork.com/post/{POST}"),
])
def test_the_link_sends_the_reader_to_the_page(linked, source_id, url):
    client, _, _ = linked
    r = client.get(f"/v1/bite/source/{source_id}")
    assert r.status_code == 302 and r.headers["Location"] == url


def test_the_site_address_comes_from_settings(linked):
    client, _, app = linked
    app.extensions["bite"].settings.site_url = "https://stage.boncnetwork.com"
    r = client.get(f"/v1/bite/source/{NETWORK}")
    assert r.headers["Location"].startswith("https://stage.boncnetwork.com/article/annual-report")


def test_without_redirect_it_answers_with_the_slug(linked):
    client, _, _ = linked
    r = client.get(f"/v1/bite/source/{NETWORK}?Redirect=false")
    assert r.status_code == 200
    assert r.get_json()["Data"] == {
        "SourcePostId": NETWORK, "SourceType": "NetworkArticle",
        "SourceSlug": "annual-report-for-the-fy-25-26-211ceb11",
        "Url": "https://boncnetwork.com/article/annual-report-for-the-fy-25-26-211ceb11?source=network"}


@pytest.mark.parametrize("source_id, status, code", [
    ("not-a-guid", 400, "invalid_field"),
    ("00000000-0000-4000-8000-000000000000", 404, "source_not_found"),
    (NO_SLUG, 404, "source_not_found"),          # an article without a slug has no page to open
])
def test_a_link_that_cannot_open_says_why(linked, source_id, status, code):
    client, _, _ = linked
    r = client.get(f"/v1/bite/source/{source_id}")
    assert r.status_code == status and r.get_json()["Data"]["code"] == code


def test_the_link_without_a_database(app_client):
    client, _ = app_client
    r = client.get(f"/v1/bite/source/{ARTICLE}")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"


def test_the_link_when_the_database_is_down(linked):
    client, _, app = linked
    app.extensions["bite"].store = store(SourceDb(fail=True))
    r = client.get(f"/v1/bite/source/{ARTICLE}")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "unavailable"


def _draft(client, content_id, source_type="article"):
    r = client.post("/v1/bite/draft", json={"Format": "brief", "Body": LONG, "Wait": True,
                                            "ContentId": content_id, "SourceType": source_type})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["Data"]["BitePost"]


def test_the_draft_carries_the_articles_slug(linked):
    client, _, _ = linked
    post = _draft(client, NETWORK, "network_article")
    assert post["SourceSlug"] == "annual-report-for-the-fy-25-26-211ceb11"
    assert post["SourceType"] == "NetworkArticle"


def test_the_draft_of_a_post_or_from_scratch_has_no_slug(linked):
    client, db, _ = linked
    assert _draft(client, POST, "post")["SourceSlug"] is None
    assert _draft(client, "1042")["SourceSlug"] is None      # not a GUID: made from scratch, no query
    assert db.queries == 1


def test_the_draft_still_comes_back_when_the_look_up_fails(linked):
    client, _, app = linked
    app.extensions["bite"].store = store(SourceDb(fail=True))
    post = _draft(client, ARTICLE)
    assert post["SourceSlug"] is None and post["SourcePostId"] == ARTICLE


def test_the_streams_done_event_carries_the_slug(linked):
    client, _, _ = linked
    r = client.post("/v1/bite/draft", json={"Format": "brief", "Body": LONG, "ContentId": ARTICLE,
                                            "SourceType": "article"})
    job = r.get_json()["Data"]["JobId"]
    events = parse_sse(client.get(f"/v1/bite/draft/{job}/stream").get_data(as_text=True))
    done = [e for e in events if e[1] == "done"][0][2]
    assert done["BitePost"]["SourceSlug"] == "greenpack-opens-second-pune-plant"
