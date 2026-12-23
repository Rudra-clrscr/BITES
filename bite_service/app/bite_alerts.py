"""Bite alerts in the BONC notification bell (dbo.Notifications), for what the backend does not
notify about. Asked for 23 Dec 2026; the backend team does not change their code, so this
service watches the backend's own tables and adds the bell rows itself.

What the backend already sends, and this leaves alone (checked on Staging, 23 Dec):
    PostComment / Bite   "{Name} commented on your Bite"
    Repost / Bite        "{Name} reposted your Bite"
    TagMention / Bite    for Bites the backend saved (this service's save adds its own: bite_store)

What this adds, every `interval_sec`:
    PostLike / Bite            "{Name} liked your Bite"            BiteGlanceReactions, Kind 1
    BiteCommentLike / Bite     "{Name} liked your comment on a Bite"  BiteGlanceCommentLikes
    BiteViewMilestone / Bite   "50 people viewed your Bite!"       BiteViews: distinct viewers
                               (50 / 100 / 500 / 1k), the author not counted

(Reaction Kind: 1 like, 2 save, 3 repost - matches Bites.Likes / Saves / RepostsCount.)

Every row is shaped like the backend's own Bite rows: EntityType 'Bite', EntityId the BiteId,
the actor, Title, Body (the Bite's title, or the comment), IsEmailSent 0, IsRead 0, CreatedAt
UTC. Each INSERT skips an alert the bell already has (same type, recipient, actor, Bite - and
comment text or milestone), so a restart, a second look or a like toggled off and on never
sends one twice. Only events since `since` are looked at: the start of this process less
`catch_up_min`, so a deploy loses nothing and switching it on sends nothing old. A type the
bell's NotificationTypeConfigs has switched off (IsEnabled = 0) is not sent.

Its own database connection, not the save's, so it never holds up a member posting a Bite.
Rights it needs (db/bite_alerts_bell.sql): SELECT on BiteGlanceReactions, BiteGlanceCommentLikes,
BiteGlanceComments, BiteViews, Bites, NotificationTypeConfigs, BoncUser (names); SELECT, INSERT
on Notifications.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading

from app.config import AlertSettings, DbSettings

log = logging.getLogger("bite.alerts")

# The name shown in an alert, "Someone" when the member has none.
_NAME = "COALESCE(NULLIF(LTRIM(RTRIM(CONCAT({u}.FirstName, N' ', {u}.LastName))), N''), N'Someone')"
_ACTIVE = "ISNULL({u}.IsActive, 1) = 1 AND ISNULL({u}.IsDeleted, 0) = 0"
_TYPE_ON = ("NOT EXISTS (SELECT 1 FROM dbo.NotificationTypeConfigs t "
            "WHERE t.NotificationType = N'{type}' AND t.IsEnabled = 0)")
_COLUMNS = ("NotificationId, RecipientUserRowId, NotificationType, Category, ActorUserRowId, EntityType, "
            "EntityId, Title, Body, IsEmailSent, IsRead, CreatedAt")

# One batch per look; @since is the only parameter. Each INSERT reports its row count.
WATCH_SQL = f"""
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @since datetime2 = %s, @likes int = 0, @commentLikes int = 0, @milestones int = 0;

-- Someone liked your Bite
INSERT INTO dbo.Notifications ({_COLUMNS})
SELECT NEWID(), b.AuthorId, N'PostLike', N'Composite', r.UserId, N'Bite', b.BiteId,
       LEFT({_NAME.format(u="u")} + N' liked your Bite', 500), b.Title, 0, 0, SYSUTCDATETIME()
FROM dbo.BiteGlanceReactions r
JOIN dbo.Bites b ON b.BiteId = r.PostId AND b.IsDeleted = 0
JOIN dbo.BoncUser u ON u.UserRowId = r.UserId AND {_ACTIVE.format(u="u")}
WHERE r.PostType = N'bite' AND r.Kind = 1 AND r.CreatedAt >= @since AND r.UserId <> b.AuthorId
  AND {_TYPE_ON.format(type="PostLike")}
  AND NOT EXISTS (SELECT 1 FROM dbo.Notifications n
                  WHERE n.NotificationType = N'PostLike' AND n.EntityId = b.BiteId
                    AND n.RecipientUserRowId = b.AuthorId AND n.ActorUserRowId = r.UserId);
SET @likes = @@ROWCOUNT;

-- Someone liked your comment on a Bite
INSERT INTO dbo.Notifications ({_COLUMNS})
SELECT NEWID(), c.UserId, N'BiteCommentLike', N'Single', l.UserId, N'Bite', b.BiteId,
       LEFT({_NAME.format(u="u")} + N' liked your comment on a Bite', 500), LEFT(c.Comment, 2000), 0, 0, SYSUTCDATETIME()
FROM dbo.BiteGlanceCommentLikes l
JOIN dbo.BiteGlanceComments c ON c.CommentId = l.CommentId AND c.PostType = N'bite' AND c.IsDeleted = 0
JOIN dbo.Bites b ON b.BiteId = c.PostId AND b.IsDeleted = 0
JOIN dbo.BoncUser u ON u.UserRowId = l.UserId AND {_ACTIVE.format(u="u")}
WHERE l.CreatedAt >= @since AND l.UserId <> c.UserId
  AND {_TYPE_ON.format(type="BiteCommentLike")}
  AND NOT EXISTS (SELECT 1 FROM dbo.Notifications n
                  WHERE n.NotificationType = N'BiteCommentLike' AND n.EntityId = b.BiteId
                    AND n.RecipientUserRowId = c.UserId AND n.ActorUserRowId = l.UserId
                    AND n.Body = LEFT(c.Comment, 2000));
SET @commentLikes = @@ROWCOUNT;

-- 50 / 100 / 500 / 1k people viewed your Bite (distinct viewers, not the author), for Bites
-- viewed since @since
WITH viewers AS (
    SELECT v.BiteId, COUNT(*) AS People, MAX(v.LastViewedAt) AS LastView
    FROM dbo.BiteViews v JOIN dbo.Bites b ON b.BiteId = v.BiteId AND b.IsDeleted = 0
    WHERE v.UserId <> b.AuthorId
    GROUP BY v.BiteId)
INSERT INTO dbo.Notifications ({_COLUMNS})
SELECT NEWID(), b.AuthorId, N'BiteViewMilestone', N'Single', NULL, N'Bite', b.BiteId, x.Title, b.Title,
       0, 0, SYSUTCDATETIME()
FROM viewers w
JOIN dbo.Bites b ON b.BiteId = w.BiteId
CROSS APPLY (SELECT m.Milestone,
                    CASE m.Milestone WHEN 1000 THEN N'1k' ELSE CONVERT(nvarchar(10), m.Milestone) END
                    + N' people viewed your Bite!' AS Title
             FROM (VALUES (50), (100), (500), (1000)) AS m(Milestone)) x
WHERE w.People >= x.Milestone AND w.LastView >= @since
  AND {_TYPE_ON.format(type="BiteViewMilestone")}
  AND NOT EXISTS (SELECT 1 FROM dbo.Notifications n
                  WHERE n.NotificationType = N'BiteViewMilestone' AND n.EntityId = b.BiteId
                    AND n.RecipientUserRowId = b.AuthorId AND n.Title = x.Title);
SET @milestones = @@ROWCOUNT;

SELECT @likes, @commentLikes, @milestones;
"""


class AlertWatcher:
    """Looks for new Bite likes, comment likes and view milestones and adds their bell rows."""

    def __init__(self, db: DbSettings, settings: AlertSettings, connect=None, now=None):
        self.db = db
        self.settings = settings
        self._connect = connect or self._pymssql
        self._now = now or (lambda: dt.datetime.now(dt.timezone.utc).replace(tzinfo=None))
        self.since = self._now() - dt.timedelta(minutes=settings.catch_up_min)
        self._conn = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sent = {"likes": 0, "comment_likes": 0, "milestones": 0}
        self.last_error: str | None = None

    def _pymssql(self):
        import pymssql
        return pymssql.connect(server=self.db.server, port=self.db.port, user=self.db.user,
                               password=self.db.password or "", database=self.db.database,
                               login_timeout=self.db.timeout_sec, timeout=self.db.timeout_sec,
                               charset="UTF-8", tds_version="7.4", autocommit=True)

    def run_once(self) -> dict:
        """One look. Returns how many alerts of each kind it added. Raises the driver's error."""
        if self._conn is None:
            self._conn = self._connect()
        try:
            cur = self._conn.cursor()
            cur.execute(WATCH_SQL, (self.since,))
            likes, comment_likes, milestones = cur.fetchone()
        except Exception:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass
            self._conn = None
            raise
        added = {"likes": int(likes or 0), "comment_likes": int(comment_likes or 0),
                 "milestones": int(milestones or 0)}
        for k, v in added.items():
            self.sent[k] += v
        if any(added.values()):
            log.info("bite alerts: added %s", added)
        return added

    def _loop(self) -> None:
        log.info("bite alerts: watching %s every %ss, from %s UTC", self.db.database,
                 self.settings.interval_sec, self.since.isoformat(timespec="seconds"))
        failing = False
        while not self._stop.is_set():
            try:
                self.run_once()
                if failing:
                    log.info("bite alerts: working again")
                failing, self.last_error = False, None
            except Exception as e:  # noqa: BLE001 - keep watching; say so once per outage
                self.last_error = f"{type(e).__name__}: {str(e)[:300]}"
                if not failing:
                    log.warning("bite alerts: a look failed (%s); retrying every %ss",
                                self.last_error, self.settings.interval_sec)
                failing = True
            self._stop.wait(self.settings.interval_sec)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="bite-alerts", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
