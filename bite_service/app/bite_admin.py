"""The Bites admin module (25 Dec 2026): the statistics, and removing Bites.

What BONC asked for, and where each comes from:

    No. of Bites, Bites per user,      dbo.Bites (AuthorId, CreatedAt, IsDeleted) and the
    top contributors                   author's name from dbo.BoncUser
    Bites per location                 dbo.Bites.Location: free text the author picks
                                       ("Indore, Madhya Pradesh"), often empty; then the place
                                       on the author's profile (BoncUser.Location, else a
                                       letters-only BoncUser.CountryCode)
    Language split                     not stored anywhere: detected from the Title and Summary
                                       by the service's own detector (app/language.py)
    Likes / views / comments / reposts the Bite's own counters (Likes, Views, Saves,
                                       CommentsCount, RepostsCount), kept by the backend
    Most shared                        dbo.BiteShares (ours: the site's and app's Share button
                                       calls POST /v1/bite/<id>/share) plus RepostsCount
    Trending                           activity in the chosen period: likes, saves and reposts
                                       (BiteGlanceReactions, Kind 1/2/3), comments
                                       (BiteGlanceComments), members who viewed (BiteViews.
                                       LastViewedAt) and shares, weighted (TRENDING_WEIGHTS)
    Removed Bites, repeat offenders    dbo.BiteRemovals (ours): an admin removes a Bite with a
                                       reason; a repeat offender has REPEAT_OFFENDER_MIN or
                                       more Bites removed
    A Bite's details                   the Bite, who removed it and why, shares by channel,
                                       comments

(Members reporting Bites - "flagging" - was taken out on 25 Dec 2026: admins remove Bites
themselves.) Both tables of ours come from db/bite_admin.sql; until it has run every call answers
"admin_not_set_up". Nothing of the backend's tables changes, except that removing a Bite is the
backend's own soft delete (IsDeleted = 1), done the way the author's delete already does it.

The lists and statistics are worked out from one read of every Bite (a few columns, no
Summary), kept SNAPSHOT_SEC: an admin clicking around costs one query every 30 s, and
the numbers on every page agree. Fine for tens of thousands of Bites; past that the paging and
grouping would move into SQL. Its own database connection, so a slow statistics query never
holds up an author's save.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.bite_slug import bite_slug
from app.bite_store import BiteStore
from app.config import DbSettings
from app.language import LANGUAGES, detect

log = logging.getLogger("bite.admin")

REASONS = (                                   # why an admin removed a Bite
    "spam", "abusive", "misleading", "adult", "violent", "copyright", "other")
CHANNELS = ("whatsapp", "linkedin", "x", "facebook", "telegram", "email", "copy_link", "other")
NOTE_MAX = 500
SNAPSHOT_SEC = 30
RANGES = (7, 30, 90, 365, 0)          # Days a dashboard may ask for; 0 = all time
TOP = 10                               # rows in each "top" list of the dashboard
TOP_LOCATIONS = 20
REPEAT_OFFENDER_MIN = 2                # Bites removed by an admin
TRENDING_WEIGHTS = {"Likes": 3, "Saves": 2, "Reposts": 5, "Shares": 5, "Comments": 4, "Viewers": 1}
SORTS = ("newest", "oldest", "views", "likes", "comments", "reposts", "shares", "trending")
AUTHOR_SORTS = ("bites", "views", "likes", "shares", "removed", "latest")
STATUSES = ("live", "removed", "deleted", "all")
NOT_GIVEN = "Not given"

# Every batch starts here: what db/bite_admin.sql sets up must be there - our two tables, ours
# to write, and the profile place of BoncUser ours to read.
# (Statements naming a table that does not exist are compiled only when they run, so the THROW
# comes first.)
_SET_UP = """SET NOCOUNT ON;
IF OBJECT_ID(N'dbo.BiteRemovals', N'U') IS NULL OR OBJECT_ID(N'dbo.BiteShares', N'U') IS NULL
   OR ISNULL(HAS_PERMS_BY_NAME(N'dbo.BiteRemovals', N'OBJECT', N'INSERT'), 0) = 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'dbo.BiteShares', N'OBJECT', N'INSERT'), 0) = 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'Location', N'COLUMN'), 0) = 0
   OR ISNULL(HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'CountryCode', N'COLUMN'), 0) = 0
    THROW 50010, 'admin_not_set_up', 1;
"""
_NAME = "NULLIF(LTRIM(RTRIM(CONCAT({u}.FirstName, N' ', {u}.LastName))), N'')"
# The place on the author's profile: Location, else CountryCode when it is letters ("IN", not "+91").
_PLACE = ("COALESCE(NULLIF(LTRIM(RTRIM({u}.Location)), N''), CASE WHEN LTRIM(RTRIM({u}.CountryCode)) LIKE '[A-Za-z]%' "
          "AND LTRIM(RTRIM({u}.CountryCode)) NOT LIKE '%[^A-Za-z]%' THEN UPPER(LTRIM(RTRIM({u}.CountryCode))) END)")

_BITES_SQL = _SET_UP + f"""
SELECT b.BiteId, b.AuthorId, {_NAME.format(u='u')}, b.Title, b.Location, b.SourceType,
       ISNULL(b.Views, 0), ISNULL(b.Likes, 0), ISNULL(b.Saves, 0), ISNULL(b.CommentsCount, 0),
       ISNULL(b.RepostsCount, 0), CAST(ISNULL(b.IsDeleted, 0) AS int), b.CreatedAt, b.DeletedAt,
       ISNULL(s.Shares, 0), CASE WHEN rm.BiteId IS NULL THEN 0 ELSE 1 END, {_PLACE.format(u='u')}
FROM dbo.Bites b
LEFT JOIN dbo.BoncUser u ON u.UserRowId = b.AuthorId
LEFT JOIN (SELECT BiteId, COUNT(*) AS Shares FROM dbo.BiteShares GROUP BY BiteId) s ON s.BiteId = b.BiteId
LEFT JOIN dbo.BiteRemovals rm ON rm.BiteId = b.BiteId;
"""
# The text the language is told from, for Bites not seen before (a Bite's text never changes).
_TEXTS_SQL = """SET NOCOUNT ON;
SELECT BiteId, Title, LEFT(Summary, 400) FROM dbo.Bites WHERE CreatedAt >= %s;
"""
_ACTIVITY_SQL = _SET_UP + """
DECLARE @since datetime2 = %s;
SELECT BiteId, SUM(L), SUM(S), SUM(R), SUM(C), SUM(V), SUM(Sh) FROM (
    SELECT PostId AS BiteId, CASE WHEN Kind = 1 THEN 1 ELSE 0 END AS L, CASE WHEN Kind = 2 THEN 1 ELSE 0 END AS S,
           CASE WHEN Kind = 3 THEN 1 ELSE 0 END AS R, 0 AS C, 0 AS V, 0 AS Sh
    FROM dbo.BiteGlanceReactions WHERE PostType = N'bite' AND CreatedAt >= @since
    UNION ALL SELECT PostId, 0, 0, 0, 1, 0, 0 FROM dbo.BiteGlanceComments
              WHERE PostType = N'bite' AND ISNULL(IsDeleted, 0) = 0 AND CreatedAt >= @since
    UNION ALL SELECT BiteId, 0, 0, 0, 0, 1, 0 FROM dbo.BiteViews WHERE LastViewedAt >= @since
    UNION ALL SELECT BiteId, 0, 0, 0, 0, 0, 1 FROM dbo.BiteShares WHERE CreatedAt >= @since
) a GROUP BY BiteId;
"""
_DETAIL_SQL = _SET_UP + f"""
SELECT b.BiteId, b.AuthorId, {_NAME.format(u='u')}, b.Title, b.Summary, b.Tagline, b.KeyPoints, b.ImageUrl,
       b.Background, b.Font, b.Location, b.SourcePostId, b.SourceType, ISNULL(b.Views, 0), ISNULL(b.Likes, 0),
       ISNULL(b.Saves, 0), ISNULL(b.CommentsCount, 0), ISNULL(b.RepostsCount, 0),
       CAST(ISNULL(b.IsDeleted, 0) AS int), b.CreatedAt, b.DeletedAt, {_PLACE.format(u='u')}
FROM dbo.Bites b LEFT JOIN dbo.BoncUser u ON u.UserRowId = b.AuthorId WHERE b.BiteId = %s;
"""
_DETAIL_REMOVAL_SQL = _SET_UP + f"""
SELECT rm.RemovedBy, {_NAME.format(u='a')}, rm.Reason, rm.Note, rm.RemovedAt
FROM dbo.BiteRemovals rm LEFT JOIN dbo.BoncUser a ON a.UserRowId = rm.RemovedBy WHERE rm.BiteId = %s;
"""
_DETAIL_SHARES_SQL = _SET_UP + """
SELECT Channel, COUNT(*) FROM dbo.BiteShares WHERE BiteId = %s GROUP BY Channel ORDER BY COUNT(*) DESC;
"""
_DETAIL_COMMENTS_SQL = f"""SET NOCOUNT ON;
SELECT TOP 50 c.CommentId, c.UserId, {_NAME.format(u='u')}, c.Comment, c.CreatedAt, CAST(ISNULL(c.IsDeleted, 0) AS int)
FROM dbo.BiteGlanceComments c LEFT JOIN dbo.BoncUser u ON u.UserRowId = c.UserId
WHERE c.PostId = %s AND c.PostType = N'bite' ORDER BY c.CreatedAt DESC;
"""
_SHARE_SQL = _SET_UP + """SET XACT_ABORT ON;
DECLARE @bite uniqueidentifier = %s, @who uniqueidentifier = %s, @channel nvarchar(30) = %s, @new int = 0;
DECLARE @day date = CONVERT(date, SYSUTCDATETIME());
IF NOT EXISTS (SELECT 1 FROM dbo.Bites WHERE BiteId = @bite AND ISNULL(IsDeleted, 0) = 0) THROW 50003, 'bite_not_found', 1;
BEGIN TRANSACTION;
IF NOT EXISTS (SELECT 1 FROM dbo.BiteShares WITH (UPDLOCK, HOLDLOCK)
               WHERE BiteId = @bite AND UserId = @who AND Channel = @channel AND ShareDay = @day)
BEGIN
    INSERT INTO dbo.BiteShares (BiteId, UserId, Channel, ShareDay) VALUES (@bite, @who, @channel, @day);
    SET @new = 1;
END
COMMIT TRANSACTION;
SELECT @new, (SELECT COUNT(*) FROM dbo.BiteShares WHERE BiteId = @bite);
"""
# After the Bite itself is removed (BiteStore.delete): who removed it and why.
_REMOVED_SQL = _SET_UP + """SET XACT_ABORT ON;
DECLARE @bite uniqueidentifier = %s, @admin uniqueidentifier = %s, @reason nvarchar(30) = %s,
        @note nvarchar(500) = %s, @new int = 0;
BEGIN TRANSACTION;
IF NOT EXISTS (SELECT 1 FROM dbo.BiteRemovals WITH (UPDLOCK, HOLDLOCK) WHERE BiteId = @bite)
BEGIN
    INSERT INTO dbo.BiteRemovals (BiteId, RemovedBy, Reason, Note) VALUES (@bite, @admin, @reason, @note);
    SET @new = 1;
END
COMMIT TRANSACTION;
SELECT @new;
"""


class AdminRefused(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field


@dataclass
class BiteRow:
    id: str
    author_id: str | None
    author: str | None
    title: str
    location: str | None
    source_type: str | None
    views: int
    likes: int
    saves: int
    comments: int
    reposts: int
    deleted: bool
    created: datetime | None
    deleted_at: datetime | None
    shares: int
    removed: bool       # taken down by an admin
    profile_location: str | None = None   # the place on the author's profile
    language: str | None = None

    @property
    def place(self) -> str:
        """Where the Bite is from: the place on the Bite, else the author's profile; "" if neither."""
        return " ".join((self.location or "").split()) or " ".join((self.profile_location or "").split())

    @property
    def place_from_profile(self) -> bool:
        return not " ".join((self.location or "").split()) and bool(self.place)

    @property
    def status(self) -> str:
        if self.deleted:
            return "removed" if self.removed else "deleted"
        return "live"


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    return str(value)


def _guid(value) -> str | None:
    return str(value).lower() if value else None


def language_name(code: str | None) -> str:
    return LANGUAGES[code].name if code in LANGUAGES else "Other"


class BiteAdmin:
    def __init__(self, db: DbSettings, connect=None, clock=None, now=None):
        self.store = BiteStore(db, connect=connect, clock=clock)   # its own connection
        self._clock = clock or time.monotonic
        self._now = now or (lambda: datetime.now(timezone.utc).replace(tzinfo=None))
        self._snap: tuple[float, list[BiteRow]] | None = None
        self._activity: dict[int, tuple[float, dict[str, dict[str, int]]]] = {}
        self._langs: dict[str, str | None] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ reading
    def _rows(self) -> list[BiteRow]:
        with self._lock:
            if self._snap and self._clock() - self._snap[0] < SNAPSHOT_SEC:
                return self._snap[1]
            raw = self.store._run(_BITES_SQL, None, all_rows=True) or []
            rows = [BiteRow(id=_guid(r[0]), author_id=_guid(r[1]), author=r[2], title=r[3] or "", location=r[4],
                            source_type=r[5], views=int(r[6]), likes=int(r[7]), saves=int(r[8]),
                            comments=int(r[9]), reposts=int(r[10]), deleted=bool(r[11]), created=r[12],
                            deleted_at=r[13], shares=int(r[14]), removed=bool(r[15]),
                            profile_location=r[16]) for r in raw]
            self._fill_languages(rows)
            self._snap = (self._clock(), rows)
            return rows

    def _fill_languages(self, rows: list[BiteRow]) -> None:
        missing = [r for r in rows if r.id not in self._langs]
        if missing:
            dated = [r.created for r in missing if r.created is not None]
            since = min(dated) if dated and len(dated) == len(missing) else datetime(2000, 1, 1)
            for bite_id, title, summary in self.store._run(_TEXTS_SQL, (since,), all_rows=True) or []:
                found = detect(f"{title or ''}\n{summary or ''}")
                self._langs[_guid(bite_id)] = found.code if found else None
            for r in missing:
                self._langs.setdefault(r.id, None)
        for r in rows:
            r.language = self._langs.get(r.id)

    def _since(self, days: int) -> datetime | None:
        return self._now() - timedelta(days=days) if days else None

    def _activity_in(self, days: int) -> dict[str, dict[str, int]]:
        with self._lock:
            hit = self._activity.get(days)
            if hit and self._clock() - hit[0] < SNAPSHOT_SEC:
                return hit[1]
        since = self._since(days) or datetime(2000, 1, 1)
        out = {}
        for r in self.store._run(_ACTIVITY_SQL, (since,), all_rows=True) or []:
            out[_guid(r[0])] = {"Likes": int(r[1] or 0), "Saves": int(r[2] or 0), "Reposts": int(r[3] or 0),
                                "Comments": int(r[4] or 0), "Viewers": int(r[5] or 0), "Shares": int(r[6] or 0)}
        with self._lock:
            self._activity[days] = (self._clock(), out)
        return out

    def _forget(self) -> None:
        """After a write: the next read sees it."""
        with self._lock:
            self._snap = None
            self._activity.clear()

    def _in_range(self, rows: list[BiteRow], days: int) -> list[BiteRow]:
        since = self._since(days)
        return [r for r in rows if since is None or (r.created is not None and r.created >= since)]

    @staticmethod
    def _score(act: dict[str, int]) -> int:
        return sum(act.get(k, 0) * w for k, w in TRENDING_WEIGHTS.items())

    def _card(self, r: BiteRow, **extra) -> dict:
        """A Bite as the lists show it."""
        return {"BiteId": r.id, "Title": r.title, "Slug": bite_slug(r.title, r.id), "AuthorId": r.author_id,
                "AuthorName": r.author, "Location": r.location, "AuthorLocation": r.profile_location,
                "Place": r.place or None, "Language": r.language,
                "LanguageName": language_name(r.language), "SourceType": r.source_type, "Status": r.status,
                "CreatedAt": _iso(r.created), "DeletedAt": _iso(r.deleted_at), "Views": r.views, "Likes": r.likes,
                "Saves": r.saves, "Comments": r.comments, "Reposts": r.reposts, "Shares": r.shares, **extra}

    def stats(self, days: int) -> dict:
        rows = self._rows()
        posted = self._in_range(rows, days)
        live = [r for r in posted if not r.deleted]
        activity = self._activity_in(days)
        live_all = [r for r in rows if not r.deleted]

        per_author: dict[str, dict] = {}
        for r in live:
            a = per_author.setdefault(r.author_id or "", {"AuthorId": r.author_id, "Name": r.author, "Bites": 0,
                                                          "Views": 0, "Likes": 0, "Shares": 0, "Comments": 0})
            a["Bites"] += 1
            a["Views"] += r.views
            a["Likes"] += r.likes
            a["Shares"] += r.shares + r.reposts
            a["Comments"] += r.comments
        top_authors = sorted(per_author.values(), key=lambda a: (-a["Bites"], -a["Likes"], -a["Views"]))[:TOP]

        langs = Counter(r.language for r in live)
        languages = [{"Code": code, "Name": language_name(code), "Bites": n,
                      "Percent": round(100 * n / len(live), 1) if live else 0.0}
                     for code, n in sorted(langs.items(), key=lambda kv: (-kv[1], kv[0] is None, kv[0] or ""))]

        places: dict[str, list] = {}
        not_given = 0
        for r in live:
            if not r.place:
                not_given += 1
                continue
            entry = places.setdefault(r.place.casefold(), [r.place, 0, 0])
            entry[1] += 1
            entry[2] += r.place_from_profile
        ranked = sorted(places.values(), key=lambda p: (-p[1], p[0]))
        locations = [{"Location": p, "Bites": n, "FromProfile": f} for p, n, f in ranked[:TOP_LOCATIONS]]

        trending = sorted(((self._score(activity[r.id]), r) for r in live_all if r.id in activity),
                          key=lambda sr: (-sr[0], -(sr[1].created or datetime.min).timestamp()))
        trending = [self._card(r, Score=s, Activity=activity[r.id]) for s, r in trending if s > 0][:TOP]

        def top(key):
            ordered = sorted(live, key=lambda r: (-key(r), -(r.created or datetime.min).timestamp()))
            return [self._card(r) for r in ordered if key(r) > 0][:TOP]

        offenders = self._offenders(rows, REPEAT_OFFENDER_MIN)
        return {
            "Range": {"Days": days, "Since": _iso(self._since(days)), "Until": _iso(self._now())},
            "Totals": {
                "Posted": len(posted), "Live": len(live),
                "Removed": sum(1 for r in posted if r.status == "removed"),
                "DeletedByAuthor": sum(1 for r in posted if r.status == "deleted"),
                "Authors": len({r.author_id for r in live}),
                "Views": sum(r.views for r in live), "Likes": sum(r.likes for r in live),
                "Saves": sum(r.saves for r in live), "Comments": sum(r.comments for r in live),
                "Reposts": sum(r.reposts for r in live), "Shares": sum(r.shares for r in live),
                "RepeatOffenders": len(offenders),
            },
            "AllTime": {"Live": len(live_all), "Authors": len({r.author_id for r in live_all})},
            "PerPeriod": self._per_period(posted, days),
            "Languages": languages,
            "Locations": locations,
            "LocationsNotGiven": not_given,
            "LocationsOther": sum(n for _, n, _ in ranked[TOP_LOCATIONS:]),
            "LocationsFromProfile": sum(1 for r in live if r.place_from_profile),
            "TopContributors": top_authors,
            "Trending": trending,
            "MostShared": top(lambda r: r.shares + r.reposts),
            "MostLiked": top(lambda r: r.likes),
            "MostViewed": top(lambda r: r.views),
            "TrendingWeights": TRENDING_WEIGHTS,
        }

    def _per_period(self, posted: list[BiteRow], days: int) -> dict:
        """Bites posted per day (a period of days) or per month (all time)."""
        today = self._now().date()
        if days:
            first = today - timedelta(days=days - 1)
            counts = Counter(r.created.date() for r in posted if r.created)
            points = [{"Period": (first + timedelta(d)).isoformat(), "Bites": counts.get(first + timedelta(d), 0)}
                      for d in range(days)]
            return {"Unit": "day", "Points": points}
        counts = Counter((r.created.year, r.created.month) for r in posted if r.created)
        if not counts:
            return {"Unit": "month", "Points": []}
        y, m = min(counts)
        points = []
        while (y, m) <= (today.year, today.month):
            points.append({"Period": f"{y:04d}-{m:02d}", "Bites": counts.get((y, m), 0)})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return {"Unit": "month", "Points": points}

    def bites(self, *, days: int = 0, status: str = "live", search: str = "", author_id: str | None = None,
              language: str | None = None, location: str | None = None, sort: str = "newest",
              page: int = 1, page_size: int = 25) -> dict:
        rows = self._in_range(self._rows(), days)
        if status != "all":
            rows = [r for r in rows if r.status == status]
        if author_id:
            rows = [r for r in rows if r.author_id == author_id.lower()]
        if language:
            want = None if language.lower() == "other" else language
            rows = [r for r in rows if r.language == want]
        if location:
            if location.casefold() in ("none", NOT_GIVEN.casefold()):
                rows = [r for r in rows if not r.place]
            else:
                key = " ".join(location.split()).casefold()
                rows = [r for r in rows if r.place.casefold() == key]
        needle = search.strip().casefold()
        if needle:
            rows = [r for r in rows if needle in r.title.casefold() or needle in (r.author or "").casefold()
                    or r.id.startswith(needle)]
        activity = self._activity_in(days) if sort == "trending" else {}
        newest = lambda r: (r.created or datetime.min).timestamp()  # noqa: E731
        keys = {
            "newest": lambda r: -newest(r), "oldest": newest,
            "views": lambda r: (-r.views, -newest(r)), "likes": lambda r: (-r.likes, -newest(r)),
            "comments": lambda r: (-r.comments, -newest(r)), "reposts": lambda r: (-r.reposts, -newest(r)),
            "shares": lambda r: (-(r.shares + r.reposts), -newest(r)),
            "trending": lambda r: (-self._score(activity.get(r.id, {})), -newest(r)),
        }
        rows = sorted(rows, key=keys[sort])
        start = (page - 1) * page_size
        items = [self._card(r, **({"Score": self._score(activity.get(r.id, {}))} if sort == "trending" else {}))
                 for r in rows[start:start + page_size]]
        return {"Items": items, "Total": len(rows), "Page": page, "PageSize": page_size}

    def authors(self, *, days: int = 0, sort: str = "bites", search: str = "", page: int = 1,
                page_size: int = 25) -> dict:
        out = list(self._by_author(self._in_range(self._rows(), days)).values())
        needle = search.strip().casefold()
        if needle:
            out = [a for a in out if needle in (a["Name"] or "").casefold() or (a["AuthorId"] or "").startswith(needle)]
        keys = {"bites": lambda a: (-a["Bites"], -a["Likes"]), "views": lambda a: (-a["Views"], -a["Bites"]),
                "likes": lambda a: (-a["Likes"], -a["Bites"]), "shares": lambda a: (-a["Shares"], -a["Bites"]),
                "removed": lambda a: (-a["Removed"], -a["Bites"])}
        if sort == "latest":
            out.sort(key=lambda a: a["LastBiteAt"] or "", reverse=True)
        else:
            out.sort(key=keys[sort])
        start = (page - 1) * page_size
        return {"Items": out[start:start + page_size], "Total": len(out), "Page": page, "PageSize": page_size}

    @staticmethod
    def _by_author(rows: list[BiteRow]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        last: dict[str, datetime] = {}
        for r in rows:
            a = out.setdefault(r.author_id or "", {
                "AuthorId": r.author_id, "Name": r.author, "Bites": 0, "Removed": 0, "DeletedByAuthor": 0,
                "Views": 0, "Likes": 0, "Comments": 0, "Reposts": 0, "Shares": 0,
                "LastBiteAt": None, "Languages": Counter()})
            if r.status == "live":
                a["Bites"] += 1
                a["Views"] += r.views
                a["Likes"] += r.likes
                a["Comments"] += r.comments
                a["Reposts"] += r.reposts
                a["Shares"] += r.shares
                a["Languages"][language_name(r.language)] += 1
            elif r.status == "removed":
                a["Removed"] += 1
            else:
                a["DeletedByAuthor"] += 1
            if r.created and (r.author_id not in last or r.created > last[r.author_id]):
                last[r.author_id] = r.created
                a["LastBiteAt"] = _iso(r.created)
        for a in out.values():
            a["Languages"] = dict(a["Languages"].most_common())
        return out

    def _offenders(self, rows: list[BiteRow], minimum: int) -> list[dict]:
        found = [a for a in self._by_author(rows).values() if a["Removed"] >= minimum]
        return sorted(found, key=lambda a: (-a["Removed"], -(a["DeletedByAuthor"]), a["Name"] or ""))

    def offenders(self, minimum: int = REPEAT_OFFENDER_MIN) -> dict:
        items = self._offenders(self._rows(), minimum)
        return {"Items": items, "Total": len(items), "Min": minimum}

    def bite(self, bite_id: str) -> dict:
        row = self.store._run(_DETAIL_SQL, (bite_id,))
        if not row:
            raise AdminRefused(404, "bite_not_found", "Bite not found.")
        try:
            key_points = json.loads(row[6]) if row[6] else []
        except ValueError:
            key_points = [row[6]]
        rm = self.store._run(_DETAIL_REMOVAL_SQL, (bite_id,))
        removal = ({"RemovedBy": _guid(rm[0]), "RemovedByName": rm[1], "Reason": rm[2], "Note": rm[3],
                    "RemovedAt": _iso(rm[4])} if rm else None)
        shares = {str(c): int(n) for c, n in self.store._run(_DETAIL_SHARES_SQL, (bite_id,), all_rows=True) or []}
        try:
            comments = [{"CommentId": _guid(c[0]), "UserId": _guid(c[1]), "UserName": c[2], "Comment": c[3],
                         "CreatedAt": _iso(c[4]), "IsDeleted": bool(c[5])}
                        for c in self.store._run(_DETAIL_COMMENTS_SQL, (bite_id,), all_rows=True) or []]
        except Exception as e:  # noqa: BLE001 - the comments are a nice-to-have on this page
            log.warning("admin: comments of %s: %s", bite_id, type(e).__name__)
            comments = None
        lang = detect(f"{row[3] or ''}\n{row[4] or ''}")
        deleted = bool(row[18])
        removed = removal is not None
        bid = _guid(row[0])
        author_id = _guid(row[1])
        author = self._by_author([r for r in self._rows() if r.author_id == author_id]).get(author_id or "", {})
        return {
            "BiteId": bid, "Title": row[3], "Summary": row[4], "Tagline": row[5], "KeyPoints": key_points,
            "ImageUrl": row[7], "Background": row[8], "Font": row[9], "Location": row[10],
            "SourcePostId": _guid(row[11]), "SourceType": row[12], "Slug": bite_slug(row[3] or "", bid),
            "Language": lang.code if lang else None, "LanguageName": language_name(lang.code if lang else None),
            "Status": ("removed" if removed else "deleted") if deleted else "live",
            "CreatedAt": _iso(row[19]), "DeletedAt": _iso(row[20]),
            "Views": int(row[13]), "Likes": int(row[14]), "Saves": int(row[15]), "Comments": int(row[16]),
            "Reposts": int(row[17]), "Shares": sum(shares.values()), "SharesByChannel": shares,
            "Removal": removal,
            "RecentComments": comments,
            "Author": {"AuthorId": author_id, "Name": row[2], "Location": row[21], "Bites": author.get("Bites", 0),
                       "Removed": author.get("Removed", 0),
                       "RepeatOffender": author.get("Removed", 0) >= REPEAT_OFFENDER_MIN},
        }

    # ------------------------------------------------------------------ writing
    def share(self, bite_id: str, member_id: str, channel: str) -> dict:
        new, total = self.store._run(_SHARE_SQL, (bite_id, member_id, channel))
        if new:
            self._forget()
        return {"BiteId": bite_id, "Channel": channel, "Counted": bool(new), "Shares": int(total)}

    def remove(self, bite_id: str, admin_id: str, reason: str, note: str | None) -> dict:
        """Take a Bite down: the backend's soft delete (as the author's delete), then a row in
        dbo.BiteRemovals says who and why."""
        self.store.delete(admin_id, bite_id, admin=True)
        self._forget()
        try:
            self.store._run(_REMOVED_SQL, (bite_id, admin_id, reason, note))
        except Exception as e:  # noqa: BLE001 - the Bite is down; only the record of why is missing
            log.exception("admin: bite %s removed, but who and why could not be kept", bite_id)
            return {"BiteId": bite_id, "Status": "removed",
                    "Warning": f"The Bite is removed, but the reason could not be saved ({type(e).__name__})."}
        log.warning("bite %s removed by admin %s (%s)", bite_id, admin_id, reason)
        return {"BiteId": bite_id, "Status": "removed", "Reason": reason}

def parse_days(value, default: int = 30) -> int:
    if value in (None, ""):
        return default
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise AdminRefused(400, "invalid_field", f"Days must be one of {', '.join(map(str, RANGES))} (0 = all time).", "Days")
    if days not in RANGES:
        raise AdminRefused(400, "invalid_field", f"Days must be one of {', '.join(map(str, RANGES))} (0 = all time).", "Days")
    return days
