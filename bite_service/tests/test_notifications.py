"""A member's notifications (GET /v1/notifications, /unread-count, POST /v1/notifications/read):
every type in dbo.Notifications, only the member's own. A fake database answers each batch the
way SQL Server would, from rows kept in Python."""
from datetime import datetime, timedelta

import pytest

from app.bite_store import BiteStore
from app.config import DbSettings
from app.notifications import Notifications
from tests.test_api import make_app
from tests.test_bite_admin import ASHA, MEERA, RAVI, USERS, Members

NOW = datetime(2026, 12, 28, 12, 0, 0)


def nid(n: int) -> str:
    return f"{n:08x}-2222-4222-8222-222222222222"


class NotificationsDb:
    """dbo.Notifications (+ BoncUser names). `can_mark=False`: db/bite_notifications.sql has not run."""

    def __init__(self, can_mark=True):
        self.can_mark = can_mark
        self.rows = []
        self.sql = []

    def add(self, n, to, kind, *, actor=None, entity="Bite", minutes_ago=0, read=False, title=None):
        self.rows.append(dict(id=nid(n), to=to, type=kind, category="Composite", actor=actor, entity_type=entity,
                              entity=f"{n:08x}-1111-4111-8111-111111111111", title=title or f"{kind} {n}",
                              body="body", read=read, read_at=None, created=NOW - timedelta(minutes=minutes_ago)))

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

    def _unread(self, me):
        return sum(1 for r in self.rows if r["to"] == me and not r["read"])

    def execute(self, sql, params):
        self.sql.append((sql, params))
        me = params[0]
        if "WITH mine AS" in sql:
            skip, take, types = params[1], params[2], params[3:]
            unread_only = "AND IsRead = 0\n), page" in sql or "AND IsRead = 0 AND NotificationType" in sql
            mine = [r for r in self.rows if r["to"] == me and (not unread_only or not r["read"])
                    and (not types or r["type"] in types)]
            mine.sort(key=lambda r: (r["created"], r["id"]), reverse=True)
            page = mine[skip:skip + take]
            counts = (len(mine), self._unread(me))
            name = lambda a: " ".join(USERS[a]) if a in USERS else None  # noqa: E731
            self.result = [counts + (r["id"].upper(), r["type"], r["category"], r["actor"] and r["actor"].upper(),
                                     name(r["actor"]), r["entity_type"], r["entity"].upper(), r["title"], r["body"],
                                     int(r["read"]), r["read_at"], r["created"]) for r in page]
            self.result = self.result or [counts + (None,) * 12]
        elif "UPDATE dbo.Notifications SET IsRead = 1" in sql:
            if not self.can_mark:
                raise Exception("(50020, b'notifications_not_set_up')")
            ids = set(params[1:])
            marked = 0
            for r in self.rows:
                if r["to"] == me and not r["read"] and (not ids or r["id"] in ids):
                    r["read"], r["read_at"], marked = True, NOW, marked + 1
            self.result = [(marked, self._unread(me))]
        elif "SELECT (SELECT COUNT(*)" in sql:
            self.result = [(self._unread(me),)]
        else:
            raise AssertionError("unexpected batch: " + sql[:200])


def sample_db(**kw) -> NotificationsDb:
    db = NotificationsDb(**kw)
    db.add(1, MEERA, "PostLike", actor=ASHA, minutes_ago=50, read=True)
    db.add(2, MEERA, "BiteViewMilestone", minutes_ago=40)                       # no actor
    db.add(3, MEERA, "TagMention", actor=RAVI, entity="Glance", minutes_ago=30)
    db.add(4, MEERA, "WeeklyDigestSummary", entity="WeeklyDigest", minutes_ago=20)
    db.add(5, MEERA, "PostComment", actor=ASHA, minutes_ago=10)
    db.add(6, RAVI, "PostLike", actor=MEERA, minutes_ago=5)                     # someone else's
    return db


def attach(app, db):
    svc = app.extensions["bite"]
    settings = DbSettings(server="db", database="d", user="u")
    svc.settings.db = settings
    svc.store = BiteStore(settings, connect=db.connect)
    svc.notifications = Notifications(settings, connect=db.connect)
    svc.members = Members()


@pytest.fixture
def inbox():
    app, _ = make_app()
    db = sample_db()
    attach(app, db)
    yield app.test_client(), db
    app.extensions["bite"].queue.stop()


def get(c, url, token="meera-token"):
    return c.get(url, headers={"Authorization": f"Bearer {token}"} if token else {})


def post(c, url, body, token="meera-token"):
    return c.post(url, json=body, headers={"Authorization": f"Bearer {token}"} if token else {})


# ------------------------------------------------------------------ the list
def test_every_type_newest_first_with_the_unread_count(inbox):
    c, _ = inbox
    r = get(c, "/v1/notifications")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "private, no-store"
    data = r.get_json()["Data"]
    assert [i["NotificationType"] for i in data["Items"]] == [
        "PostComment", "WeeklyDigestSummary", "TagMention", "BiteViewMilestone", "PostLike"]
    assert (data["Total"], data["UnreadCount"], data["Page"], data["PageSize"], data["HasMore"]) == (5, 4, 1, 20, False)
    first = data["Items"][0]
    assert first == {"NotificationId": nid(5), "NotificationType": "PostComment", "Category": "Composite",
                     "EntityType": "Bite", "EntityId": "00000005-1111-4111-8111-111111111111",
                     "Title": "PostComment 5", "Body": "body", "ActorUserRowId": ASHA, "ActorName": "Asha Rao",
                     "IsRead": False, "ReadAt": None, "CreatedAt": "2026-12-28T11:50:00.000Z"}
    milestone = data["Items"][3]
    assert milestone["ActorUserRowId"] is None and milestone["ActorName"] is None
    assert data["Items"][4]["IsRead"] is True


def test_only_the_members_own(inbox):
    c, _ = inbox
    ravi = get(c, "/v1/notifications", token="ravi-token").get_json()["Data"]
    assert [i["NotificationId"] for i in ravi["Items"]] == [nid(6)] and ravi["UnreadCount"] == 1
    assert get(c, "/v1/notifications", token="admin-token").get_json()["Data"]["Items"] == []


def test_paging(inbox):
    c, _ = inbox
    one = get(c, "/v1/notifications?PageSize=2").get_json()["Data"]
    two = get(c, "/v1/notifications?PageSize=2&Page=2").get_json()["Data"]
    three = get(c, "/v1/notifications?PageSize=2&Page=3").get_json()["Data"]
    assert [i["NotificationId"] for i in one["Items"] + two["Items"] + three["Items"]] == [nid(n) for n in (5, 4, 3, 2, 1)]
    assert (one["HasMore"], two["HasMore"], three["HasMore"]) == (True, True, False)
    past = get(c, "/v1/notifications?PageSize=2&Page=9").get_json()["Data"]
    assert past["Items"] == [] and past["Total"] == 5 and past["UnreadCount"] == 4


def test_unread_only_and_types(inbox):
    c, db = inbox
    unread = get(c, "/v1/notifications?UnreadOnly=true").get_json()["Data"]
    assert nid(1) not in [i["NotificationId"] for i in unread["Items"]] and unread["Total"] == 4
    likes = get(c, "/v1/notifications?Types=PostLike,%20TagMention").get_json()["Data"]
    assert [i["NotificationType"] for i in likes["Items"]] == ["TagMention", "PostLike"]
    assert likes["Total"] == 2 and likes["UnreadCount"] == 4     # the badge counts everything
    sql, params = db.sql[-1]
    assert "PostLike" not in sql and params[3:] == ("PostLike", "TagMention")   # values, never SQL text


@pytest.mark.parametrize("query, field", [("PageSize=51", "PageSize"), ("Page=0", "Page"),
                                          ("UnreadOnly=maybe", "UnreadOnly"),
                                          ("Types=" + ",".join(f"T{i}" for i in range(21)), "Types"),
                                          ("Types=" + "x" * 61, "Types")])
def test_bad_arguments(inbox, query, field):
    c, _ = inbox
    r = get(c, f"/v1/notifications?{query}")
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == field


def test_the_unread_count(inbox):
    c, _ = inbox
    r = get(c, "/v1/notifications/unread-count")
    assert r.status_code == 200 and r.get_json()["Data"] == {"UnreadCount": 4}
    assert r.headers["Cache-Control"] == "private, no-store"


# ------------------------------------------------------------------ marking read
def test_mark_some_read(inbox):
    c, db = inbox
    r = post(c, "/v1/notifications/read", {"NotificationIds": [nid(5), nid(5).upper(), nid(1), nid(6)]})
    # nid(1) was read already, nid(6) is Ravi's: only nid(5) changes
    assert r.status_code == 200 and r.get_json()["Data"] == {"Marked": 1, "UnreadCount": 3}
    assert [x["read"] for x in db.rows] == [True, False, False, False, True, False]
    assert db.sql[-1][1] == (MEERA, nid(5), nid(1), nid(6))


def test_mark_all_read(inbox):
    c, db = inbox
    r = post(c, "/v1/notifications/read", {"All": True})
    assert r.get_json()["Data"] == {"Marked": 4, "UnreadCount": 0}
    assert db.rows[5]["read"] is False                       # Ravi's stays unread
    assert get(c, "/v1/notifications/unread-count").get_json()["Data"]["UnreadCount"] == 0


@pytest.mark.parametrize("body", [{}, {"All": "yes"}, {"NotificationIds": []}, {"NotificationIds": "x"},
                                  {"NotificationIds": ["not-a-guid"]}, {"NotificationIds": [5]},
                                  {"NotificationIds": [nid(i) for i in range(101)]},
                                  {"All": True, "NotificationIds": [nid(1)]}])
def test_bad_mark_bodies(inbox, body):
    c, db = inbox
    r = post(c, "/v1/notifications/read", body)
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "NotificationIds"
    assert all(not x["read"] for x in db.rows[1:])


def test_marking_before_the_grant_says_what_to_run():
    app, _ = make_app()
    attach(app, sample_db(can_mark=False))
    c = app.test_client()
    r = post(c, "/v1/notifications/read", {"All": True})
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "notifications_not_set_up"
    assert "db/bite_notifications.sql" in r.get_json()["Message"]
    assert get(c, "/v1/notifications").status_code == 200     # the list still works
    app.extensions["bite"].queue.stop()


# ------------------------------------------------------------------ who may call
@pytest.mark.parametrize("call", [lambda c, t: get(c, "/v1/notifications", t),
                                  lambda c, t: get(c, "/v1/notifications/unread-count", t),
                                  lambda c, t: post(c, "/v1/notifications/read", {"All": True}, t)])
def test_a_sign_in_is_needed(inbox, call):
    c, db = inbox
    for token in (None, "made-up-token"):
        r = call(c, token)
        assert r.status_code == 401 and r.get_json()["Data"]["code"] == "member_unauthorized"
        assert r.headers["Cache-Control"] == "private, no-store"
    assert db.sql == []


def test_the_member_token_also_comes_as_x_bonc_token_when_the_service_token_is_set():
    app, _ = make_app(token="svc")
    attach(app, sample_db())
    c = app.test_client()
    r = c.get("/v1/notifications/unread-count", headers={"Authorization": "Bearer svc", "X-Bonc-Token": "meera-token"})
    assert r.status_code == 200 and r.get_json()["Data"]["UnreadCount"] == 4
    app.extensions["bite"].queue.stop()


def test_without_the_database():
    app, _ = make_app()
    r = app.test_client().get("/v1/notifications", headers={"Authorization": "Bearer meera-token"})
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"
    app.extensions["bite"].queue.stop()


def test_ready_says_whether_bite_alerts_are_on(inbox):
    c, _ = inbox
    assert c.get("/ready").get_json()["Data"]["bite_alerts"] == "off"
