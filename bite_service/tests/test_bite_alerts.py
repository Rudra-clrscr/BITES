"""Bite alerts in the BONC bell (app/bite_alerts.py): the watcher, its setting, its SQL."""
import datetime as dt

import pytest

from app.bite_alerts import WATCH_SQL, AlertWatcher
from app.config import AlertSettings, DbSettings, Settings
from tests.test_api import make_app

NOW = dt.datetime(2026, 12, 23, 15, 0, 0)
DB = DbSettings(server="db", database="RN_BoncNetwork_Staging", user="bite")


class FakeConn:
    def __init__(self, answers):
        self.answers, self.sent, self.closed = answers, [], False

    def cursor(self):
        conn = self

        class Cur:
            def execute(self, sql, params):
                conn.sent.append((sql, params))
                answer = conn.answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                self.row = answer

            def fetchone(self):
                return self.row
        return Cur()

    def close(self):
        self.closed = True


def watcher(answers, **settings):
    conns = []

    def connect():
        conns.append(FakeConn(answers))
        return conns[-1]
    w = AlertWatcher(DB, AlertSettings(enabled=True, **settings), connect=connect, now=lambda: NOW)
    return w, conns


def test_it_looks_back_only_catch_up_minutes_from_its_start():
    w, conns = watcher([(2, 1, 0)], catch_up_min=10)
    assert w.since == NOW - dt.timedelta(minutes=10)
    assert w.run_once() == {"likes": 2, "comment_likes": 1, "milestones": 0}
    assert conns[0].sent[0][1] == (NOW - dt.timedelta(minutes=10),)
    assert w.sent == {"likes": 2, "comment_likes": 1, "milestones": 0}


def test_it_keeps_one_connection_and_reconnects_after_a_failure():
    answers = [(0, 0, 0), RuntimeError("connection reset"), (1, 0, 1)]
    w, conns = watcher(answers)
    w.run_once()
    with pytest.raises(RuntimeError):
        w.run_once()
    assert conns[0].closed and len(conns) == 1
    assert w.run_once() == {"likes": 1, "comment_likes": 0, "milestones": 1} and len(conns) == 2
    assert w.sent == {"likes": 1, "comment_likes": 0, "milestones": 1}


def test_the_sql_only_adds_what_the_backend_does_not_send_and_never_twice():
    sql = WATCH_SQL
    # the three kinds, in the backend's row shape
    for kind in ("N'PostLike', N'Composite'", "N'BiteCommentLike', N'Single'", "N'BiteViewMilestone', N'Single'"):
        assert kind in sql
    assert sql.count("N'Bite', b.BiteId") == 3 and sql.count("IsEmailSent") == 3
    # likes only (Kind 1), not the author's own, only since the start, never twice, switchable
    assert "r.Kind = 1" in sql and "r.UserId <> b.AuthorId" in sql and "r.CreatedAt >= @since" in sql
    assert sql.count("NOT EXISTS (SELECT 1 FROM dbo.Notifications n") == 3
    assert sql.count("t.IsEnabled = 0") == 3
    # milestones count people, not the author, at 50/100/500/1k
    assert "COUNT(*) AS People" in sql and "v.UserId <> b.AuthorId" in sql and "(VALUES (50), (100), (500), (1000))" in sql
    # nothing the backend already sends
    for backend_type in ("N'PostComment'", "N'Repost'", "N'TagMention'"):
        assert backend_type not in sql
    # never changes or removes anything
    for word in ("UPDATE ", "DELETE "):
        assert word not in sql


def test_it_is_off_unless_switched_on(monkeypatch, tmp_path):
    settings_file = tmp_path / "settings.yaml"
    settings_file.write_text("alerts:\n  enabled: false\n  interval_sec: 30\n", encoding="utf-8")
    monkeypatch.delenv("BITE_ALERTS", raising=False)
    monkeypatch.setenv("TRANSLATE_MODEL", "bonc-translate")   # a settings file must name one
    assert Settings.load(settings_file).alerts == AlertSettings(enabled=False, interval_sec=30)
    monkeypatch.setenv("BITE_ALERTS", "1")
    assert Settings.load(settings_file).alerts.enabled is True
    monkeypatch.setenv("BITE_ALERTS", "0")
    settings_file.write_text("alerts:\n  enabled: true\n", encoding="utf-8")
    assert Settings.load(settings_file).alerts.enabled is False


def test_the_app_starts_no_watcher_without_the_setting_or_the_database():
    app, _ = make_app()
    assert app.extensions["bite"].alerts is None
    app.extensions["bite"].queue.stop()
