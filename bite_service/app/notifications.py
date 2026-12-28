"""A member's BONC notifications (dbo.Notifications): the list, the unread count, and marking
them read, for the BONC.me Alerts tab (asked 28 Dec 2026).

Why here: the backend's GET /api/Job/getMyNotifications returns only Job and digest types
(WeeklyDigestSummary, ProfileViewDaily, NewFollower), so likes, comments, mentions and the Bite
alerts never reach the app through it, and the backend team does not change their code. This
reads the same table the backend writes, for the signed-in member only:

    GET  /v1/notifications                every row of the member's, newest first, paged, with
                                          the unread count (UnreadOnly, Types to narrow it)
    GET  /v1/notifications/unread-count   just the count, for the badge
    POST /v1/notifications/read           mark some (NotificationIds) or all (All) as read

Every type is returned as it is stored: the backend's own and the ones the Bite service adds
(app/bite_alerts.py). Nothing is ever deleted. Marking read sets IsRead = 1 and ReadAt, as the
backend's own mark-read does, and only ever on the member's own rows.

Its own database connection, so a busy Alerts tab never holds up an author's save.
Rights it needs: SELECT on Notifications and BoncUser (FirstName, LastName), already given by
db/bite_alerts_bell.sql; UPDATE (IsRead, ReadAt) on Notifications, from db/bite_notifications.sql.
Until that has run, marking read answers "notifications_not_set_up" and the list still works.
"""
from __future__ import annotations

from datetime import datetime

from app.bite_store import BiteStore
from app.config import DbSettings

PAGE_SIZE = 20
PAGE_SIZE_MAX = 50
MARK_MAX = 100              # NotificationIds in one mark-read
TYPES_MAX = 20              # Types in one list call
TYPE_MAX_CHARS = 60         # dbo.Notifications.NotificationType is nvarchar(60)

_NAME = "NULLIF(LTRIM(RTRIM(CONCAT(u.FirstName, N' ', u.LastName))), N'')"
_UNREAD = "(SELECT COUNT(*) FROM dbo.Notifications WHERE RecipientUserRowId = @me AND IsRead = 0)"


def _list_sql(types: int, unread_only: bool) -> str:
    """One round trip: the page, the count matching the filter, and the unread count. The counts
    come on every row, and on a single all-NULL row when the page is empty."""
    where = "RecipientUserRowId = @me"
    if unread_only:
        where += " AND IsRead = 0"
    if types:
        where += " AND NotificationType IN (" + ", ".join(["%s"] * types) + ")"
    return f"""SET NOCOUNT ON;
DECLARE @me uniqueidentifier = %s, @skip int = %s, @take int = %s;
WITH mine AS (
    SELECT NotificationId, NotificationType, Category, ActorUserRowId, EntityType, EntityId, Title, Body,
           IsRead, ReadAt, CreatedAt
    FROM dbo.Notifications WHERE {where}
), page AS (
    SELECT * FROM mine ORDER BY CreatedAt DESC, NotificationId OFFSET @skip ROWS FETCH NEXT @take ROWS ONLY
)
SELECT (SELECT COUNT(*) FROM mine), {_UNREAD},
       p.NotificationId, p.NotificationType, p.Category, p.ActorUserRowId, {_NAME}, p.EntityType, p.EntityId,
       p.Title, p.Body, CAST(p.IsRead AS int), p.ReadAt, p.CreatedAt
FROM (SELECT 1 AS one) x
LEFT JOIN page p ON 1 = 1
LEFT JOIN dbo.BoncUser u ON u.UserRowId = p.ActorUserRowId
ORDER BY p.CreatedAt DESC, p.NotificationId;
"""


_COUNT_SQL = """SET NOCOUNT ON;
DECLARE @me uniqueidentifier = %s;
SELECT """ + _UNREAD + ";\n"


def _mark_sql(ids: int) -> str:
    """Marks the member's unread rows (all, or those of `ids`) read; answers how many it marked
    and the unread count left. Refuses until db/bite_notifications.sql has given the right."""
    only = f" AND NotificationId IN ({', '.join(['%s'] * ids)})" if ids else ""
    return f"""SET NOCOUNT ON; SET XACT_ABORT ON;
IF ISNULL(HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'UPDATE', N'IsRead', N'COLUMN'), 0) = 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'UPDATE', N'ReadAt', N'COLUMN'), 0) = 0
    THROW 50020, 'notifications_not_set_up', 1;
DECLARE @me uniqueidentifier = %s, @marked int;
UPDATE dbo.Notifications SET IsRead = 1, ReadAt = SYSUTCDATETIME()
WHERE RecipientUserRowId = @me AND IsRead = 0{only};
SET @marked = @@ROWCOUNT;
SELECT @marked, {_UNREAD};
"""


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None).isoformat(timespec="milliseconds") + "Z"
    return str(value)


def _guid(value) -> str | None:
    return str(value).lower() if value else None


class Notifications:
    def __init__(self, db: DbSettings, connect=None, clock=None):
        self.store = BiteStore(db, connect=connect, clock=clock)   # its own connection

    def list(self, member_id: str, *, page: int = 1, page_size: int = PAGE_SIZE, unread_only: bool = False,
             types: tuple[str, ...] = ()) -> dict:
        rows = self.store._run(_list_sql(len(types), unread_only),
                               (member_id, (page - 1) * page_size, page_size, *types), all_rows=True) or []
        total = int(rows[0][0] or 0) if rows else 0
        unread = int(rows[0][1] or 0) if rows else 0
        items = [{"NotificationId": _guid(r[2]), "NotificationType": r[3], "Category": r[4],
                  "EntityType": r[7], "EntityId": _guid(r[8]), "Title": r[9], "Body": r[10],
                  "ActorUserRowId": _guid(r[5]), "ActorName": r[6], "IsRead": bool(r[11]),
                  "ReadAt": _iso(r[12]), "CreatedAt": _iso(r[13])}
                 for r in rows if r[2] is not None]
        return {"Items": items, "Page": page, "PageSize": page_size, "Total": total,
                "HasMore": page * page_size < total, "UnreadCount": unread}

    def unread_count(self, member_id: str) -> dict:
        row = self.store._run(_COUNT_SQL, (member_id,))
        return {"UnreadCount": int(row[0] or 0) if row else 0}

    def mark_read(self, member_id: str, ids: tuple[str, ...] = ()) -> dict:
        """`ids` empty = every unread row of the member's."""
        row = self.store._run(_mark_sql(len(ids)), (member_id, *ids))
        return {"Marked": int(row[0] or 0), "UnreadCount": int(row[1] or 0)}
