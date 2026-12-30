"""A finished Bite, shaped as the body of the BONC backend's `POST /api/bites` (create a Bite).

When the author posts, the frontend sends `Data.BitePost` from POST /v1/bite/draft, with their
edits and what only the app knows (Background, Font, Tagline and its style and position,
ImageUrl, Location), to POST /v1/bite/draft/save, which writes it to the BONC database
(app/bite_store.py). The same body also works for the backend's own `POST /api/bites`. The
rules (Bites-Glance-API.md, section 6):

    Title          required, at most 150 characters
    Summary        required, at most 750
    KeyPoints      0-3, each at most 100
    Hashtags       with or without "#", at most 30
    SourcePostId   the BONC post's or article's GUID, when the Bite is made from one
    SourceType     Article | Quick BONC (also accepted: post, QuickBonc, NetworkArticle)
    SourceSlug     the article's or network article's Slug, for its "Read full article" link
                   (null for a post or without a source). Not saved: dbo.Bites has no slug column.
    BiteId         the id reserved when the job was created; the Bite is saved under it
    BiteSlug       the Bite page's address, from Title + BiteId (app/bite_slug.py). Not saved:
                   the save answer has the final one, from the Title the author posted.
    Layout         where the image and the key points go (app/bite_layout.py): a suggestion
                   from the Bite's text, which the author can change before posting
"""
from __future__ import annotations

import uuid

from app.bite_layout import suggest
from app.bite_slug import bite_slug

TITLE_MAX = 150   # the backend's limit, counted as .NET string.Length (UTF-16 code units)

# Our SourceType -> the backend's. Only sent when there is a SourcePostId.
SOURCE_TYPES = {
    "article": "Article",
    "network_article": "NetworkArticle",
    "post": "Quick BONC",
    "group_post": "Quick BONC",
}


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _clip_title(title: str) -> str:
    """At most TITLE_MAX UTF-16 units, cut at a word boundary with an ellipsis. Only an author's
    own long Title gets here: a headline the model writes is at most 80 characters."""
    title = " ".join(title.split())
    if _utf16_len(title) <= TITLE_MAX:
        return title
    cut = ""
    for ch in title:
        if _utf16_len(cut + ch) > TITLE_MAX - 1:
            break
        cut += ch
    head, space, _ = cut.rpartition(" ")
    return (head if space and head else cut).rstrip(" ,;:-") + "…"


def _guid(value: str | None) -> str | None:
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


def bite_post(snapshot: dict, source_slug=None) -> dict | None:
    """The `POST /api/bites` body for a finished Bite job (a JobQueue snapshot), or None while
    the job has no result. A ContentId that is not a GUID (a test id, an integer) is not a BONC
    post id: the Bite is then posted as made from scratch. `source_slug(SourcePostId)` gives
    the source's slug (or None)."""
    result = snapshot.get("Result")
    if not result or snapshot.get("Kind") != "bite":
        return None
    source_post_id = _guid(snapshot.get("ContentId"))
    title = _clip_title(result.get("Headline") or "")
    return {
        "BiteId": snapshot.get("BiteId"),
        "Title": title,
        "Summary": result.get("Summary") or "",
        "KeyPoints": [],
        "Hashtags": [t.lstrip("#") for t in result.get("Hashtags") or [] if t.lstrip("#")],
        "SourcePostId": source_post_id,
        "SourceType": SOURCE_TYPES.get(snapshot.get("SourceType")) if source_post_id else None,
        "SourceSlug": source_slug(source_post_id) if source_post_id and source_slug else None,
        "BiteSlug": bite_slug(title, snapshot["BiteId"]) if snapshot.get("BiteId") else None,
        # Comparison / Steps come with their card (app/card_formats.py); else from the text.
        "Layout": result.get("Layout") or suggest(result.get("Summary") or ""),
    }
