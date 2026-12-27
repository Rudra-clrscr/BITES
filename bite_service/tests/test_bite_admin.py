"""The Bites admin module: share (members), statistics, lists and remove (admins), the
admin sign-in and the /admin page. A fake database answers each batch the way
SQL Server would, from tables kept in Python."""
from datetime import datetime, timedelta

import pytest

from app.bite_admin import SNAPSHOT_SEC, BiteAdmin
from app.bite_store import BiteStore
from app.config import DbSettings
from app.member_auth import AuthUnavailable, InvalidToken, MemberAuth
from tests.test_api import make_app

NOW = datetime(2026, 12, 25, 12, 0, 0)
ADMIN = "aaaaaaaa-0000-4000-8000-000000000001"
ASHA = "bbbbbbbb-0000-4000-8000-000000000002"      # writes a lot
RAVI = "cccccccc-0000-4000-8000-000000000003"      # posts dubious Bites
MEERA = "dddddddd-0000-4000-8000-000000000004"     # a reader who shares
USERS = {ADMIN: ("Admin", "One"), ASHA: ("Asha", "Rao"), RAVI: ("Ravi", "Kumar"), MEERA: ("Meera", "Iyer")}
TOKENS = {"admin-token": {"UserRowId": ADMIN, "Name": "Admin One", "Admin": True},
          "meera-token": {"UserRowId": MEERA, "Name": "Meera Iyer", "Admin": False},
          "ravi-token": {"UserRowId": RAVI, "Name": "Ravi Kumar", "Admin": False}}
EN = "The company opened its second plant in Pune and will hire three hundred people this year."
HI = "कंपनी ने पुणे में अपना दूसरा संयंत्र खोला है और इस साल तीन सौ लोगों को नौकरी देगी।"


def bid(n: int) -> str:
    return f"{n:08x}-1111-4111-8111-111111111111"


class AdminDb:
    """dbo.Bites, BoncUser, BiteRemovals, BiteShares and the activity tables, answering the admin
    module's batches. `set_up=False`: db/bite_admin.sql has not run."""

    def __init__(self, set_up=True):
        self.set_up = set_up
        self.queries = 0
        self.bites, self.removals, self.shares = {}, {}, []
        self.places = {}        # the place on a member's profile (BoncUser.Location / CountryCode)
        self.reactions, self.comments, self.views = [], [], []

    def add(self, n, author, title, *, days_ago=1, text=EN, location=None, views=0, likes=0, saves=0,
            comments=0, reposts=0, deleted=False):
        self.bites[bid(n)] = dict(author=author, title=title, summary=text, location=location, views=views,
                                  likes=likes, saves=saves, comments=comments, reposts=reposts, deleted=deleted,
                                  created=NOW - timedelta(days=days_ago), deleted_at=None, source="Article")
        return bid(n)

    # the DB-API the store uses
    def connect(self):
        return self

    def cursor(self):
        return self

    def close(self):
        pass

    def fetchone(self):
        return self.result[0] if self.result else None

    def fetchall(self):
        return self.result

    def _name(self, uid):
        first, last = USERS.get(uid, (None, None))
        return f"{first} {last}" if first else None

    def execute(self, sql, params):
        self.queries += 1
        if "THROW 50010, 'admin_not_set_up'" in sql and not self.set_up:
            raise Exception("(50010, b'admin_not_set_up')")
        p = params or ()
        if "LEFT JOIN dbo.BiteRemovals rm ON" in sql:
            self.result = []
            for i, b in self.bites.items():
                self.result.append((i.upper(), b["author"].upper(), self._name(b["author"]), b["title"], b["location"],
                                    b["source"], b["views"], b["likes"], b["saves"], b["comments"], b["reposts"],
                                    int(b["deleted"]), b["created"], b["deleted_at"],
                                    sum(1 for s in self.shares if s["bite"] == i), int(i in self.removals),
                                    self.places.get(b["author"])))
        elif "LEFT(Summary, 400)" in sql:
            self.result = [(i, b["title"], b["summary"]) for i, b in self.bites.items() if b["created"] >= p[0]]
        elif "DECLARE @since" in sql:
            acts = {}
            for bite, kind, at in self.reactions:
                if at >= p[0]:
                    acts.setdefault(bite, [0] * 6)[kind - 1] += 1
            for c in self.comments:
                if c["created"] >= p[0] and not c["deleted"]:
                    acts.setdefault(c["bite"], [0] * 6)[3] += 1
            for bite, _user, at in self.views:
                if at >= p[0]:
                    acts.setdefault(bite, [0] * 6)[4] += 1
            for s in self.shares:
                if s["created"] >= p[0]:
                    acts.setdefault(s["bite"], [0] * 6)[5] += 1
            self.result = [(i, *v) for i, v in acts.items()]
        elif "b.Summary, b.Tagline" in sql:
            b = self.bites.get(p[0])
            self.result = [] if b is None else [(p[0], b["author"], self._name(b["author"]), b["title"], b["summary"],
                                                 None, '["Second plant"]', None, "ocean", "serif", b["location"], None,
                                                 b["source"], b["views"], b["likes"], b["saves"], b["comments"],
                                                 b["reposts"], int(b["deleted"]), b["created"], b["deleted_at"],
                                                 self.places.get(b["author"]))]
        elif "SELECT rm.RemovedBy" in sql:
            r = self.removals.get(p[0])
            self.result = [(r["by"], self._name(r["by"]), r["reason"], r["note"], r["at"])] if r else []
        elif "SELECT Channel, COUNT(*)" in sql:
            counts = {}
            for s in self.shares:
                if s["bite"] == p[0]:
                    counts[s["channel"]] = counts.get(s["channel"], 0) + 1
            self.result = sorted(counts.items(), key=lambda kv: -kv[1])
        elif "TOP 50 c.CommentId" in sql:
            self.result = [(c["id"], c["user"], self._name(c["user"]), c["text"], c["created"], int(c["deleted"]))
                           for c in self.comments if c["bite"] == p[0]]
        elif "INSERT INTO dbo.BiteShares" in sql:
            bite, who, channel = p
            b = self.bites.get(bite)
            if b is None or b["deleted"]:
                raise Exception("(50003, b'bite_not_found')")
            new = not any(s["bite"] == bite and s["user"] == who and s["channel"] == channel
                          and s["created"].date() == NOW.date() for s in self.shares)
            if new:
                self.shares.append(dict(bite=bite, user=who, channel=channel, created=NOW))
            self.result = [(int(new), sum(1 for s in self.shares if s["bite"] == bite))]
        elif "SET IsDeleted = 1" in sql:
            bite, member, admin = p
            b = self.bites.get(bite)
            if b is None or b["deleted"]:
                raise Exception("(50003, b'bite_not_found')")
            if b["author"] != member and not admin:
                raise Exception("(50004, b'not_the_author')")
            b["deleted"], b["deleted_at"] = True, NOW
            self.result = [(1,)]
        elif "INSERT INTO dbo.BiteRemovals" in sql:
            bite, admin, reason, note = p
            new = bite not in self.removals
            if new:
                self.removals[bite] = dict(by=admin, reason=reason, note=note, at=NOW)
            self.result = [(int(new),)]
        else:
            raise AssertionError("unexpected batch: " + sql[:200])

class Members:
    """The sign-in check: tokens -> members, and the backend's login."""

    def member(self, token):
        token = (token or "").removeprefix("Bearer ").strip()
        if token not in TOKENS:
            raise InvalidToken("the BONC sign-in token is not valid or has expired: sign in again")
        return TOKENS[token]

    def login(self, email, password):
        if password != "right":
            raise InvalidToken("Invalid email or password.")
        return {"AuthToken": {"admin@bonc": "admin-token", "meera@bonc": "meera-token"}[email], "ExpiresAt": None}


def sample_db(**kw) -> AdminDb:
    db = AdminDb(**kw)
    db.add(1, ASHA, "Greenpack opens second plant", days_ago=1, location="Pune, Maharashtra", views=40, likes=9,
           reposts=1)
    db.add(2, ASHA, "Monsoon session begins", days_ago=3, location="pune,  maharashtra", views=10, likes=2)
    db.add(3, ASHA, "कंपनी का नया संयंत्र", days_ago=5, text=HI, location="Indore, Madhya Pradesh", views=25, likes=4)
    db.add(4, RAVI, "Miracle cure sold online", days_ago=2, views=90, likes=1)
    db.add(5, RAVI, "Another miracle cure", days_ago=40, views=5)
    db.add(6, MEERA, "Old note", days_ago=200, views=3, deleted=True)
    db.shares.append(dict(bite=bid(2), user=MEERA, channel="whatsapp", created=NOW - timedelta(hours=2)))
    db.shares.append(dict(bite=bid(2), user=RAVI, channel="linkedin", created=NOW - timedelta(hours=3)))
    db.reactions += [(bid(3), 1, NOW - timedelta(hours=1))] * 5 + [(bid(1), 1, NOW - timedelta(days=20))] * 9
    db.views += [(bid(4), MEERA, NOW - timedelta(hours=5))]
    db.comments.append(dict(id="c1", bite=bid(4), user=MEERA, text="This is false", created=NOW - timedelta(hours=4),
                            deleted=False))
    return db


@pytest.fixture
def admin_app():
    app, _ = make_app()
    db = sample_db()
    attach(app, db)
    yield app.test_client(), db, app
    app.extensions["bite"].queue.stop()


def attach(app, db, clock=None):
    svc = app.extensions["bite"]
    settings = DbSettings(server="db", database="d", user="u")
    svc.settings.db = settings
    svc.store = BiteStore(settings, connect=db.connect)
    svc.admin = BiteAdmin(settings, connect=db.connect, now=lambda: NOW, clock=clock)
    svc.members = Members()


def get(c, url, token="admin-token"):
    return c.get(url, headers={"X-Bonc-Token": token} if token else {})


def post(c, url, body=None, token="admin-token"):
    return c.post(url, json=body if body is not None else {}, headers={"X-Bonc-Token": token} if token else {})


# ------------------------------------------------------------------ members: share
def test_a_share_counts_once_a_day_per_channel(admin_app):
    c, db, _ = admin_app
    first = post(c, f"/v1/bite/{bid(1)}/share", {"Channel": "WhatsApp"}, token="meera-token").get_json()["Data"]
    assert first == {"BiteId": bid(1), "Channel": "whatsapp", "Counted": True, "Shares": 1}
    again = post(c, f"/v1/bite/{bid(1)}/share", {"Channel": "whatsapp"}, token="meera-token").get_json()
    assert again["Data"]["Counted"] is False and again["Data"]["Shares"] == 1
    other = post(c, f"/v1/bite/{bid(1)}/share", {"Channel": "copy_link"}, token="meera-token").get_json()["Data"]
    assert other["Shares"] == 2
    assert post(c, f"/v1/bite/{bid(1)}/share", token="meera-token").get_json()["Data"]["Channel"] == "other"
    bad = post(c, f"/v1/bite/{bid(1)}/share", {"Channel": "pigeon"}, token="meera-token")
    assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "Channel"


# ------------------------------------------------------------------ admins only
@pytest.mark.parametrize("url", ["/v1/bite/admin/stats", "/v1/bite/admin/bites", f"/v1/bite/admin/bites/{bid(1)}",
                                 "/v1/bite/admin/authors", "/v1/bite/admin/offenders",
                                 "/v1/bite/admin/me"])
def test_only_an_admin_may_read(admin_app, url):
    c, _, _ = admin_app
    assert get(c, url, token=None).status_code == 401
    member = get(c, url, token="meera-token")
    assert member.status_code == 403 and member.get_json()["Data"]["code"] == "not_admin"
    assert get(c, url).status_code == 200


def test_only_an_admin_may_remove(admin_app):
    c, db, _ = admin_app
    assert post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {"Reason": "spam"}, token="meera-token").status_code == 403
    assert not db.bites[bid(4)]["deleted"] and not db.removals


@pytest.mark.parametrize("url", [f"/v1/bite/{bid(5)}/flag", f"/v1/bite/admin/bites/{bid(4)}/dismiss",
                                 "/v1/bite/admin/flags"])
def test_flagging_is_gone(admin_app, url):
    c, _, _ = admin_app
    r = post(c, url, {"Reason": "spam"}) if "flags" not in url else get(c, url)
    assert r.status_code in (404, 405)


def test_the_admin_endpoints_work_with_a_service_token_set():
    app, _ = make_app(token="s3cret")
    attach(app, sample_db())
    c = app.test_client()
    assert get(c, "/v1/bite/admin/stats").status_code == 200          # X-Bonc-Token, no service token
    assert post(c, f"/v1/bite/{bid(5)}/share", {"Channel": "x"}, token="meera-token").status_code == 200
    app.extensions["bite"].queue.stop()


def test_before_the_sql_script_runs_it_says_so():
    app, _ = make_app()
    attach(app, sample_db(set_up=False))
    c = app.test_client()
    r = get(c, "/v1/bite/admin/stats")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "admin_not_set_up"
    assert "db/bite_admin.sql" in r.get_json()["Message"]
    assert post(c, f"/v1/bite/{bid(5)}/share", {"Channel": "x"}, token="meera-token").status_code == 503
    app.extensions["bite"].queue.stop()


def test_without_a_database_the_module_is_off():
    app, _ = make_app()
    app.extensions["bite"].members = Members()
    r = get(app.test_client(), "/v1/bite/admin/stats")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"
    app.extensions["bite"].queue.stop()


# ------------------------------------------------------------------ the statistics
def test_the_dashboard_counts_the_last_30_days(admin_app):
    c, _, _ = admin_app
    d = get(c, "/v1/bite/admin/stats").get_json()["Data"]
    assert d["Range"]["Days"] == 30 and d["Range"]["Since"] == "2026-11-25T12:00:00Z"
    t = d["Totals"]
    assert (t["Posted"], t["Live"], t["Removed"], t["DeletedByAuthor"], t["Authors"]) == (4, 4, 0, 0, 2)
    assert (t["Views"], t["Likes"], t["Reposts"], t["Shares"]) == (165, 16, 1, 2)
    assert "OpenFlags" not in t and "FlaggedBites" not in t
    assert d["AllTime"] == {"Live": 5, "Authors": 2}
    per = d["PerPeriod"]
    assert per["Unit"] == "day" and len(per["Points"]) == 30
    assert per["Points"][-1] == {"Period": "2026-12-25", "Bites": 0}
    assert {p["Period"]: p["Bites"] for p in per["Points"]}["2026-12-24"] == 1
    assert sum(p["Bites"] for p in per["Points"]) == 4


def test_languages_locations_and_contributors(admin_app):
    c, _, _ = admin_app
    d = get(c, "/v1/bite/admin/stats?Days=0").get_json()["Data"]
    assert d["LocationsFromProfile"] == 0
    assert [(lang["Code"], lang["Bites"]) for lang in d["Languages"]] == [("en", 4), ("hi", 1)]
    assert d["Languages"][1]["Name"] == "Hindi" and d["Languages"][0]["Percent"] == 80.0
    # "Pune, Maharashtra" and "pune,  maharashtra" are one place
    assert d["Locations"] == [{"Location": "Pune, Maharashtra", "Bites": 2, "FromProfile": 0},
                              {"Location": "Indore, Madhya Pradesh", "Bites": 1, "FromProfile": 0}]
    assert d["LocationsNotGiven"] == 2
    top = d["TopContributors"]
    assert [(a["Name"], a["Bites"]) for a in top] == [("Asha Rao", 3), ("Ravi Kumar", 2)]
    assert d["PerPeriod"]["Unit"] == "month" and d["PerPeriod"]["Points"][-1]["Period"] == "2026-12"


def test_a_bite_with_no_place_takes_the_authors_profile_place(admin_app):
    c, db, _ = admin_app
    db.places[RAVI] = "pune, maharashtra"        # Ravi's two Bites have no place of their own
    db.places[ASHA] = "Delhi"                    # Asha's Bites all have one: theirs counts
    d = get(c, "/v1/bite/admin/stats?Days=0").get_json()["Data"]
    assert d["Locations"] == [{"Location": "Pune, Maharashtra", "Bites": 4, "FromProfile": 2},
                              {"Location": "Indore, Madhya Pradesh", "Bites": 1, "FromProfile": 0}]
    assert (d["LocationsNotGiven"], d["LocationsFromProfile"]) == (0, 2)
    ravi = get(c, f"/v1/bite/admin/bites?AuthorId={RAVI}").get_json()["Data"]["Items"][0]
    assert (ravi["Location"], ravi["AuthorLocation"], ravi["Place"]) == (None, "pune, maharashtra", "pune, maharashtra")
    assert get(c, "/v1/bite/admin/bites?Location=Pune,%20Maharashtra").get_json()["Data"]["Total"] == 4
    assert get(c, "/v1/bite/admin/bites?Location=none").get_json()["Data"]["Total"] == 0
    assert get(c, f"/v1/bite/admin/bites/{bid(4)}").get_json()["Data"]["Author"]["Location"] == "pune, maharashtra"


def test_trending_weighs_recent_activity(admin_app):
    c, _, _ = admin_app
    d = get(c, "/v1/bite/admin/stats?Days=7").get_json()["Data"]
    # Bite 3: 5 likes in the last day (15). Bite 2: 2 shares (10). Bite 4: a comment and a viewer
    # (5). Bite 1's 9 likes were 20 days ago: not in the last 7 days.
    assert [(b["BiteId"], b["Score"]) for b in d["Trending"]] == [(bid(3), 15), (bid(2), 10), (bid(4), 5)]
    assert d["Trending"][0]["Activity"]["Likes"] == 5
    month = get(c, "/v1/bite/admin/stats?Days=30").get_json()["Data"]["Trending"]
    assert month[0]["BiteId"] == bid(1) and month[0]["Score"] == 27


def test_most_shared_liked_and_viewed(admin_app):
    c, _, _ = admin_app
    d = get(c, "/v1/bite/admin/stats?Days=0").get_json()["Data"]
    assert [(b["BiteId"], b["Shares"], b["Reposts"]) for b in d["MostShared"]] == [(bid(2), 2, 0), (bid(1), 0, 1)]
    assert [b["BiteId"] for b in d["MostLiked"]][:2] == [bid(1), bid(3)]
    assert d["MostViewed"][0]["BiteId"] == bid(4)
    assert d["MostViewed"][0]["Slug"] == f"miracle-cure-sold-online-{bid(4)[:8]}"


def test_a_bad_period_is_refused(admin_app):
    c, _, _ = admin_app
    r = get(c, "/v1/bite/admin/stats?Days=12")
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "Days"


def test_the_numbers_are_kept_30_seconds_and_a_write_refreshes_them():
    app, _ = make_app()
    db, now = sample_db(), [0.0]
    attach(app, db, clock=lambda: now[0])
    c = app.test_client()
    get(c, "/v1/bite/admin/stats")
    asked = db.queries
    get(c, "/v1/bite/admin/stats")
    get(c, "/v1/bite/admin/bites")
    assert db.queries == asked                      # nothing asked again
    now[0] = SNAPSHOT_SEC + 1
    get(c, "/v1/bite/admin/stats")
    assert db.queries > asked
    before = get(c, "/v1/bite/admin/stats").get_json()["Data"]["Totals"]["Removed"]
    post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {"Reason": "spam"})
    assert get(c, "/v1/bite/admin/stats").get_json()["Data"]["Totals"]["Removed"] == before + 1
    app.extensions["bite"].queue.stop()


def test_the_language_of_a_bite_is_told_once(admin_app):
    c, db, app = admin_app
    admin = app.extensions["bite"].admin
    get(c, "/v1/bite/admin/stats")
    admin._forget()
    texts = []
    real = db.execute

    def spy(sql, params):
        if "LEFT(Summary, 400)" in sql:
            texts.append(params)
        return real(sql, params)
    db.execute = spy
    get(c, "/v1/bite/admin/stats")
    assert texts == []          # every Bite's language is already known


# ------------------------------------------------------------------ the lists
def test_the_bite_list_filters_sorts_and_pages(admin_app):
    c, _, _ = admin_app
    every = get(c, "/v1/bite/admin/bites").get_json()["Data"]
    assert every["Total"] == 5 and [b["BiteId"] for b in every["Items"]][0] == bid(1)     # live, newest first
    item = every["Items"][0]
    assert item["Status"] == "live" and item["AuthorName"] == "Asha Rao" and item["LanguageName"] == "English"
    assert get(c, "/v1/bite/admin/bites?Status=all").get_json()["Data"]["Total"] == 6
    assert [b["BiteId"] for b in get(c, "/v1/bite/admin/bites?Status=deleted").get_json()["Data"]["Items"]] == [bid(6)]
    assert [b["BiteId"] for b in get(c, "/v1/bite/admin/bites?Language=hi").get_json()["Data"]["Items"]] == [bid(3)]
    assert get(c, "/v1/bite/admin/bites?Location=none").get_json()["Data"]["Total"] == 2
    assert get(c, "/v1/bite/admin/bites?Location=PUNE,%20Maharashtra").get_json()["Data"]["Total"] == 2
    assert get(c, "/v1/bite/admin/bites?Search=miracle").get_json()["Data"]["Total"] == 2
    assert get(c, "/v1/bite/admin/bites?Search=ravi").get_json()["Data"]["Total"] == 2
    assert get(c, f"/v1/bite/admin/bites?AuthorId={ASHA.upper()}").get_json()["Data"]["Total"] == 3
    assert get(c, "/v1/bite/admin/bites?Days=7").get_json()["Data"]["Total"] == 4
    views = get(c, "/v1/bite/admin/bites?Sort=views&PageSize=2&Page=2").get_json()["Data"]
    assert [b["Views"] for b in views["Items"]] == [25, 10] and views["Total"] == 5
    assert get(c, "/v1/bite/admin/bites?Sort=trending&Days=7").get_json()["Data"]["Items"][0]["Score"] == 15


@pytest.mark.parametrize("query", ["Sort=random", "Sort=flags", "Status=flagged", "Status=hidden", "PageSize=500",
                                   "Page=0", "AuthorId=nope", "Days=2"])
def test_a_bad_list_question_is_refused(admin_app, query):
    c, _, _ = admin_app
    r = get(c, "/v1/bite/admin/bites?" + query)
    assert r.status_code == 400 and r.get_json()["Data"]["code"] == "invalid_field"


def test_bites_per_member(admin_app):
    c, _, _ = admin_app
    d = get(c, "/v1/bite/admin/authors").get_json()["Data"]
    rows = {a["Name"]: a for a in d["Items"]}
    assert [a["Name"] for a in d["Items"]] == ["Asha Rao", "Ravi Kumar", "Meera Iyer"]
    assert rows["Asha Rao"]["Bites"] == 3 and rows["Asha Rao"]["Languages"] == {"English": 2, "Hindi": 1}
    assert rows["Ravi Kumar"]["Bites"] == 2 and rows["Ravi Kumar"]["Removed"] == 0
    assert rows["Meera Iyer"]["Bites"] == 0 and rows["Meera Iyer"]["DeletedByAuthor"] == 1
    assert get(c, "/v1/bite/admin/authors?Sort=views").get_json()["Data"]["Items"][0]["Name"] == "Ravi Kumar"
    assert get(c, "/v1/bite/admin/authors?Sort=latest").get_json()["Data"]["Items"][0]["Name"] == "Asha Rao"
    assert get(c, "/v1/bite/admin/authors?Search=meera").get_json()["Data"]["Total"] == 1


def test_one_bite_in_full(admin_app):
    c, _, _ = admin_app
    d = get(c, f"/v1/bite/admin/bites/{bid(4)}").get_json()["Data"]
    assert d["Title"] == "Miracle cure sold online" and d["Status"] == "live" and d["KeyPoints"] == ["Second plant"]
    assert d["Removal"] is None and "Flags" not in d
    assert d["RecentComments"][0]["Comment"] == "This is false"
    assert d["Author"] == {"AuthorId": RAVI, "Name": "Ravi Kumar", "Location": None, "Bites": 2, "Removed": 0,
                           "RepeatOffender": False}
    shared = get(c, f"/v1/bite/admin/bites/{bid(2)}").get_json()["Data"]
    assert shared["SharesByChannel"] == {"whatsapp": 1, "linkedin": 1} and shared["Shares"] == 2
    assert get(c, "/v1/bite/admin/bites/99999999-1111-4111-8111-111111111111").status_code == 404


# ------------------------------------------------------------------ removing
def test_removing_a_bite(admin_app):
    c, db, _ = admin_app
    r = post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {"Reason": "Misleading", "Note": "  Health   misinformation "})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["Data"] == {"BiteId": bid(4), "Status": "removed", "Reason": "misleading"}
    assert db.bites[bid(4)]["deleted"] is True
    assert db.removals[bid(4)] == dict(by=ADMIN, reason="misleading", note="Health misinformation", at=NOW)
    d = get(c, f"/v1/bite/admin/bites/{bid(4)}").get_json()["Data"]
    assert d["Status"] == "removed"
    assert d["Removal"] == {"RemovedBy": ADMIN, "RemovedByName": "Admin One", "Reason": "misleading",
                            "Note": "Health misinformation", "RemovedAt": "2026-12-25T12:00:00Z"}
    assert [b["BiteId"] for b in get(c, "/v1/bite/admin/bites?Status=removed").get_json()["Data"]["Items"]] == [bid(4)]
    again = post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {"Reason": "spam"})
    assert again.status_code == 404


def test_removing_needs_a_reason(admin_app):
    c, db, _ = admin_app
    r = post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {})
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "Reason"
    assert db.bites[bid(4)]["deleted"] is False


def test_a_bite_its_author_deleted_is_not_counted_as_removed(admin_app):
    c, _, _ = admin_app
    d = get(c, f"/v1/bite/admin/bites/{bid(6)}").get_json()["Data"]
    assert d["Status"] == "deleted" and d["Removal"] is None
    assert get(c, "/v1/bite/admin/authors?Search=meera").get_json()["Data"]["Items"][0]["Removed"] == 0


def test_repeat_offenders(admin_app):
    c, _, _ = admin_app
    assert get(c, "/v1/bite/admin/offenders").get_json()["Data"]["Total"] == 0
    post(c, f"/v1/bite/admin/bites/{bid(4)}/remove", {"Reason": "misleading"})
    assert get(c, "/v1/bite/admin/offenders").get_json()["Data"]["Total"] == 0       # one is not a pattern
    post(c, f"/v1/bite/admin/bites/{bid(5)}/remove", {"Reason": "misleading"})
    d = get(c, "/v1/bite/admin/offenders").get_json()["Data"]
    assert [(a["Name"], a["Removed"], a["Bites"]) for a in d["Items"]] == [("Ravi Kumar", 2, 0)]
    assert get(c, "/v1/bite/admin/stats").get_json()["Data"]["Totals"]["RepeatOffenders"] == 1
    assert get(c, "/v1/bite/admin/offenders?Min=3").get_json()["Data"]["Total"] == 0
    assert get(c, f"/v1/bite/admin/bites/{bid(5)}").get_json()["Data"]["Author"]["RepeatOffender"] is True
    assert get(c, f"/v1/bite/admin/bites/{bid(1)}").get_json()["Data"]["Author"]["RepeatOffender"] is False


# ------------------------------------------------------------------ signing in, and the page
def test_an_admin_signs_in_with_their_bonc_account(admin_app):
    c, _, _ = admin_app
    r = c.post("/v1/bite/admin/login", json={"EmailId": "admin@bonc", "Password": "right"})
    assert r.status_code == 200
    assert r.get_json()["Data"] == {"AuthToken": "admin-token", "ExpiresAt": None, "UserRowId": ADMIN,
                                    "Name": "Admin One"}
    member = c.post("/v1/bite/admin/login", json={"EmailId": "meera@bonc", "Password": "right"})
    assert member.status_code == 403 and "AuthToken" not in member.get_json()["Data"]
    wrong = c.post("/v1/bite/admin/login", json={"EmailId": "admin@bonc", "Password": "wrong"})
    assert wrong.status_code == 401 and wrong.get_json()["Data"]["code"] == "sign_in_refused"
    assert c.post("/v1/bite/admin/login", json={"EmailId": "admin@bonc"}).status_code == 400


def test_sign_ins_are_limited(admin_app, monkeypatch):
    import app.api as api
    monkeypatch.setattr(api, "_login_tries", {})
    c, _, _ = admin_app
    codes = [c.post("/v1/bite/admin/login", json={"EmailId": "admin@bonc", "Password": "wrong"},
                    environ_base={"REMOTE_ADDR": "10.0.0.9"}).status_code for _ in range(api.LOGIN_TRIES + 1)]
    assert codes[:-1] == [401] * api.LOGIN_TRIES and codes[-1] == 429
    other = c.post("/v1/bite/admin/login", json={"EmailId": "admin@bonc", "Password": "right"},
                   environ_base={"REMOTE_ADDR": "10.0.0.10"})
    assert other.status_code == 200


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


def test_the_backends_login_answer_is_read():
    sent = {}

    def post(url, json, timeout, headers):
        sent.update(url=url, body=json)
        return Reply(200, {"Success": True, "Data": {"AuthToken": "tok", "TokenExpireDate": "2026-12-26T00:00:00"}})
    auth = MemberAuth("https://stageapi.example/", post=post)
    assert auth.login("a@b.c", "pw") == {"AuthToken": "tok", "ExpiresAt": "2026-12-26T00:00:00"}
    assert sent == {"url": "https://stageapi.example/api/userService/login", "body": {"EmailId": "a@b.c", "Password": "pw"}}
    refused = MemberAuth("https://x", post=lambda *a, **k: Reply(400, {"Success": False,
                                                                      "Message": "User does not exist for this email or phone."}))
    with pytest.raises(InvalidToken, match="does not exist"):
        refused.login("a@b.c", "pw")
    with pytest.raises(AuthUnavailable):
        MemberAuth("https://x", post=lambda *a, **k: Reply(502, None)).login("a@b.c", "pw")


def test_the_admin_page_is_served_in_production_too():
    app, _ = make_app(token="s3cret", demo=False)
    c = app.test_client()
    page = c.get("/admin")
    assert page.status_code == 200 and b"Bites admin" in page.data and b"__ROOT__" not in page.data
    assert page.headers["X-Frame-Options"] == "DENY" and page.headers["Cache-Control"] == "no-store"
    behind = c.get("/admin", headers={"X-Forwarded-Prefix": "/svm/bites"}).get_data(as_text=True)
    assert 'src="/svm/bites/admin/admin.js' in behind and '"/svm/bites"' in behind
    assert c.get("/admin/admin.js").status_code == 200 and c.get("/admin/admin.css").status_code == 200
    assert c.get("/admin/../api.py").status_code == 404
    app.extensions["bite"].queue.stop()
