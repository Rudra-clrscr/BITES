"""POST /v1/bite/draft/save: the author's final Bite, saved straight into the BONC database."""
import base64
import datetime
import json
import uuid

import pytest
import requests

from app.bite_slug import bite_slug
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


def _flag(bite_id):
    """An article's Bites as the service writes it."""
    return '{"BiteId":"' + bite_id.lower() + '"}'


def _named(text):
    """The BiteId a Bites value names (JSON, or a bare id from before 18 Dec's JSON form), or None."""
    if text is None:
        return None
    try:
        return str(uuid.UUID(json.loads(text)["BiteId"]))
    except (ValueError, KeyError, TypeError):
        pass
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None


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
        self.flag_columns = True   # an article's old IsBite / Bites, which the backend's feed sends
        self.flags = {}            # article id -> (IsBite, Bites)
        self.can_mention = True    # the login's rights for BiteGlanceMentions / Notifications
        self.mentions = []         # (BiteId, member) rows of BiteGlanceMentions
        self.bell = []             # TagMention rows of Notifications
        self.can_layout = True     # dbo.BiteLayouts made and granted (db/bite_layout.sql)
        self.layouts = {}          # BiteId -> (ImagePosition, KeyPointsPosition[, Style, Tag, CalloutLabel, CalloutText, Blocks])
        self.card_columns = True   # the card's columns (db/bite_card.sql)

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
                if db.flag_columns and _named(db.flags.get(src, (0, None))[1]) == bite_id.lower():
                    db.flags[src] = (1, _flag(db.links[src])) if db.links[src] else (0, None)
            self.rows = [(1,)]
            return
        assert "DECLARE @bite" in sql and "XACT_ABORT ON" in sql
        tags_line = next((l for l in sql.splitlines() if l.startswith("INSERT INTO @tags")), "")
        mentions_line = next((l for l in sql.splitlines() if l.startswith("INSERT INTO @mentioned")), "")
        n_tags, n_mentions = tags_line.count("(%s)"), mentions_line.count("(%s)")
        bite, author, src, kind = params[:4]
        tags = list(params[4:4 + n_tags])
        mentioned = list(params[4 + n_tags:4 + n_tags + n_mentions])
        params = params[:4 + n_tags] + params[4 + n_tags + n_mentions:]
        cols = ("Title", "Summary", "Tagline", "TaglineStyle", "TaglineX", "TaglineY", "KeyPoints",
                "ImageUrl", "Background", "Font", "Location")
        values = dict(zip(cols, params[4 + n_tags:]))
        layout = tuple(params[4 + n_tags + len(cols):])
        assert len(layout) in (0, 7) and ("INSERT INTO dbo.BiteLayouts" in sql) == bool(layout)
        if layout:   # sent as @layKp first, then the INSERT's own: Image, then the card's five
            assert "IF @layCard = 0 AND @layKp = N'middle' SET @layKp = N'start';" in sql
            kp = "start" if layout[0] == "middle" and not db.card_columns else layout[0]
            layout = (layout[1], kp, *layout[2:])
        if layout:
            assert "HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'INSERT') = 1" in sql
            assert "COL_LENGTH(N'dbo.BiteLayouts', N'Style')" in sql and "sp_executesql @lay" in sql
        laid_out = 0 if not (layout and db.can_layout) else 2 if db.card_columns else 1
        if laid_out == 1:
            layout = layout[:2]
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
        assert "JSON_VALUE(Bites, ''$.BiteId'')" in sql and "N'{\"BiteId\":\"'" in sql and "N'IsBite'" in sql
        assert "ELSE IsBite" not in sql   # the login may not read IsBite (only write it)
        linked = bool(src_type) and db.link_column
        if "ROLLBACK TRANSACTION" in sql:
            db.dry_runs += 1
        else:
            if linked:
                db.links[src] = bite
                old = db.flags.get(src, (0, None))[1]
                if db.flag_columns and src_type in ("Article", "NetworkArticle") and (old is None or _named(old)):
                    db.flags[src] = (1, _flag(bite))
            if laid_out:
                db.layouts[bite] = layout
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
        notified = 0
        if mentioned:
            assert "N'TagMention'" in sql and "INSERT INTO dbo.BiteGlanceMentions" in sql
            if db.can_mention:
                real = [m for m in mentioned if m != author and db.members.get(m, (False, True)) == (True, False)]
                notified = len(real)
                if "ROLLBACK TRANSACTION" not in sql:
                    db.mentions += [(bite, m) for m in real]
                    db.bell += [{"Recipient": m, "Type": "TagMention", "Actor": author, "EntityId": bite,
                                 "Body": values["Title"]} for m in real]
        self.rows = [(datetime.datetime(2026, 12, 15, 8, 0, 0), src_type, src_author, src_slug, int(linked), notified,
                      laid_out)]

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
    # The page address, from the Title as posted: the Bite page finds it by its last 8 characters.
    assert data["BiteSlug"] == bite_slug(BODY["Title"], data["BiteId"]) and data["BiteSlug"].endswith(data["BiteId"][:8])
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
             ({"Background": "pink"}, "Background must be one of: creative, classic, editorial, midnight, ocean, sunset, forest, royal, teal, night."),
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


MEMBER_B = "5a1d2c3b-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
MEMBER_GONE = "6b2e3d4c-5f60-4b7c-9d8e-0f1a2b3c4d5e"


def test_mentions_are_recorded_and_notified_the_backends_way(saving):
    """23 Dec: MentionUserIds get BiteGlanceMentions rows and a TagMention bell row each - not
    the author, not a member who is not active, each once."""
    c, db, _ = saving
    db.members[MEMBER_B] = (True, False)
    db.members[MEMBER_GONE] = (False, False)
    r = c.post("/v1/bite/draft/save", json={**BODY, "MentionUserIds": [MEMBER_B.upper(), MEMBER_B, AUTHOR, MEMBER_GONE]},
               headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["Data"]
    assert data["MentionsNotified"] == 1 and r.get_json()["Message"] == "Bite posted."
    assert db.mentions == [(data["BiteId"], MEMBER_B)]
    assert db.bell == [{"Recipient": MEMBER_B, "Type": "TagMention", "Actor": AUTHOR, "EntityId": data["BiteId"],
                        "Body": BODY["Title"]}]


def test_mentions_wait_for_the_grants_and_never_block_a_save(saving):
    c, db, _ = saving
    db.members[MEMBER_B] = (True, False)
    db.can_mention = False
    r = c.post("/v1/bite/draft/save", json={**BODY, "MentionUserIds": [MEMBER_B]}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and r.get_json()["Data"]["MentionsNotified"] == 0 and db.bell == []


@pytest.mark.parametrize("mentions, expected", [
    ("abc", "must be a list of member ids"),
    (["not-a-guid"], "MentionUserIds must be a GUID"),
    ([str(uuid.uuid4()) for _ in range(21)], "At most 20 mentions"),
])
def test_bad_mentions_are_refused(saving, mentions, expected):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "MentionUserIds": mentions}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 400 and expected in r.get_json()["Message"] and db.bites == []


def test_mentions_by_name_only_are_explained(saving):
    c, _, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "Mentions": ["@asha"]}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200 and "send MentionUserIds" in r.get_json()["Message"]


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


def test_the_feeds_isbite_and_bites_follow_the_newest_bite(saving):
    """The backend's feed sends each article's IsBite / Bites: the site reads "View BONC Bite"
    and the BiteId from them, with no backend change."""
    c, db, _ = saving
    db.link_column = True
    first = c.post("/v1/bite/draft/save", json={**BODY, "SourcePostId": ARTICLE.upper()},
                   headers={"X-Bonc-Token": jwt()}).get_json()["Data"]["BiteId"]
    assert db.flags[ARTICLE] == (1, _flag(first))
    second = _saved(c)
    assert db.flags[ARTICLE] == (1, _flag(second))
    network = c.post("/v1/bite/draft/save", json={**BODY, "SourcePostId": NETWORK_ARTICLE},
                     headers={"X-Bonc-Token": jwt()}).get_json()["Data"]["BiteId"]
    assert db.flags[NETWORK_ARTICLE] == (1, _flag(network))
    assert c.delete(f"/v1/bite/draft/save/{second}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.flags[ARTICLE] == (1, _flag(first))           # back to the older Bite
    assert c.delete(f"/v1/bite/draft/save/{first}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.flags[ARTICLE] == (0, None)                   # none left: "Make a Bite"


def test_an_old_generated_bite_in_bites_is_left_alone(saving):
    """The old feature kept its generated Bite in Bites as JSON: never overwritten or cleared."""
    c, db, _ = saving
    db.link_column = True
    old = (1, '{"Headline": "Why mid-size IT firms in India are moving"}')
    db.flags[ARTICLE] = old
    bite = _saved(c)
    assert db.links[ARTICLE] == bite and db.flags[ARTICLE] == old
    assert c.delete(f"/v1/bite/draft/save/{bite}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.links[ARTICLE] is None and db.flags[ARTICLE] == old


def test_a_bare_id_from_before_the_json_form_is_still_ours(saving):
    """18 Dec's first form was the bare id: the next save or delete replaces it with the JSON."""
    c, db, _ = saving
    db.link_column = True
    first = _saved(c)
    db.flags[ARTICLE] = (1, first)                           # as written before the JSON form
    second = _saved(c)
    assert db.flags[ARTICLE] == (1, _flag(second))
    db.flags[ARTICLE] = (1, second)
    assert c.delete(f"/v1/bite/draft/save/{second}", headers={"X-Bonc-Token": jwt()}).status_code == 200
    assert db.flags[ARTICLE] == (1, _flag(first))


def test_the_lookup_endpoint_is_gone(saving):
    """Removed on 18 Dec: the site reads IsBite / Bites from the feed instead."""
    c, _, _ = saving
    assert c.post("/v1/bite/lookup", json={"SourcePostIds": [ARTICLE]}).status_code == 404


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


@pytest.mark.parametrize("theme", ["creative", "Classic", "EDITORIAL", "midnight", "teal"])
def test_the_app_themes_are_saved_and_returned_as_sent(saving, theme):
    c, db, _ = saving
    r = c.post("/v1/bite/draft/save", json={**BODY, "Background": theme}, headers={"X-Bonc-Token": jwt()})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["Data"]["Background"] == theme.lower() and db.bites[-1]["Background"] == theme.lower()
