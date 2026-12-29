"""Saving a Bite straight into the BONC SQL Server database (POST /v1/bite/draft/save).

Written to store a Bite exactly as the backend's own POST /api/bites does (Bites-Glance-API.md,
section 6, and the Staging data read 2026-12-15):

    dbo.Bites          one row. BiteId is made here (the column has no default); counters,
                       IsDeleted and CreatedAt come from the column defaults. KeyPoints is a JSON
                       list, or NULL when there are none. TaglineStyle/X/Y only with a Tagline;
                       X and Y are decimal(4,3), -1 to 1.
    dbo.Hashtags       one shared row per tag, lower case without "#"; UsageCount + 1 per use.
                       No unique index on Name, so the lookup holds a range lock (UPDLOCK,
                       HOLDLOCK): two Bites saving the same new tag at once cannot make it twice.
    dbo.HashtagUsages  one row per tag of the Bite, EntityType 'bite'.

Everything is one transaction: a Bite is saved whole or not at all.

@mentions (MentionUserIds, since 23 Dec): each mentioned active member is recorded in
BiteGlanceMentions and gets the backend's TagMention bell row ("{Name} mentioned you in a Bite"),
in the same transaction - only once the login may (db/bite_alerts_bell.sql); before that they are
skipped and the save goes on. `Mentions` (handles) are not resolved: send the ids.

Layout (since 29 Dec): where the card shows the image and the key points (app/bite_layout.py),
one row in our own dbo.BiteLayouts (db/bite_layout.sql) in the same transaction - only once the
login may; before that the Bite is saved without it and the answer's Layout is null. The card's
own pieces (Style, Tag, Callout, Comparison / Steps) go in the columns db/bite_card.sql adds:
before that only the positions are saved, and the answer's Layout has no pieces.

Deleting (BiteStore.delete) is the backend's soft delete: IsDeleted = 1 and DeletedAt, only by
the author or an admin. Nothing else of a saved Bite is ever changed.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app import bite_layout
from app.bite_slug import bite_slug
from app.config import DbSettings
from app.textlen import length

log = logging.getLogger("bite.store")

TITLE_MAX = 150
SUMMARY_MAX = 750            # the Bite rule (app/textlen.py): spaces not counted
TAGLINE_MAX = 60
KEY_POINTS_MAX = 3
KEY_POINT_MAX = 100
IMAGE_URL_MAX = 1000
LOCATION_MAX = 200
HASHTAGS_MAX = 30
MENTIONS_MAX = 20   # MentionUserIds per Bite
HASHTAG_MAX = 100
TAGLINE_STYLES = ("sunny", "light", "dark", "brand")
# The app's four themes (Dec 2026; midnight is its default), then the six older names: old Bites
# and older app builds still send them. Kept as sent: the web and app draw each name.
BACKGROUNDS = ("creative", "classic", "editorial", "midnight", "ocean", "sunset", "forest", "royal", "teal", "night")
FONTS = ("serif", "mono", "hand", "casual", "condensed")
# What a SourceType may be called -> where the source is looked for: "Article" = dbo.Articles, then
# dbo.NetworkArticles; "Quick BONC" = dbo.Posts, then dbo.GroupPosts. What is STORED comes from the
# table the source was found in: Article, NetworkArticle (since 17 Dec; was Article) or Quick BONC.
SOURCE_TYPES = {"article": "Article", "networkarticle": "Article", "network_article": "Article",
                "quick bonc": "Quick BONC", "quickbonc": "Quick BONC", "post": "Quick BONC",
                "group_post": "Quick BONC", "grouppost": "Quick BONC"}
_HASHTAG_IN_TEXT = re.compile(r"#([\wऀ-෿]+)", re.UNICODE)


class SaveRefused(Exception):
    def __init__(self, status: int, message: str, field: str | None = None, code: str = "invalid_field"):
        super().__init__(message)
        self.status, self.message, self.field, self.code = status, message, field, code


def _units(text: str) -> int:
    """Length as SQL Server's nvarchar counts it: UTF-16 code units, spaces included."""
    return len(text.encode("utf-16-le")) // 2


def _text(body: dict, name: str) -> str | None:
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SaveRefused(400, f"{name} must be text.", name)
    return value.strip() or None


def _choice(body: dict, name: str, allowed: tuple) -> str | None:
    value = _text(body, name)
    if value is None:
        return None
    if value.lower() not in allowed:
        raise SaveRefused(400, f"{name} must be one of: {', '.join(allowed)}.", name)
    return value.lower()


def _position(body: dict, name: str) -> Decimal | None:
    value = body.get(name)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SaveRefused(400, f"{name} must be a number between -1 and 1.", name)
    if not -1 <= value <= 1:
        raise SaveRefused(400, f"{name} must be between -1 and 1.", name)
    return Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _guid(value, name: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise SaveRefused(400, f"{name} must be a GUID.", name) from None


@dataclass
class BiteRow:
    title: str
    summary: str
    tagline: str | None = None
    tagline_style: str | None = None
    tagline_x: Decimal | None = None
    tagline_y: Decimal | None = None
    key_points: list[str] = field(default_factory=list)
    image_url: str | None = None
    background: str | None = None
    font: str | None = None
    location: str | None = None
    hashtags: list[str] = field(default_factory=list)
    source_post_id: str | None = None
    source_type: str | None = None   # Article | Quick BONC | None: look in articles, then posts
    bite_id: str | None = None       # reserved by the create call (BitePost.BiteId); None: a new one
    mention_ids: list[str] = field(default_factory=list)   # MentionUserIds, lower case, no repeats
    layout: dict | None = None       # {"Image": ..., "KeyPoints": ...} (app/bite_layout.py), or None


def parse(body: dict) -> BiteRow:
    """The request, checked by the backend's rules and with its messages. Raises SaveRefused."""
    title = _text(body, "Title")
    if not title:
        raise SaveRefused(400, "Title is required.", "Title")
    if _units(title) > TITLE_MAX:
        raise SaveRefused(400, f"Title can be at most {TITLE_MAX} characters.", "Title")
    summary = _text(body, "Summary")
    if not summary:
        raise SaveRefused(400, "Summary is required.", "Summary")
    if length(summary) > SUMMARY_MAX:
        raise SaveRefused(400, f"Summary can be at most {SUMMARY_MAX} characters.", "Summary")
    tagline = _text(body, "Tagline")
    if tagline and _units(tagline) > TAGLINE_MAX:
        raise SaveRefused(400, f"Tagline can be at most {TAGLINE_MAX} characters.", "Tagline")
    style = _choice(body, "TaglineStyle", TAGLINE_STYLES)
    x, y = _position(body, "TaglineX"), _position(body, "TaglineY")

    points = body.get("KeyPoints") or []
    if not isinstance(points, list) or not all(isinstance(p, str) for p in points):
        raise SaveRefused(400, "KeyPoints must be a list of text.", "KeyPoints")
    points = [p.strip() for p in points if p.strip()]
    if len(points) > KEY_POINTS_MAX:
        raise SaveRefused(400, f"A Bite can have at most {KEY_POINTS_MAX} key points.", "KeyPoints")
    if any(_units(p) > KEY_POINT_MAX for p in points):
        raise SaveRefused(400, f"A key point can be at most {KEY_POINT_MAX} characters.", "KeyPoints")

    image = _text(body, "ImageUrl")
    if image:
        if not (image.lower().startswith(("https://", "http://")) or image.startswith("/uploads/")):
            raise SaveRefused(400, "ImageUrl must be an uploaded photo path or an https link.", "ImageUrl")
        if len(image) > IMAGE_URL_MAX:
            raise SaveRefused(400, "ImageUrl is too long.", "ImageUrl")
    location = _text(body, "Location")
    if location and _units(location) > LOCATION_MAX:
        raise SaveRefused(400, f"Location can be at most {LOCATION_MAX} characters.", "Location")

    given = body.get("Hashtags") or []
    if not isinstance(given, list) or not all(isinstance(t, str) for t in given):
        raise SaveRefused(400, "Hashtags must be a list of text.", "Hashtags")
    tags: list[str] = []
    for raw in [*given, *_HASHTAG_IN_TEXT.findall(summary)]:   # #words in the Summary count too
        tag = raw.strip().lstrip("#").strip().lower()
        if not tag:
            continue
        if _units(tag) > HASHTAG_MAX:
            raise SaveRefused(400, f"A hashtag can be at most {HASHTAG_MAX} characters.", "Hashtags")
        if tag not in tags:
            tags.append(tag)
    if len(tags) > HASHTAGS_MAX:
        raise SaveRefused(400, f"At most {HASHTAGS_MAX} hashtags.", "Hashtags")

    bite_id = _guid(body.get("BiteId"), "BiteId")
    raw_mentions = body.get("MentionUserIds") or []
    if not isinstance(raw_mentions, list):
        raise SaveRefused(400, "MentionUserIds must be a list of member ids.", "MentionUserIds")
    mention_ids: list[str] = []
    for value in raw_mentions:
        member = _guid(value, "MentionUserIds")
        if member and member not in mention_ids:
            mention_ids.append(member)
    if len(mention_ids) > MENTIONS_MAX:
        raise SaveRefused(400, f"At most {MENTIONS_MAX} mentions.", "MentionUserIds")
    try:
        layout = bite_layout.parse(body.get("Layout"))
    except ValueError as e:
        raise SaveRefused(400, str(e), "Layout") from None
    source_id = _guid(body.get("SourcePostId"), "SourcePostId")
    source_type = None
    raw_type = _text(body, "SourceType")
    if source_id and raw_type:
        source_type = SOURCE_TYPES.get(raw_type.lower())
        if source_type is None:
            raise SaveRefused(400, "SourceType must be Article or Quick BONC.", "SourceType")
    return BiteRow(title=title, summary=summary, tagline=tagline,
                   tagline_style=style if tagline else None,
                   tagline_x=x if tagline else None, tagline_y=y if tagline else None,
                   key_points=points, image_url=image, background=_choice(body, "Background", BACKGROUNDS),
                   font=_choice(body, "Font", FONTS), location=location, hashtags=tags,
                   source_post_id=source_id, source_type=source_type, bite_id=bite_id,
                   mention_ids=mention_ids, layout=layout)


# One batch, one trip to the database: the checks, then the Bite and its hashtags in one
# transaction (XACT_ABORT: any error undoes all of it). Errors 50001/50002 are its own refusals.
# The hashtag statements are left out when the Bite has none.
_SAVE_SQL = """
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @bite uniqueidentifier = %s, @author uniqueidentifier = %s, @src uniqueidentifier = %s, @kind nvarchar(20) = %s;
DECLARE @srcType nvarchar(20) = NULL, @srcAuthor uniqueidentifier = NULL, @srcSlug nvarchar(400) = NULL;
DECLARE @srcTable sysname = NULL, @linked bit = 0;
IF NOT EXISTS (SELECT 1 FROM dbo.BoncUser WHERE UserRowId = @author AND ISNULL(IsActive, 1) = 1 AND ISNULL(IsDeleted, 0) = 0)
    THROW 50001, 'member_not_active', 1;
IF EXISTS (SELECT 1 FROM dbo.Bites WHERE BiteId = @bite) THROW 50005, 'bite_already_saved', 1;
IF @src IS NOT NULL
BEGIN
    IF @kind IS NULL OR @kind = N'Article'
    BEGIN
        SELECT TOP 1 @srcAuthor = UserId, @srcType = N'Article', @srcSlug = Slug, @srcTable = N'Articles' FROM dbo.Articles WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0;
        IF @srcType IS NULL
            SELECT TOP 1 @srcAuthor = UserId, @srcType = N'NetworkArticle', @srcSlug = Slug, @srcTable = N'NetworkArticles' FROM dbo.NetworkArticles WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0;
    END
    IF @srcType IS NULL AND (@kind IS NULL OR @kind = N'Quick BONC')
    BEGIN
        SELECT TOP 1 @srcAuthor = UserRowId, @srcType = N'Quick BONC', @srcTable = N'Posts' FROM dbo.Posts WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0;
        IF @srcType IS NULL
            SELECT TOP 1 @srcAuthor = UserId, @srcType = N'Quick BONC', @srcTable = N'GroupPosts' FROM dbo.GroupPosts WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0;
    END
    IF @srcType IS NULL THROW 50002, 'source_not_found', 1;
END
DECLARE @tags TABLE (Name nvarchar(100) COLLATE DATABASE_DEFAULT NOT NULL PRIMARY KEY);
{tags_insert}
DECLARE @mentioned TABLE (UserId uniqueidentifier NOT NULL PRIMARY KEY);
{mentions_insert}
DECLARE @notified int = 0, @laidOut int = 0;
DECLARE @created TABLE (CreatedAt datetime2);
BEGIN TRANSACTION;
INSERT INTO dbo.Bites (BiteId, AuthorId, Title, Summary, Tagline, TaglineStyle, TaglineX, TaglineY, KeyPoints,
                       ImageUrl, Background, Font, Location, SourcePostId, SourceType, SourceAuthorId)
OUTPUT INSERTED.CreatedAt INTO @created
VALUES (@bite, @author, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, @src, @srcType, @srcAuthor);
{tags_write}
IF @srcTable IS NOT NULL AND {can_link}
BEGIN
    DECLARE @link nvarchar(500) = N'UPDATE dbo.' + QUOTENAME(@srcTable) + N' SET BiteId = @b WHERE Id = @s;';
    EXEC sp_executesql @link, N'@b uniqueidentifier, @s uniqueidentifier', @bite, @src;
    SET @linked = 1;
    IF {can_flag}
    BEGIN
        -- Bites = {{"BiteId":"<id>"}}: the backend sends Bites on as JSON (a bare id comes out null).
        -- Not where Bites holds the old feature's generated Bite; IsBite is never read.
        DECLARE @json nvarchar(100) = N'{{"BiteId":"' + LOWER(CONVERT(nvarchar(36), @bite)) + N'"}}';
        SET @link = N'UPDATE dbo.' + QUOTENAME(@srcTable) + N' SET IsBite = 1, Bites = @j'
            + N' WHERE Id = @s AND (Bites IS NULL OR ' + {our_id} + N' IS NOT NULL);';
        EXEC sp_executesql @link, N'@j nvarchar(100), @s uniqueidentifier', @json, @src;
    END
END
{mentions_write}
{layout_write}
{finish};
SELECT CreatedAt, @srcType, @srcAuthor, @srcSlug, @linked, @notified, @laidOut FROM @created;
"""
# @mentions: each active member named in MentionUserIds (not the author) is recorded the way the
# backend does (BiteGlanceMentions, PostType 'bite') and gets its TagMention bell row. Only once
# the login may (db/bite_alerts_bell.sql): before that it is skipped and the save goes on.
_MENTIONS_WRITE = """
IF HAS_PERMS_BY_NAME(N'dbo.BiteGlanceMentions', N'OBJECT', N'INSERT') = 1
   AND HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'INSERT') = 1
   AND HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'FirstName', N'COLUMN') = 1
   AND HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'LastName', N'COLUMN') = 1
BEGIN
    DELETE m FROM @mentioned m
    WHERE m.UserId = @author
       OR NOT EXISTS (SELECT 1 FROM dbo.BoncUser u WHERE u.UserRowId = m.UserId
                      AND ISNULL(u.IsActive, 1) = 1 AND ISNULL(u.IsDeleted, 0) = 0);
    INSERT INTO dbo.BiteGlanceMentions (PostId, UserId, PostType, CreatedAt)
    SELECT @bite, m.UserId, N'bite', SYSUTCDATETIME() FROM @mentioned m;
    INSERT INTO dbo.Notifications (NotificationId, RecipientUserRowId, NotificationType, Category, ActorUserRowId,
                                   EntityType, EntityId, Title, Body, IsEmailSent, IsRead, CreatedAt)
    SELECT NEWID(), m.UserId, N'TagMention', N'Composite', @author, N'Bite', @bite,
           LEFT(a.Name + N' mentioned you in a Bite', 500), LEFT(b.Title, 2000), 0, 0, SYSUTCDATETIME()
    FROM @mentioned m
    CROSS JOIN (SELECT COALESCE(NULLIF(LTRIM(RTRIM(CONCAT(FirstName, N' ', LastName))), N''), N'Someone') AS Name
                FROM dbo.BoncUser WHERE UserRowId = @author) a
    CROSS JOIN (SELECT Title FROM dbo.Bites WHERE BiteId = @bite) b;
    SET @notified = @@ROWCOUNT;
END
"""
# The card's layout, in our own table (db/bite_layout.sql). HAS_PERMS_BY_NAME is NULL while the
# table is missing, so before the script this is skipped (the INSERT is never compiled against a
# table that isn't there: deferred name resolution) and the Bite is saved without it.
# The card's own columns (db/bite_card.sql) are written only once they exist: named in dynamic SQL,
# as a batch naming a missing column fails to compile. @laidOut: 0 not saved, 1 the positions
# only, 2 with the card's pieces.
_LAYOUT_WRITE = """
IF HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'INSERT') = 1
BEGIN
    DECLARE @layCard int = CASE WHEN COL_LENGTH(N'dbo.BiteLayouts', N'Style') IS NOT NULL THEN 1 ELSE 0 END;
    -- KeyPoints "middle" is allowed by the same script that adds the card's columns: before it, start.
    DECLARE @layKp nvarchar(10) = %s;
    IF @layCard = 0 AND @layKp = N'middle' SET @layKp = N'start';
    DECLARE @lay nvarchar(600) = N'INSERT INTO dbo.BiteLayouts (BiteId, ImagePosition, KeyPointsPosition'
        + CASE WHEN @layCard = 1
               THEN N', Style, Tag, CalloutLabel, CalloutText, Blocks) VALUES (@b, @i, @k, @st, @tg, @cl, @ct, @bl);'
               ELSE N') VALUES (@b, @i, @k);' END;
    EXEC sp_executesql @lay, N'@b uniqueidentifier, @i nvarchar(10), @k nvarchar(10), @st nvarchar(12), @tg nvarchar(40), @cl nvarchar(30), @ct nvarchar(200), @bl nvarchar(2000)',
         @bite, %s, @layKp, %s, %s, %s, %s, %s;
    SET @laidOut = 1 + @layCard;
END
"""
# A tag already in dbo.Hashtags (the oldest row of that name, as there is no unique index) is
# counted once more; a new one is added with 1. Range locks keep two saves from adding it twice.
_TAGS_WRITE = """
UPDATE dbo.Hashtags SET UsageCount = UsageCount + 1
WHERE Id IN (SELECT MIN(x.Id) FROM dbo.Hashtags x WITH (UPDLOCK, HOLDLOCK) JOIN @tags t ON x.Name = t.Name GROUP BY t.Name);
INSERT INTO dbo.Hashtags (Name, UsageCount)
SELECT t.Name, 1 FROM @tags t
WHERE NOT EXISTS (SELECT 1 FROM dbo.Hashtags x WITH (UPDLOCK, HOLDLOCK) WHERE x.Name = t.Name);
INSERT INTO dbo.HashtagUsages (HashtagId, EntityType, EntityId)
SELECT MIN(x.Id), 'bite', @bite FROM dbo.Hashtags x JOIN @tags t ON x.Name = t.Name GROUP BY t.Name;
"""
# Deleting: only a live Bite, only by its author (or an admin); the UPDATE's own condition
# makes two deletes at once harmless - the second finds nothing to change.
_DELETE_SQL = """
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @bite uniqueidentifier = %s, @member uniqueidentifier = %s, @admin bit = %s, @owner uniqueidentifier;
DECLARE @src uniqueidentifier, @next uniqueidentifier, @srcTable sysname, @link nvarchar(500), @nextJson nvarchar(100);
SELECT @owner = AuthorId, @src = SourcePostId FROM dbo.Bites WHERE BiteId = @bite AND IsDeleted = 0;
IF @owner IS NULL THROW 50003, 'bite_not_found', 1;
IF @owner <> @member AND @admin = 0 THROW 50004, 'not_the_author', 1;
BEGIN TRANSACTION;
UPDATE dbo.Bites SET IsDeleted = 1, DeletedAt = SYSUTCDATETIME() WHERE BiteId = @bite AND IsDeleted = 0;
IF @@ROWCOUNT = 0 THROW 50003, 'bite_not_found', 1;
IF @src IS NOT NULL
BEGIN
    SELECT TOP 1 @next = b.BiteId FROM dbo.Bites b JOIN dbo.BoncUser u ON u.UserRowId = b.AuthorId
    WHERE b.SourcePostId = @src AND b.IsDeleted = 0 AND ISNULL(u.IsActive, 1) = 1 AND ISNULL(u.IsDeleted, 0) = 0
    ORDER BY b.CreatedAt DESC;
    SET @nextJson = CASE WHEN @next IS NULL THEN NULL ELSE N'{"BiteId":"' + LOWER(CONVERT(nvarchar(36), @next)) + N'"}' END;
    DECLARE @tables TABLE (Name sysname NOT NULL PRIMARY KEY);
    INSERT INTO @tables VALUES (N'Articles'), (N'NetworkArticles'), (N'Posts'), (N'GroupPosts');
    WHILE EXISTS (SELECT 1 FROM @tables)
    BEGIN
        SELECT TOP 1 @srcTable = Name FROM @tables;
        DELETE FROM @tables WHERE Name = @srcTable;
        IF {can_link}
        BEGIN
            -- only where it still points at this Bite; ids are unique across the four tables
            SET @link = N'UPDATE dbo.' + QUOTENAME(@srcTable) + N' SET BiteId = @n WHERE Id = @s AND BiteId = @b;';
            EXEC sp_executesql @link, N'@n uniqueidentifier, @s uniqueidentifier, @b uniqueidentifier', @next, @src, @bite;
            IF {can_flag}
            BEGIN
                -- only where Bites still names this Bite (never the old feature's JSON)
                SET @link = N'UPDATE dbo.' + QUOTENAME(@srcTable)
                    + N' SET IsBite = CASE WHEN @n IS NULL THEN 0 ELSE 1 END, Bites = @j'
                    + N' WHERE Id = @s AND ' + {our_id} + N' = @b;';
                EXEC sp_executesql @link, N'@n uniqueidentifier, @j nvarchar(100), @s uniqueidentifier, @b uniqueidentifier',
                                   @next, @nextJson, @src, @bite;
            END
        END
    END
END
COMMIT TRANSACTION;
SELECT 1;
"""
# The source's own row carries the BiteId of its newest live Bite (Articles, NetworkArticles,
# Posts .BiteId; GroupPosts has none - asked for by the site team, 18 Dec). Written only where the
# column exists and this login may write it (db/bite_source_link.sql adds both), so the service
# runs before and after that script alike. The column has to be named in dynamic SQL: a batch
# naming a missing column fails to compile.
#
# The backend's feed does not send that new column, but it does send each article's old
# IsBite / Bites fields (from an earlier Bite feature, unused: false/NULL on every article on
# 18 Dec). So on Articles and NetworkArticles the same update also sets IsBite = 1 and
# Bites = {"BiteId":"<id>"} (JSON: the backend parses Bites and sends it on as an object, so a
# bare id came out null - tried on Staging, 18 Dec), and a delete moves or clears them. The
# backend's article lists (/api/Article/GetAllArticles, /api/NetworkArticle/GetAll) send both;
# its mixed feed and slug detail always send false/null. db/bite_feed_flag.sql grants and backfills.
# Posts have no such fields. BiteStatus / BiteError are left alone, and so is a Bites value that
# is not empty and not a BiteId: the old feature stored its generated Bite there as JSON
# ({"Headline": ...}; 19 such articles on Staging, none on Prod, 18 Dec).
_CAN_LINK = ("COL_LENGTH(N'dbo.' + @srcTable, N'BiteId') IS NOT NULL"
             " AND HAS_PERMS_BY_NAME(N'dbo.' + @srcTable, N'OBJECT', N'UPDATE', N'BiteId', N'COLUMN') = 1"
             " AND HAS_PERMS_BY_NAME(N'dbo.' + @srcTable, N'OBJECT', N'SELECT', N'BiteId', N'COLUMN') = 1")
_CAN_FLAG = ("COL_LENGTH(N'dbo.' + @srcTable, N'IsBite') IS NOT NULL"
             " AND COL_LENGTH(N'dbo.' + @srcTable, N'Bites') IS NOT NULL"
             " AND HAS_PERMS_BY_NAME(N'dbo.' + @srcTable, N'OBJECT', N'UPDATE', N'IsBite', N'COLUMN') = 1"
             " AND HAS_PERMS_BY_NAME(N'dbo.' + @srcTable, N'OBJECT', N'UPDATE', N'Bites', N'COLUMN') = 1"
             " AND HAS_PERMS_BY_NAME(N'dbo.' + @srcTable, N'OBJECT', N'SELECT', N'Bites', N'COLUMN') = 1")
# The BiteId a Bites value names, or NULL: {"BiteId":"<id>"}, or a bare id (written 18 Dec before
# the JSON form). The old feature's {"Headline": ...} names none. As text for the dynamic SQL.
# CASE, not AND: JSON_VALUE fails on text that is not JSON, and AND may evaluate it anyway.
_OUR_ID = ("N'COALESCE(TRY_CONVERT(uniqueidentifier, CASE WHEN ISJSON(Bites) = 1 THEN JSON_VALUE(Bites, ''$.BiteId'') END),"
           " TRY_CONVERT(uniqueidentifier, Bites))'")
_DELETE_SQL = (_DELETE_SQL.replace("{can_link}", _CAN_LINK).replace("{can_flag}", _CAN_FLAG)
               .replace("{our_id}", _OUR_ID))

# The batches' own refusals (THROW 5000x) -> (HTTP status, the backend's message, field).
_REFUSALS = {
    "member_not_active": (403, "This member cannot post Bites (not found or not active).", None),
    "source_not_found": (404, "The original post or article was not found.", "SourcePostId"),
    "bite_not_found": (404, "Bite not found.", None),
    "not_the_author": (403, "Only the author can delete this Bite.", None),
    "bite_already_saved": (409, "This Bite has already been posted.", "BiteId"),
    # Two saves of one BiteId at the same moment: both pass the check, the key refuses the second.
    "PK_Bites": (409, "This Bite has already been posted.", "BiteId"),
    # The admin module (app/bite_admin.py)
    "admin_not_set_up": (503, "The Bites admin module is not set up on this database yet: run "
                         "db/bite_admin.sql once in SSMS.", None),
    # Marking notifications read (app/notifications.py)
    "notifications_not_set_up": (503, "Marking notifications as read is not set up on this database yet: run "
                                 "db/bite_notifications.sql once in SSMS.", None),
}
_REFUSAL_CODES = {"PK_Bites": "bite_already_saved"}
IDLE_RECONNECT_SEC = 300   # a connection unused this long is opened again rather than trusted


# GET /v1/bite/source/{id} and BitePost.SourceSlug: the Bite's source and its slug. The backend's
# Bite APIs send SourcePostId but no slug (dbo.Bites has no slug column, and its Entity Framework
# model is not ours to change), and the site opens an article only by its slug. Reads only the
# columns the save already reads (db grants: Id, Slug, IsDeleted).
_SOURCE_SQL = """
SET NOCOUNT ON;
DECLARE @src uniqueidentifier = %s;
SELECT TOP 1 Kind, Slug FROM (
    SELECT 1 AS o, N'Article' AS Kind, Slug FROM dbo.Articles WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0
    UNION ALL SELECT 2, N'NetworkArticle', Slug FROM dbo.NetworkArticles WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0
    UNION ALL SELECT 3, N'Quick BONC', NULL FROM dbo.Posts WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0
    UNION ALL SELECT 4, N'Quick BONC', NULL FROM dbo.GroupPosts WHERE Id = @src AND ISNULL(IsDeleted, 0) = 0
) s ORDER BY o;
"""
SOURCE_CACHE_SEC = 600
SOURCE_CACHE_MAX = 5000

# GET /v1/bite/slug/<slug>: the live Bites whose BiteId starts with the slug's last 8 characters
# (app/bite_slug.py), newest first. A GUID's text can't be range-searched, so this reads every
# row's id: fine at thousands of Bites; with many more, a computed, indexed column would do it.
_BY_ID_START_SQL = """
SET NOCOUNT ON;
SELECT TOP 20 BiteId, Title FROM dbo.Bites
WHERE CONVERT(char(36), BiteId) LIKE %s AND ISNULL(IsDeleted, 0) = 0
ORDER BY CreatedAt DESC;
"""
SLUG_CACHE_SEC = 120

# GET /v1/bites/layouts and the Layout of GET /v1/bites/{id}: the layouts of these Bites, as one
# JSON text of their rows. `SELECT *` and FOR JSON: the same batch reads the table before and
# after db/bite_card.sql adds the card's columns (a missing column would not compile). Before
# db/bite_layout.sql (no table, or no right to read it) the answer is NULL: every Bite is then
# the standard card, as before.
_LAYOUTS_SQL = """
SET NOCOUNT ON;
IF HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'SELECT') = 1
    SELECT (SELECT * FROM dbo.BiteLayouts WHERE BiteId IN ({ids}) FOR JSON PATH);
ELSE
    SELECT CAST(NULL AS nvarchar(max));
"""
# A layout never changes once saved, so a found one is kept long; "none" is asked again sooner, as
# a Bite saved by another copy of the service, or the table made later, would then show up.
LAYOUT_CACHE_SEC = 600
NO_LAYOUT_CACHE_SEC = 60
LAYOUT_CACHE_MAX = 20000


class BiteStore:
    """Writes Bites. Keeps ONE connection open between saves and sends each save as one batch:
    from a laptop in India a connect costs 3-5 s and every trip 0.1-0.9 s (measured 2026-12-15),
    so the first version (a connect + ~15 trips per save) took 17 s. Saves take turns on it."""

    def __init__(self, db: DbSettings, connect=None, clock=None):
        import time
        self.db = db
        self._connect = connect or self._pymssql
        self._clock = clock or time.monotonic
        self._widths: dict[str, int] | None = None
        self._sources: dict[str, tuple[float, tuple[str, str | None]]] = {}
        self._by_start: dict[str, tuple[float, list[tuple[str, str]]]] = {}
        self._layouts: dict[str, tuple[float, dict | None]] = {}
        self._conn = None
        self._used = 0.0
        self._lock = threading.Lock()

    def _pymssql(self):
        import pymssql   # only needed when the database is configured
        return pymssql.connect(server=self.db.server, port=self.db.port, user=self.db.user,
                               password=self.db.password or "", database=self.db.database,
                               login_timeout=self.db.timeout_sec, timeout=self.db.timeout_sec,
                               charset="UTF-8", tds_version="7.4", autocommit=True)

    def _drop(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass
        self._conn = None

    def _connection(self):
        """(connection, fresh). Call with the lock held."""
        if self._conn is not None and self._clock() - self._used > IDLE_RECONNECT_SEC:
            self._drop()
        if self._conn is None:
            self._conn = self._connect()
            return self._conn, True
        return self._conn, False

    def _check_widths(self, cur, row: BiteRow, key_points: str | None) -> None:
        """dbo.Bites' text column sizes are read once (Staging and Prod differ: Summary 1000 /
        750), so a Bite too long for them is refused clearly instead of failing in SQL Server."""
        if self._widths is None:
            cur.execute("SELECT COLUMN_NAME, CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS "
                        "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'Bites' AND CHARACTER_MAXIMUM_LENGTH IS NOT NULL")
            self._widths = {str(name): int(width) for name, width in cur.fetchall()}
        for column, value in (("Title", row.title), ("Summary", row.summary), ("KeyPoints", key_points),
                              ("Location", row.location), ("ImageUrl", row.image_url), ("Tagline", row.tagline)):
            if value and column in self._widths and _units(value) > self._widths[column]:
                raise SaveRefused(400, f"{column} is {_units(value)} database characters, more than the "
                                  f"dbo.Bites.{column} column holds ({self._widths[column]}). The column has to "
                                  "be made wider for this Bite.", column, code="too_long_for_database")

    def warm(self) -> None:
        """Connect and read the column sizes now, so the first author to post doesn't wait for
        it (a connect is 3-5 s from far away). Called in the background at start; a failure is
        only logged - the next save tries again."""
        try:
            with self._lock:
                conn, _ = self._connection()
                self._check_widths(conn.cursor(), BiteRow(title="", summary=""), None)
                self._used = self._clock()
            log.info("bite store: connected to %s", self.db.database)
        except Exception as e:  # noqa: BLE001
            with self._lock:
                self._drop()
            log.warning("bite store: could not connect at start (%s); will retry on the first save", type(e).__name__)

    def _run(self, sql: str, params: tuple, before=None, all_rows: bool = False):
        """Run one batch on the kept connection and return its one result row (every row, with
        `all_rows`). The batch's own
        refusals (THROW 5000x) become SaveRefused. A kept connection the server has since closed
        is replaced and the batch sent once more: each batch is all-or-nothing, so a failed
        attempt has changed nothing."""
        with self._lock:
            for attempt in (1, 2):
                conn, fresh = self._connection()
                try:
                    cur = conn.cursor()
                    if before:
                        before(cur)
                    cur.execute(sql, params)
                    result = cur.fetchall() if all_rows else cur.fetchone()
                    self._used = self._clock()
                    return result
                except SaveRefused:
                    raise
                except Exception as e:  # noqa: BLE001
                    refusal = next((code for code in _REFUSALS if code in str(e)), None)
                    if refusal:
                        self._used = self._clock()
                        status, message, field_name = _REFUSALS[refusal]
                        raise SaveRefused(status, message, field_name,
                                          code=_REFUSAL_CODES.get(refusal, refusal)) from None
                    self._drop()
                    if fresh or attempt == 2:
                        raise
                    log.info("bite store: the kept connection failed (%s); reconnecting", type(e).__name__)

    def source(self, source_id: str) -> tuple[str, str | None] | None:
        """(SourceType, Slug) of the live article, network article or post with this id, or
        None: unknown or deleted. Posts have no slug. Found answers are kept SOURCE_CACHE_SEC,
        so the draft polls and repeated "Read full article" clicks cost one query."""
        key = str(source_id).lower()
        now = self._clock()
        hit = self._sources.get(key)
        if hit and now - hit[0] < SOURCE_CACHE_SEC:
            return hit[1]
        row = self._run(_SOURCE_SQL, (key,))
        found = (str(row[0]), row[1] or None) if row else None
        if found:
            if len(self._sources) >= SOURCE_CACHE_MAX:
                self._sources.clear()
            self._sources[key] = (now, found)
        return found

    def bites_starting(self, id_start: str) -> list[tuple[str, str]]:
        """(BiteId, Title) of the live Bites whose id starts with these 8 characters, newest
        first. Found answers are kept SLUG_CACHE_SEC; none found is asked again every time, so
        a Bite posted a moment ago is found at once."""
        key = id_start.lower()
        now = self._clock()
        hit = self._by_start.get(key)
        if hit and now - hit[0] < SLUG_CACHE_SEC:
            return hit[1]
        rows = self._run(_BY_ID_START_SQL, (key.upper() + "%",), all_rows=True) or []
        found = [(str(r[0]).lower(), r[1] or "") for r in rows]
        if found:
            if len(self._by_start) >= SOURCE_CACHE_MAX:
                self._by_start.clear()
            self._by_start[key] = (now, found)
        return found

    def layouts(self, bite_ids: list[str]) -> dict[str, dict | None]:
        """{BiteId: {"Image": ..., "KeyPoints": ...} or None} for these ids (GUIDs, any case; the
        answer's keys are lower case). None: no layout saved - the standard card. One query for
        all the ids not kept from before."""
        now = self._clock()
        out: dict[str, dict | None] = {}
        ask: list[str] = []
        for bite_id in bite_ids:
            key = str(bite_id).lower()
            hit = self._layouts.get(key)
            if hit and now - hit[0] < (LAYOUT_CACHE_SEC if hit[1] else NO_LAYOUT_CACHE_SEC):
                out[key] = dict(hit[1]) if hit[1] else None
            elif key not in ask:
                ask.append(key)
        if ask:
            row = self._run(_LAYOUTS_SQL.format(ids=", ".join(["%s"] * len(ask))), tuple(ask))
            rows = json.loads(row[0]) if row and row[0] else []
            found = {str(r.get("BiteId")).lower(): bite_layout.from_row(r) for r in rows if isinstance(r, dict)}
            if len(self._layouts) + len(ask) > LAYOUT_CACHE_MAX:
                self._layouts.clear()
            for key in ask:
                self._layouts[key] = (now, found.get(key))
                out[key] = dict(found[key]) if key in found else None
        return out

    def delete(self, member_id: str, bite_id: str, *, admin: bool = False) -> None:
        """Delete a Bite the way the backend does: it is hidden (IsDeleted = 1, DeletedAt = now),
        not removed; its hashtag links and counts stay. Only its author may, or an admin. The
        source's BiteId (and an article's IsBite / Bites) move to its newest remaining live Bite,
        or back to NULL (IsBite 0).
        Raises SaveRefused: 404 bite_not_found (unknown or already deleted), 403 not_the_author."""
        self._run(_DELETE_SQL, (bite_id, member_id, 1 if admin else 0))
        log.info("bite %s deleted by %s%s", bite_id, member_id, " (admin)" if admin else "")

    def save(self, author_id: str, row: BiteRow, *, dry_run: bool = False) -> dict:
        """Insert the Bite and its hashtags in one transaction. Returns the saved Bite, shaped
        like the backend's Bite object. Raises SaveRefused, or the driver's error.
        `dry_run`: do all of it, then roll it back - nothing is kept (for checking a database)."""
        bite_id = row.bite_id or str(uuid.uuid4())
        key_points = json.dumps(row.key_points, ensure_ascii=False) if row.key_points else None
        tags_insert = ("INSERT INTO @tags (Name) VALUES " + ", ".join(["(%s)"] * len(row.hashtags)) + ";"
                       if row.hashtags else "")
        mentions_insert = ("INSERT INTO @mentioned (UserId) VALUES " + ", ".join(["(%s)"] * len(row.mention_ids)) + ";"
                           if row.mention_ids else "")
        sql = _SAVE_SQL.format(tags_insert=tags_insert, tags_write=_TAGS_WRITE if row.hashtags else "",
                               mentions_insert=mentions_insert,
                               mentions_write=_MENTIONS_WRITE if row.mention_ids else "",
                               layout_write=_LAYOUT_WRITE if row.layout else "",
                               can_link=_CAN_LINK, can_flag=_CAN_FLAG, our_id=_OUR_ID, finish="ROLLBACK TRANSACTION" if dry_run else "COMMIT TRANSACTION")
        params = (bite_id, author_id, row.source_post_id, row.source_type, *row.hashtags, *row.mention_ids,
                  row.title, row.summary, row.tagline, row.tagline_style, row.tagline_x, row.tagline_y,
                  key_points, row.image_url, row.background, row.font, row.location,
                  *((row.layout["KeyPoints"], row.layout["Image"], *bite_layout.to_columns(row.layout))
                    if row.layout else ()))
        created, source_type, source_author, source_slug, linked, notified, laid_out = self._run(
            sql, params, before=lambda cur: self._check_widths(cur, row, key_points))
        layout = (bite_layout.full(row.layout) if laid_out == 2
                  else bite_layout.full({"Image": row.layout["Image"],
                                         "KeyPoints": "start" if row.layout["KeyPoints"] == "middle"
                                         else row.layout["KeyPoints"]})
                  if laid_out == 1 and row.layout else None)
        if layout and not dry_run:
            self._layouts[bite_id.lower()] = (self._clock(), dict(layout))
        log.info("bite %s %s for member %s (%d hashtags)", bite_id, "checked (dry run)" if dry_run else "saved",
                 author_id, len(row.hashtags))
        return {
            "BiteId": bite_id, "Title": row.title, "Summary": row.summary, "Tagline": row.tagline,
            "TaglineStyle": row.tagline_style,
            "TaglineX": float(row.tagline_x) if row.tagline_x is not None else None,
            "TaglineY": float(row.tagline_y) if row.tagline_y is not None else None,
            "KeyPoints": row.key_points, "ImageUrl": row.image_url, "Background": row.background, "Font": row.font,
            "Location": row.location, "Hashtags": sorted(row.hashtags), "SourcePostId": row.source_post_id,
            "BiteSlug": bite_slug(row.title, bite_id),
            "SourceType": source_type, "SourceSlug": source_slug, "SourceLinked": bool(linked),
            "SourceAuthorId": str(source_author).lower() if source_author else None,
            "AuthorId": author_id, "MentionsNotified": int(notified or 0), "Layout": layout,
            "CreatedAt": created.isoformat() + "Z" if hasattr(created, "isoformat") else str(created),
            "Views": 0, "Likes": 0, "CommentsCount": 0, "RepostsCount": 0,
            "IsLiked": False, "IsSaved": False, "IsReposted": False, "IsMine": True,
        }
