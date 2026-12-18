"""POST /v1/bite/draft/save: the author's final Bite, saved straight into the BONC database."""
import base64
import datetime
import json
import uuid

import pytest
import requests

from app.bite_store import BiteStore, SaveRefused, parse
from app.config import DbSettings
from app.member_auth import AuthUnavailable, InvalidToken, MemberAuth
from tests.test_api import make_app

AUTHOR = "adedd200-b6a3-4d12-86a2-6d383f178865"
ARTICLE = "71c4f934-2456-4bf1-b10b-37ea5b216c3f"
ARTICLE_WRITER = "01e94826-352a-4f6c-993b-43ec8fbd9453"
NETWORK_ARTICLE = "3f0b1c2d-8e4a-4b6f-9c1d-2a7e5f9b0c11"
NETWORK_WRITER = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"


def jwt(user=AUTHOR):
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{part({'alg': 'HS256'})}.{part({'UserRowId': user})}.sig"


# ------------------------------------------------------------------ a stand-in for SQL Server
class FakeDb:
    """Just enough of the tables, answering the statements app/bite_store.py sends."""

    def __init__(self):
        self.bites, self.usages, self.connects, self.dry_runs = [], [], 0, 0
        self.hashtags = {1: {"Name": "bonc", "UsageCount": 7}}
        self.members = {AUTHOR: (True, False)}
        self.articles = {ARTICLE: ARTICLE_WRITER}
        self.network_articles = {NETWORK_ARTICLE: NETWORK_WRITER}
        self.slugs = {ARTICLE: "greenpack-opens-second-pune-plant", NETWORK_ARTICLE: "edge-ai-moves-off-the-cloud"}
        self.widths = {"Title": 150, "Summary": 1000, "KeyPoints": 1000, "Location": 200, "ImageUrl": 1000, "Tagline": 60}
        self.fail_on = None
        self.link_column = False   # the sources' BiteId column (db/bite_source_link.sql) and its grant
        self.links = {}            # source id -> BiteId in that column

    def connect(self):
        return FakeConn(self)


class FakeConn:
    def __init__(self, db):
        self.db = db
        db.connects += 1

    def cursor(self):
        return FakeCursor(self.db)

    def close(self):
        pass


class FakeCursor:
    """Plays the save batch (app/bite_store._SAVE_SQL) in Python, from its parameters."""

    def __init__(self, db):
        self.db, self.rows = db, []

    def execute(self, sql, params=()):
        db = self.db
        if db.fail_on and db.fail_on in sql:
            raise RuntimeError("database down")
        if "INFORMATION_SCHEMA" in sql:
            self.rows = list(db.widths.items())
            return
        if "ROW_NUMBER()" in sql:                          # app/bite_store._LOOKUP_SQL
            assert "b.IsDeleted = 0" in sql and "dbo.BoncUser" in sql
            newest = {}
            for i, b in enumerate(db.bites):
                active, deleted = db.members.get(b["AuthorId"], (False, True))
                if b["SourcePostId"] in params and not b.get("IsDeleted") and active and not deleted:
                    count = newest.get(b["SourcePostId"], (None, 0))[1] + 1
                    newest[b["SourcePostId"]] = (dict(b, CreatedAt=datetime.datetime(2026, 12, 18, 9, 0, i)), count)
            self.rows = [(src, b["BiteId"], b["SourceType"], b["Title"], b["Summary"], b["CreatedAt"], n)
                         for src, (b, n) in newest.items()]
            return
        if "SET IsDeleted = 1" in sql:                     # app/bite_store._DELETE_SQL
            bite_id, member, admin = params
            bite = next((b for b in db.bites if b["BiteId"] == bite_id and not b.get("IsDeleted")), None)
            if bite is None:
                raise RuntimeError("(50003, b'bite_not_found')")
            if bite["AuthorId"] != member and not admin:
                raise RuntimeError("(50004, b'not_the_author')")
            bite["IsDeleted"], bite["DeletedAt"] = True, "now"
            assert "COL_LENGTH(N'dbo.' + @srcTable, N'BiteId')" in sql and "AND BiteId = @b" in sql
            src = bite["SourcePostId"]
            if db.link_column and src and db.links.get(src) == bite_id:
                live = [b["BiteId"] for b in db.bites if b["SourcePostId"] == src and not b.get("IsDeleted")
                        and db.members.get(b["AuthorId"], (False, True)) == (True, False)]
                db.links[src] = live[-1] if live else None
            self.rows = [(1,)]
            return
        assert "DECLARE @bite" in sql and "XACT_ABORT ON" in sql
        n_tags = sql.count("(%s)") if "INSERT INTO @tags" in sql else 0
        bite, author, src, kind = params[:4]
        tags = list(params[4:4 + n_tags])
        cols = ("Title", "Summary", "Tagline", "TaglineStyle", "TaglineX", "TaglineY", "KeyPoints",
                "ImageUrl", "Background", "Font", "Location")
        values = dict(zip(cols, params[4 + n_tags:]))
        active, deleted = db.members.get(author, (False, True))
        if not active or deleted:
            raise RuntimeError("(50001, b'member_not_active')")
        assert "bite_already_saved" in sql
        if any(b["BiteId"] == bite for b in db.bites):
            raise RuntimeError("(50005, b'bite_already_saved')")
        src_type = src_author = src_slug = None
        if src:
            if kind in (None, "Article") and src in db.articles:
                src_type, src_author, src_slug = "Article", db.articles[src], db.slugs.get(src)
            elif kind in (None, "Article") and src in db.network_articles:
                src_type, src_author, src_slug = "NetworkArticle", db.network_articles[src], db.slugs.get(src)
            if src_type is None:
                raise RuntimeError("(50002, b'source_not_found')")
        assert "QUOTENAME(@srcTable) + N' SET BiteId = @b WHERE Id = @s;'" in sql and "HAS_PERMS_BY_NAME" in sql
        linked = bool(src_type) and db.link_column
        if "ROLLBACK TRANSACTION" in sql:
            db.dry_runs += 1
        else:
            if linked:
                db.links[src] = bite
            db.bites.append({"BiteId": bite, "AuthorId": author, **values, "SourcePostId": src,
                             "SourceType": src_type, "SourceAuthorId": src_author, "SourceSlug": src_slug})
            for tag in tags:
                found = [i for i, t in db.hashtags.items() if t["Name"] == tag]
                if found:
                    db.hashtags[min(found)]["UsageCount"] += 1
                else:
                    found = [max(db.hashtags) + 1]
                    db.hashtags[found[0]] = {"Name": tag, "UsageCount": 1}
                db.usages.append((min(found), "bite", bite))
        self.rows = [(datetime.datetime(2026, 12, 15, 8, 0, 0), src_type, src_author, src_slug, int(linked))]

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class FakeBackend:
    def __init__(self, status=200, active=True, roles="Basic"):
        self.status, self.active, self.calls, self.roles = status, active, 0, roles

    def __call__(self, url, params=None, timeout=None, headers=None):
        self.calls += 1
        backend = self

        class R:
            status_code = backend.status

            def json(self):
                return {"Success": True, "Data": {"UserRowId": params["userRowId"].upper(), "IsActive": backend.active,
                                                  "UserRoles": backend.roles,
                                                  "FirstName": "Yashaswi", "LastName": "Jaiswal"}}
        return R()


@pytest.fixture
def saving():
    app, _ = make_app()
    db, backend = FakeDb(), FakeBackend()
    svc = app.extensions["bite"]
    svc.settings.db = DbSettings(server="db", database="RN_BoncNetwork_Staging", user="bite")
    svc.store = BiteStore(svc.settings.db, connect=db.connect)
    svc.members = MemberAuth("https://stage.example", http=backend)
    yield app.test_client(), db, backend
    svc.queue.stop()


BODY = {"Title": "GreenPack opens second Pune plant", "Summary": "GreenPack opened its second plant. #Packaging",
        "Hashtags": ["#BONC", "GreenPack"], "KeyPoints": ["120 jobs", " "], "Background": "Ocean", "Font": "serif",
        "Tagline": "Made in Pune", "TaglineStyle": "sunny", "TaglineX": 0.12345, "TaglineY": -0.6,
        "Location": "Pune", "SourcePostId": ARTICLE.upper(), "SourceType": "Article"}


def test_saves_the_bite_and_its_hashtags_as_the_tokens_member(saving):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["Data"]
    assert r.get_json()["Message"] == "Bite posted."
    bite = db.bites[0]
    assert bite["BiteId"] == data["BiteId"] and bite["AuthorId"] == AUTHOR == data["AuthorId"]
    assert bite["KeyPoints"] == '["120 jobs"]' and bite["Background"] == "ocean"
    assert str(bite["TaglineX"]) == "0.123" and bite["TaglineStyle"] == "sunny"
    assert bite["SourceType"] == "Article" and bite["SourceAuthorId"] == ARTICLE_WRITER and bite["SourcePostId"] == ARTICLE
    assert data["SourceType"] == "Article" and data["SourceSlug"] == "greenpack-opens-second-pune-plant"
    # existing tag counted again, new ones made, #words in the Summary included, all lower case
    names = {t["Name"]: t["UsageCount"] for t in db.hashtags.values()}
    assert names == {"bonc": 8, "greenpack": 1, "packaging": 1}
    assert len(db.usages) == 3 and all(u[1] == "bite" and u[2] == data["BiteId"] for u in db.usages)
    assert data["Hashtags"] == ["bonc", "greenpack", "packaging"] and data["AuthorName"] == "Yashaswi Jaiswal"


@pytest.mark.parametrize("sent", ["NetworkArticle", "network_article", "Article", None])
def test_a_network_article_is_saved_as_one_with_its_slug(saving, sent):
    """Yash, 17 Dec: network articles came back as Article, and with no slug to open them by.
    What is stored comes from the table the source is in, whatever SourceType was sent."""
    c, db, _ = saving
    body = {**BODY, "SourcePostId": NETWORK_ARTICLE, "SourceType": sent}
    r = c.post("/v1/bite/draft/save", json=body, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["Data"]
    assert db.bites[0]["SourceType"] == "NetworkArticle" == data["SourceType"]
    assert data["SourceSlug"] == "edge-ai-moves-off-the-cloud" and data["SourcePostId"] == NETWORK_ARTICLE
    assert data["SourceAuthorId"] == NETWORK_WRITER


def test_a_bite_from_scratch_has_no_source_slug(saving):
    c, _, _ = saving
    body = {k: v for k, v in BODY.items() if k not in ("SourcePostId", "SourceType")}
    r = c.post("/v1/bite/draft/save", json=body, headers={"X-Bonc-Token": jwt()})
    data = r.get_json()["Data"]
    assert r.status_code == 200 and data["SourceType"] is None and data["SourceSlug"] is None


def test_the_author_comes_from_the_token_never_the_body(saving):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "AuthorId": str(uuid.uuid4())}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and db.bites[0]["AuthorId"] == AUTHOR


def test_without_a_valid_sign_in_nothing_is_written(saving):
    c, db, backend = saving
    assert c.post("/v1/bite/draft/save", json=BODY).get_json()["Data"]["code"] == "member_unauthorized"
    assert c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": "not-a-jwt"}).status_code == 401
    backend.status = 401
    assert c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()}).status_code == 401
    backend.status = 500
    assert c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()}).status_code == 503
    assert db.bites == []


def test_backend_rules_and_messages(saving):
    c, db, _ = saving
    cases = [({"Title": ""}, "Title is required."),
             ({"Summary": "x " * 800}, "Summary can be at most 750 characters."),
             ({"KeyPoints": ["a", "b", "c", "d"]}, "A Bite can have at most 3 key points."),
             ({"Background": "pink"}, "Background must be one of: ocean, sunset, forest, royal, teal, night."),
             ({"TaglineX": 2}, "TaglineX must be between -1 and 1."),
             ({"ImageUrl": "data:image/png;base64,xx"}, "ImageUrl must be an uploaded photo path or an https link."),
             ({"SourceType": "Video"}, "SourceType must be Article or Quick BONC.")]
    for change, message in cases:
        r = c.post("/v1/bite/draft/save", json={**BODY, **change}, headers={"X-Bonc-Token": jwt()})
        assert r.status_code == 400 and r.get_json()["Message"] == message, (change, r.get_json())
    r = c.post("/v1/bite/draft/save", json={**BODY, "SourcePostId": str(uuid.uuid4())}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 404 and r.get_json()["Message"] == "The original post or article was not found."
    assert db.bites == []


def test_a_bite_too_long_for_the_column_is_refused_clearly(saving):
    c, db, _ = saving
    db.widths["Summary"] = 750                     # Prod's column
    tamil = "கோயம்புத்தூரில் எங்கள் இரண்டாவது நெசவு ஆலை " * 20
    r = c.post("/v1/bite/draft/save", json={**BODY, "Summary": tamil.strip()}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 400 and r.get_json()["Data"]["code"] == "too_long_for_database"
    assert db.bites == []


def test_a_failed_write_saves_nothing(saving):
    c, db, _ = saving
    db.fail_on = "INSERT INTO dbo.HashtagUsages"
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_unavailable"
    assert db.bites == [] and "database down" not in r.get_data(as_text=True)


def test_one_connection_is_kept_and_a_dead_one_is_replaced(saving):
    c, db, _ = saving
    for _ in range(3):
        assert c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.connects == 1 and len(db.bites) == 3
    store = c.application.extensions["bite"].store
    kept = store._conn

    class Dead:
        def cursor(self):
            raise RuntimeError("DBPROCESS is dead")

        def close(self):
            pass
    store._conn = Dead()
    assert c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.connects == 2 and len(db.bites) == 4 and store._conn is not kept


def test_dry_run_keeps_nothing():
    db = FakeDb()
    store = BiteStore(DbSettings(server="db", database="x", user="u"), connect=db.connect)
    saved = store.save(AUTHOR, parse(BODY), dry_run=True)
    assert saved["SourceAuthorId"] == ARTICLE_WRITER and db.bites == [] and db.dry_runs == 1


def test_an_inactive_member_cannot_save(saving):
    c, db, backend = saving
    db.members[AUTHOR] = (False, False)
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 403 and db.bites == []


def test_off_until_configured():
    app, _ = make_app()
    c = app.test_client()
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"
    app.extensions["bite"].queue.stop()


def test_sign_in_check_is_cached_and_must_name_the_same_member():
    backend = FakeBackend()
    auth = MemberAuth("https://stage.example", http=backend)
    assert auth.member("Bearer " + jwt())["UserRowId"] == AUTHOR
    auth.member(jwt())
    assert backend.calls == 1

    class Other(FakeBackend):
        def __call__(self, url, params=None, **kw):
            r = super().__call__(url, params={"userRowId": str(uuid.uuid4())}, **kw)
            return r
    with pytest.raises(AuthUnavailable):
        MemberAuth("https://x", http=Other()).member(jwt())
    with pytest.raises(InvalidToken):
        MemberAuth("https://x", http=FakeBackend(active=False)).member(jwt())

    def down(*a, **k):
        raise requests.ConnectionError()
    with pytest.raises(AuthUnavailable):
        MemberAuth("https://x", http=down).member(jwt())


def test_parse_reads_hashtags_from_hindi_summary():
    row = parse({"Title": "t", "Summary": "मसाले का सफ़र #मसाले #FSSAI"})
    assert row.hashtags == ["मसाले", "fssai"]


def test_tagline_style_is_kept_only_with_a_tagline():
    row = parse({"Title": "t", "Summary": "s", "TaglineStyle": "dark", "TaglineX": 0.5})
    assert row.tagline_style is None and row.tagline_x is None
    with pytest.raises(SaveRefused):
        parse({"Title": "t" * 151, "Summary": "s"})


# ------------------------------------------------------------------ DELETE /v1/bite/draft/save/<biteId>
def _saved(c):
    return c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()}).get_json()["Data"]["BiteId"]


def test_the_author_deletes_their_bite_the_backend_way(saving):
    c, db, _ = saving
    bite_id = _saved(c)
    r = c.delete(f"/v1/bite/draft/save/{bite_id.upper()}", headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and r.get_json()["Message"] == "Bite deleted."
    assert db.bites[0]["IsDeleted"] is True and db.bites[0]["DeletedAt"]   # hidden, not removed
    assert len(db.usages) == 3                                             # hashtag links stay
    again = c.delete(f"/v1/bite/draft/save/{bite_id}", headers={"X-Bonc-Token": jwt()})
    assert again.status_code == 404 and again.get_json()["Message"] == "Bite not found."


def test_only_the_author_or_an_admin_may_delete(saving):
    c, db, backend = saving
    bite_id = _saved(c)
    other = jwt(str(uuid.uuid4()))
    r = c.delete(f"/v1/bite/draft/save/{bite_id}", headers={"X-Bonc-Token": other})
    assert r.status_code == 403 and r.get_json()["Message"] == "Only the author can delete this Bite."
    assert not db.bites[0].get("IsDeleted")
    backend.roles = "Basic, SuperAdmin"
    c.application.extensions["bite"].members._ok.clear()       # roles are read at the next check
    assert c.delete(f"/v1/bite/draft/save/{bite_id}", headers={"X-Bonc-Token": other}).status_code == 200
    assert db.bites[0]["IsDeleted"] is True


def test_delete_needs_a_sign_in_and_a_real_id(saving):
    c, db, _ = saving
    bite_id = _saved(c)
    assert c.delete(f"/v1/bite/draft/save/{bite_id}").status_code == 401
    assert c.delete("/v1/bite/draft/save/not-a-guid", headers={"X-Bonc-Token": jwt()}).status_code == 404
    r = c.delete(f"/v1/bite/draft/save/{uuid.uuid4()}", headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 404 and r.get_json()["Data"]["code"] == "bite_not_found"
    assert not db.bites[0].get("IsDeleted")


# ------------------------------------------------------------------ the source row's BiteId
def test_the_source_row_carries_its_newest_bite(saving):
    """Articles/NetworkArticles/Posts/GroupPosts.BiteId, so a feed knows without a lookup."""
    c, db, _ = saving
    db.link_column = True
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    first = r.get_json()["Data"]
    assert first["SourceLinked"] is True and db.links == {ARTICLE: first["BiteId"]}
    second = c.post("/v1/bite/draft/save", json={**BODY, "Title": "Again"},
                    headers={"X-Bonc-Token": jwt()}).get_json()["Data"]["BiteId"]
    assert db.links[ARTICLE] == second                        # the newest Bite wins
    network = c.post("/v1/bite/draft/save", json={**BODY, "SourcePostId": NETWORK_ARTICLE},
                     headers={"X-Bonc-Token": jwt()}).get_json()["Data"]
    assert network["SourceLinked"] is True and db.links[NETWORK_ARTICLE] == network["BiteId"]


def test_deleting_moves_the_source_to_its_next_bite_then_clears_it(saving):
    c, db, _ = saving
    db.link_column = True
    first = _saved(c)
    second = _saved(c)
    assert c.delete(f"/v1/bite/draft/save/{first}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.links[ARTICLE] == second                        # an older Bite's delete changes nothing
    assert c.delete(f"/v1/bite/draft/save/{second}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.links[ARTICLE] is None                          # none left: back to "Make a Bite"


def test_saving_works_the_same_before_the_column_exists(saving):
    """The service may be deployed before db/bite_source_link.sql is run."""
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and r.get_json()["Data"]["SourceLinked"] is False and db.links == {}
    bite_id = r.get_json()["Data"]["BiteId"]
    assert c.delete(f"/v1/bite/draft/save/{bite_id}", headers={"X-Bonc-Token": jwt()}).status_code == 200


def test_no_source_and_dry_runs_link_nothing(saving):
    c, db, _ = saving
    db.link_column = True
    body = {k: v for k, v in BODY.items() if k not in ("SourcePostId", "SourceType")}
    r = c.post("/v1/bite/draft/save", json=body, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and r.get_json()["Data"]["SourceLinked"] is False
    store = BiteStore(DbSettings(server="db", database="x", user="u"), connect=db.connect)
    assert store.save(AUTHOR, parse(BODY), dry_run=True)["SourceLinked"] is True and db.links == {}


# ------------------------------------------------------------------ POST/GET /v1/bite/lookup
def _save(c, source, title="A Bite"):
    r = c.post("/v1/bite/draft/save", json={**BODY, "Title": title, "SourcePostId": source},
               headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["Data"]["BiteId"]


def test_lookup_gives_each_posts_newest_bite_and_read_time(saving):
    """For "View BONC Bite · 25s read" instead of "Make a Bite" on a feed card."""
    c, _, _ = saving
    _save(c, ARTICLE, "First")
    newest = _save(c, ARTICLE, "Second")
    network = _save(c, NETWORK_ARTICLE)
    nothing = str(uuid.uuid4())
    r = c.post("/v1/bite/lookup", json={"SourcePostIds": [ARTICLE.upper(), NETWORK_ARTICLE, nothing, ARTICLE]})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["Message"] == "2 of 3 have a Bite."
    found = {b["SourcePostId"]: b for b in r.get_json()["Data"]["Bites"]}
    assert set(found) == {ARTICLE, NETWORK_ARTICLE}
    assert found[ARTICLE]["BiteId"] == newest and found[ARTICLE]["BitesCount"] == 2
    assert found[ARTICLE]["Title"] == "Second" and found[ARTICLE]["SourceType"] == "Article"
    assert found[NETWORK_ARTICLE]["BiteId"] == network and found[NETWORK_ARTICLE]["SourceType"] == "NetworkArticle"
    assert found[ARTICLE]["ReadTimeSec"] >= 5 and found[ARTICLE]["ReadTimeSec"] % 5 == 0
    assert "Summary" not in found[ARTICLE]


def test_lookup_by_get_for_one_card(saving):
    c, _, _ = saving
    bite = _save(c, NETWORK_ARTICLE)
    r = c.get(f"/v1/bite/lookup?sourcePostIds={NETWORK_ARTICLE.upper()}")
    assert r.status_code == 200 and [b["BiteId"] for b in r.get_json()["Data"]["Bites"]] == [bite]


def test_lookup_leaves_out_deleted_bites_and_inactive_authors(saving):
    c, db, _ = saving
    bite = _save(c, ARTICLE)
    assert c.delete(f"/v1/bite/draft/save/{bite}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert c.post("/v1/bite/lookup", json={"SourcePostIds": [ARTICLE]}).get_json()["Data"]["Bites"] == []
    _save(c, NETWORK_ARTICLE)
    db.members[AUTHOR] = (False, False)
    assert c.post("/v1/bite/lookup", json={"SourcePostIds": [NETWORK_ARTICLE]}).get_json()["Data"]["Bites"] == []


@pytest.mark.parametrize("body, expected", [
    ({"SourcePostIds": []}, "send at least one id"),
    ({"SourcePostIds": "abc"}, "must be a list"),
    ({"SourcePostIds": ["not-a-guid"]}, "not a post or article id"),
    ({"SourcePostIds": [str(uuid.uuid4()) for _ in range(51)]}, "at most 50 ids"),
])
def test_lookup_refuses_bad_ids(saving, body, expected):
    c, _, _ = saving
    r = c.post("/v1/bite/lookup", json=body)
    assert r.status_code == 400 and expected in r.get_json()["Message"]
    assert r.get_json()["Data"]["code"] == "invalid_field"


# ------------------------------------------------------------------ the BiteId reserved at creation
def test_the_bite_is_saved_under_the_id_the_create_call_gave(saving):
    """Yash, 18 Dec: the create call returns the BiteId, so GET /api/bites/{BiteId} works as soon
    as the Bite is posted."""
    c, db, _ = saving
    made = c.post("/v1/bite/draft", json={"Format": "brief", "Body": "GreenPack opened its second plant "
                                          "in Chakan, Pune, in March 2026. " * 30, "ContentId": ARTICLE,
                                          "Wait": True}).get_json()["Data"]
    post = made["BitePost"]
    assert post["BiteId"] == made["BiteId"]
    r = c.post("/v1/bite/draft/save", json=post, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["Data"]["BiteId"] == made["BiteId"] == db.bites[0]["BiteId"]


def test_saving_the_same_bite_id_twice_is_refused_not_duplicated(saving):
    c, db, _ = saving
    bite_id = str(uuid.uuid4())
    first = c.post("/v1/bite/draft/save", json={**BODY, "BiteId": bite_id}, headers={"X-Bonc-Token": jwt()})
    assert first.status_code == 200 and first.get_json()["Data"]["BiteId"] == bite_id
    again = c.post("/v1/bite/draft/save", json={**BODY, "BiteId": bite_id.upper()}, headers={"X-Bonc-Token": jwt()})
    assert again.status_code == 409
    assert again.get_json()["Data"]["code"] == "bite_already_saved"
    assert again.get_json()["Message"] == "This Bite has already been posted." and len(db.bites) == 1


def test_a_save_without_bite_id_gets_a_new_one(saving):
    c, _, _ = saving
    r = c.post("/v1/bite/draft/save", json=BODY, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and uuid.UUID(r.get_json()["Data"]["BiteId"])
    bad = c.post("/v1/bite/draft/save", json={**BODY, "BiteId": "abc"}, headers={"X-Bonc-Token": jwt()})
    assert bad.status_code == 400 and bad.get_json()["Message"] == "BiteId must be a GUID."


def test_a_key_clash_at_the_same_moment_is_the_same_refusal():
    from app.bite_store import BiteStore, SaveRefused as Refused

    class Cur:
        def execute(self, sql, params=()):
            raise RuntimeError("(2627, b\"Violation of PRIMARY KEY constraint 'PK_Bites'.\")")

    class Conn:
        def cursor(self):
            return Cur()

    store = BiteStore(DbSettings(server="db", database="d", user="u"), connect=Conn)
    with pytest.raises(Refused) as e:
        store._run("INSERT", ())
    assert e.value.status == 409 and e.value.code == "bite_already_saved"
