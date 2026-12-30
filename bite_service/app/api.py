"""HTTP API for the .NET server. Nothing else should be able to reach it.

    POST   /v1/bite/summary              create a Bite
    POST   /v1/bite/draft                the same, and every answer also carries Data.BitePost: the
                                         Bite as the body of the backend's POST /api/bites, which
                                         the frontend sends to save it (app/bite_post.py). Followed
                                         with GET/DELETE /v1/bite/draft/<id>[/stream].
    GET    /v1/bite/summary/<id>         where a Bite job is, its partial text, its result
    GET    /v1/bite/summary/<id>/stream  the same as Server-Sent Events, live
    DELETE /v1/bite/summary/<id>         cancel (the author left the preview)
    GET    /v1/bite/translate/<id>[/stream], DELETE /v1/bite/translate/<id>: the same for a
                                         translation job (either prefix serves any job id)
    Old names, deprecated but still served: POST /v1/bite/jobs, and /v1/bite/jobs/<id>[/stream].
    POST   /v1/bite/measure              the length rule applied to a headline/summary
    POST   /v1/bite/translate            a Bite translated into another language (a job too)
    GET    /v1/bite/languages            the languages a Bite can be translated into
    POST   /v1/bite/card                 a finished Bite's card pieces, written by the model on
                                         request: tag + callout, a comparison, or steps (a job
                                         too; app/bite_card.py)
    GET    /health  /ready
    GET    /docs  /openapi.yaml          Swagger UI and the OpenAPI spec (always on)
    GET    /demo  /demo/samples.json     developer demo, only with DEMO_PAGE=1
    GET    /bonc                         BONC-styled demo front end, only with DEMO_PAGE=1
           /v1/bite/settings, /v1/bite/admin/..., /api/userService/..., likes, views, stats:
                                         what /bonc needs, only with DEMO_PAGE=1 (see _DEMO_ONLY)
    POST   /v1/bite/draft/save           save the author's final Bite straight into the BONC SQL
                                         Server database (app/bite_store.py), as the member whose
                                         sign-in token comes with it (app/member_auth.py)
    DELETE /v1/bite/draft/save/<biteId>  delete it the backend's way (hidden, IsDeleted = 1):
                                         only its author, or an admin
    GET    /demo/staging                 whether saving is set up, for the /bonc demo (DEMO_PAGE=1)
    GET    /v1/bite/slug/<slug>          the BiteId a Bite page's address names
                                         (/bites/<title-words>-<first 8 of BiteId>, app/bite_slug.py)
    GET    /v1/bite/source/<sourcePostId> a Bite's "Read full article" link: redirects to the
                                         article's page on the site by its slug (the backend's
                                         Bite APIs send no slug), or with ?Redirect=false the slug
    GET    /v1/bites/<biteId>            the backend's Bite details (GET /api/bites/<id>, asked
                                         with the caller's own sign-in token) plus SourceSlug and
                                         BiteSlug, which the backend's answer does not have, and
                                         Layout (where the card shows the image and key points)
    GET    /v1/bites/layouts?ids=...     the Layout of up to 50 Bites at once, for a feed
                                         (app/bite_layout.py)
    POST   /v1/bite/<biteId>/share       counts a share (the site's and app's Share button)
    GET    /v1/notifications[/unread-count], POST /v1/notifications/read: the signed-in member's
                                         notifications, every type in dbo.Notifications, for the
                                         BONC.me Alerts tab (app/notifications.py)
    GET    /admin, /v1/bite/admin/...    the Bites admin module (app/bite_admin.py): statistics,
                                         every Bite, remove; admins only

Every JSON response is the company `ApiResponse<T>` envelope - `Success`, `Message`, `Data` -
exactly as the moderation service sends it, with refusals carrying `Data.code`. The contract
is contracts/bite_summary_api.md.

WHAT THIS SERVICE DOES NOT DO, because the .NET server does: check that the caller owns the
article, that the article is approved and published, rate limits per member, storing Bites,
and checking the length of the author's edits. The article text arrives from the .NET server,
which loaded it from its own database - never from the app.
"""
from __future__ import annotations

import hmac
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import requests
from flask import (Blueprint, Response, current_app, jsonify, redirect, request, send_from_directory,
                   stream_with_context)

from app.bite_admin import (AUTHOR_SORTS, CHANNELS, NOTE_MAX, REASONS, REPEAT_OFFENDER_MIN, SORTS, STATUSES,
                            AdminRefused, parse_days)
from app import bite_layout
from app.bite_card import KINDS as CARD_KINDS
from app.bite_card import CardRequest
from app.bite_post import bite_post
from app.bite_slug import bite_slug, id_start
from app.bite_store import SaveRefused, parse as parse_bite
from app.member_auth import AuthUnavailable, InvalidToken
from app.notifications import MARK_MAX as NOTIFICATION_MARK_MAX
from app.notifications import PAGE_SIZE as NOTIFICATION_PAGE_SIZE
from app.notifications import PAGE_SIZE_MAX as NOTIFICATION_PAGE_SIZE_MAX
from app.notifications import TYPE_MAX_CHARS as NOTIFICATION_TYPE_MAX_CHARS
from app.notifications import TYPES_MAX as NOTIFICATION_TYPES_MAX
from app.card_formats import CARD_FORMATS
from app.formats import DEFAULT_FORMAT, FORMATS, MAX_FACTS
from app.hashtags import HASHTAG_MAX_CHARS, MAX_HASHTAGS
from app.hashtags import check as check_hashtags
from app.jobs import QueueFull
from app.language import LANGUAGES, catalog, find, resolve
from app.summarizer import Article, SummaryFailed
from app.translate import TranslateRequest
from app.textlen import COUNT_RULE, length, read_time_sec

MAX_FACT_CHARS = 200   # one IncludeFacts item

STATIC_DIR = Path(__file__).resolve().parent / "static"
SAMPLES_FILE = Path(__file__).resolve().parent.parent / "scripts" / "samples" / "sample_articles.jsonl"
# Demo-only routes, served only with DEMO_PAGE=1 and a 404 otherwise:
#  - mocks of what the .NET server owns (members and login, likes, views, stats), so /bonc
#    can show them; they are not part of the contract and production never serves them;
#  - the /bonc Admin tab's knobs (runtime settings, job history, Bite delete). The limits are
#    in the contract and .NET checks them itself, so they must not change on a real server,
#    and the job history holds article-derived text.
_ENGAGEMENT_MOCKS = frozenset({"bite.user_login", "bite.user_list", "bite.user_me", "bite.article_like",
                               "bite.post_toggle_like", "bite.bite_view", "bite.get_stats",
                               "bite.get_all_stats"})
_ADMIN_ENDPOINTS = frozenset({"bite.get_settings", "bite.update_settings", "bite.admin_logs",
                              "bite.delete_bite"})
_DEMO_ONLY = _ENGAGEMENT_MOCKS | _ADMIN_ENDPOINTS | {"bite.staging_status"}
# No token needed: static pages, health checks, and the engagement mocks (they hold nothing
# secret and the /bonc page calls them without the tester's token). The admin endpoints still
# need the token when one is set.
_OPEN_ENDPOINTS = frozenset({"bite.root", "bite.health", "bite.ready", "bite.demo_page", "bite.demo_samples",
                             "bite.demo_length_js", "bite.bonc_page", "bite.docs_page",
                             "bite.openapi_spec", "bite.source_link", "bite.bite_by_slug",
                             # its Authorization is the member's BONC token, passed on to the backend
                             "bite.bite_details", "bite.bite_layouts"}) | _ENGAGEMENT_MOCKS
# The admin module and the Share button check the member's BONC sign-in themselves
# (an admin's for the admin endpoints), which is stronger than the service token.
_OPEN_ENDPOINTS |= frozenset({"bite.admin_page", "bite.admin_login", "bite.admin_me", "bite.admin_stats",
                              "bite.admin_bites", "bite.admin_bite", "bite.admin_remove",
                              "bite.admin_authors", "bite.admin_offenders", "bite.share_bite"})
# A member's notifications: the member's own sign-in token says whose (app/notifications.py).
_OPEN_ENDPOINTS |= frozenset({"bite.my_notifications", "bite.my_unread_count", "bite.mark_notifications_read"})

log = logging.getLogger("bite.api")
bp = Blueprint("bite", __name__)

MAX_TITLE_CHARS = 1000
MAX_CONTENT_ID_CHARS = 128
BODY_FORMATS = ("auto", "html", "text")


def _svc():
    return current_app.extensions["bite"]


def _envelope(data, message: str, success: bool = True) -> dict:
    return {"Success": success, "Message": message, "Data": data}


def _error(status: int, code: str, message: str, headers: dict | None = None, **extra):
    resp = jsonify(_envelope({"code": code, "message": message, **extra}, message, success=False))
    resp.status_code = status
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


@bp.before_request
def _require_service_token():
    if request.endpoint in _DEMO_ONLY and not _svc().settings.demo_page:
        return _error(404, "not_found", "no such endpoint")
    # The demo page itself is static and holds no secret: the API calls it makes still carry
    # the token the tester types in.
    if request.endpoint in _OPEN_ENDPOINTS:
        return None
    token = _svc().settings.service_token
    if not token:
        return None
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip().encode(), token.encode()):
        return _error(401, "unauthorized", "a valid bearer token is required to call this endpoint")
    return None


def _parse_article():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return None, _error(400, "invalid_json", "the request body must be a JSON object")
    settings = _svc().settings

    text = body.get("Body")
    if "Body" not in body:          # other names callers use for the same field
        if "ArticleContent" in body:
            text = body.get("ArticleContent")
        elif "Content" in body:
            text = body.get("Content")
    if not isinstance(text, str) or not text.strip():
        return None, _error(400, "invalid_field", "Body is required and must be a non-empty string",
                            field="Body")
    if len(text) > settings.input.max_body_chars:
        return None, _error(413, "body_too_large",
                            f"Body is longer than {settings.input.max_body_chars} characters",
                            field="Body")
    title = body.get("Title") or ""
    if not isinstance(title, str) or len(title) > MAX_TITLE_CHARS:
        return None, _error(400, "invalid_field",
                            f"Title must be a string of at most {MAX_TITLE_CHARS} characters", field="Title")
    fmt = body.get("BodyFormat") or "auto"
    if fmt not in BODY_FORMATS:
        return None, _error(400, "invalid_field", f"BodyFormat must be one of {', '.join(BODY_FORMATS)}",
                            field="BodyFormat")
    source_type = body.get("SourceType") or "article"
    if source_type not in settings.source_types:
        return None, _error(400, "invalid_field",
                            f"SourceType must be one of {', '.join(settings.source_types)}", field="SourceType")
    content_id = body.get("ContentId")
    if content_id is not None:
        if isinstance(content_id, bool) or not isinstance(content_id, (str, int)):
            return None, _error(400, "invalid_field", "ContentId must be a string or an integer",
                                field="ContentId")
        content_id = str(content_id).strip() or None
        if content_id and len(content_id) > MAX_CONTENT_ID_CHARS:
            return None, _error(400, "invalid_field", "ContentId is too long", field="ContentId")
    bite_format = body.get("Format") or DEFAULT_FORMAT
    if not isinstance(bite_format, str) or (bite_format not in FORMATS and bite_format not in CARD_FORMATS):
        return None, _error(400, "invalid_field", f"Format must be one of {', '.join([*FORMATS, *CARD_FORMATS])}",
                            field="Format")
    ticks = {}
    for name in ("AddBrief", "AddTakeaway"):   # comparison / steps only; ignored otherwise
        value = body.get(name, False)
        if value is not None and not isinstance(value, bool):
            return None, _error(400, "invalid_field", f"{name} must be true or false", field=name)
        ticks[name] = bool(value) and bite_format in CARD_FORMATS
    advanced = body.get("Advanced", False)
    if advanced is None:
        advanced = False
    if not isinstance(advanced, bool):
        return None, _error(400, "invalid_field", "Advanced must be true or false", field="Advanced")
    include = body.get("IncludeFacts") or []
    if (not isinstance(include, list) or len(include) > MAX_FACTS
            or not all(isinstance(f, str) and 0 < len(f.strip()) <= MAX_FACT_CHARS for f in include)):
        return None, _error(400, "invalid_field",
                            f"IncludeFacts must be a list of at most {MAX_FACTS} non-empty strings "
                            f"of at most {MAX_FACT_CHARS} characters", field="IncludeFacts")
    include = tuple(dict.fromkeys(" ".join(f.split()) for f in include))
    return Article(title=title, body=text, body_format=fmt, source_type=source_type,
                   content_id=content_id, format=bite_format, advanced=advanced or bool(include),
                   include_facts=include, add_brief=ticks["AddBrief"], add_takeaway=ticks["AddTakeaway"]), None


def _with_urls(data: dict, create: bool = False) -> dict:
    """`create`: the job is followed under /v1/bite/draft, and gets Data.BitePost."""
    kind = (data["Kind"] if data.get("Kind") in ("translate", "card")
            else "draft" if create else "summary")
    data["StreamUrl"] = f"{request.script_root}/v1/bite/{kind}/{data['JobId']}/stream"
    if create and data.get("Kind") == "bite":
        data["BitePost"] = bite_post(data, _source_slug)
    return data


def _source_slug(source_id: str) -> str | None:
    """The article's or network article's slug for BitePost.SourceSlug; None for a post, an
    unknown id, or when the database is off or cannot be reached (the Bite still comes back)."""
    store = _svc().store
    if store is None:
        return None
    try:
        found = store.source(source_id)
    except Exception as e:  # noqa: BLE001
        log.warning("source slug for %s: %s", source_id, type(e).__name__)
        return None
    return found[1] if found else None


_FAILURE_HTTP_STATUS = {
    "empty_article": 422,
    "invalid_output": 422,
    "empty_summary": 422,
    "unavailable": 503,
    "timeout": 504,
    "bad_response": 502,
    "cancelled": 409,
    "same_language": 422,
    "internal_error": 500,
}


@bp.post("/v1/bite/summary")
@bp.post("/v1/bite/jobs")   # its old name, deprecated: kept so callers built on it don't break
def create_job():
    """THE endpoint that creates a Bite. Two ways to get the result:

    - default: 202 with the queued job; follow it with the stream (or poll) - for the app, which
      shows the Bite being written live;
    - `"Wait": true`: the response comes when the Bite is done, 200 with `Data.Result` filled
      in, or the failure as an error (502/503/504/422) - for a caller that wants one round trip.
    """
    article, err = _parse_article()
    if err:
        return err
    return _queue(article, "Bite")


@bp.post("/v1/bite/draft")
def create_draft():
    """A clone of POST /v1/bite/summary - same body, same 202 / `"Wait": true` answers, same
    queue - whose answers also carry `Data.BitePost`: the finished Bite as the body of the BONC
    backend's `POST /api/bites`. When the author posts, the frontend adds their edits and the
    card's look (Background, Font, Tagline, ImageUrl, Location) and sends it to
    POST /v1/bite/draft/save, which writes it to the database. `BitePost` is null until the job
    has succeeded; the stream's `done` event carries it too."""
    article, err = _parse_article()
    if err:
        return err
    return _queue(article, "Bite", create=True)


def _member_token() -> str:
    """The author's BONC sign-in token: X-Bonc-Token, or Authorization when the service itself
    is open (with SERVICE_TOKEN set, Authorization carries that instead)."""
    token = request.headers.get("X-Bonc-Token", "").strip()
    if not token and not _svc().settings.service_token:
        token = request.headers.get("Authorization", "").strip()
    return token


@bp.post("/v1/bite/draft/save")
def save_draft():
    """Save the author's final Bite - the draft's BitePost after their edits, plus the card's
    look - straight into the BONC database, as the member whose sign-in token comes with it.
    The body is the backend's POST /api/bites body; the answer is the saved Bite, like the
    backend's. MentionUserIds are recorded and notified (TagMention) the backend's way."""
    svc = _svc()
    if not svc.settings.db.configured or svc.store is None:
        return _error(503, "db_not_configured", "Saving is off: BITE_DB_SERVER, BITE_DB_NAME and BITE_DB_USER "
                      "are not set")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    try:
        row = parse_bite(body)
    except SaveRefused as e:
        return _error(e.status, e.code, e.message, **({"field": e.field} if e.field else {}))
    member, err = _signed_in_member("Saving")
    if err:
        return err
    try:
        saved = svc.store.save(member["UserRowId"], row)
    except SaveRefused as e:
        return _error(e.status, e.code, e.message, **({"field": e.field} if e.field else {}))
    except Exception as e:  # noqa: BLE001 - the database: never a stack trace to the caller
        log.exception("bite save: database write failed")
        return _error(503, "db_unavailable", f"the Bite could not be saved to the database ({type(e).__name__})")
    saved["AuthorName"] = member.get("Name")
    by_name_only = body.get("Mentions") and not body.get("MentionUserIds")
    msg = "Bite posted." + (" Mentions by name are not resolved: send MentionUserIds." if by_name_only else "")
    if row.layout and not saved.get("Layout"):
        msg += " The Layout was not saved: run db/bite_layout.sql once in SSMS."
    elif bite_layout.has_content(row.layout) and not bite_layout.has_content(saved.get("Layout")):
        msg += (" The card's tag, callout, comparison and steps were not saved (only the positions): "
                "run db/bite_card.sql once in SSMS.")
    elif row.layout and row.layout["KeyPoints"] != (saved.get("Layout") or {}).get("KeyPoints"):
        msg += ' Key points "middle" was saved as "start": run db/bite_card.sql once in SSMS.'
    return jsonify(_envelope(saved, msg)), 200


def _signed_in_member(action: str):
    """(member, None) for the request's BONC sign-in token, or (None, error response)."""
    svc = _svc()
    if not svc.settings.db.configured or svc.store is None:
        return None, _error(503, "db_not_configured", f"{action} is off: BITE_DB_SERVER, BITE_DB_NAME and "
                            "BITE_DB_USER are not set")
    if svc.members is None:
        return None, _error(503, "auth_not_configured", f"{action} is off: BONC_BACKEND_URL is not set, so "
                            "the member's sign-in cannot be checked")
    try:
        return svc.members.member(_member_token()), None
    except InvalidToken as e:
        return None, _error(401, "member_unauthorized", str(e))
    except AuthUnavailable as e:
        log.warning("bite %s: sign-in check failed: %s", action.lower(), e)
        return None, _error(503, "auth_unavailable", str(e))


@bp.delete("/v1/bite/draft/save/<bite_id>")
def delete_saved(bite_id: str):
    """Delete a saved Bite the way the backend's DELETE /api/bites/{biteId} does: it is hidden
    (IsDeleted = 1, DeletedAt), not removed. Only its author, or a member with the Admin or
    SuperAdmin role. 404 when it is unknown or already deleted, as on the backend."""
    try:
        bite_id = str(uuid.UUID(bite_id))
    except ValueError:
        return _error(404, "bite_not_found", "Bite not found.")
    member, err = _signed_in_member("Deleting")
    if err:
        return err
    try:
        _svc().store.delete(member["UserRowId"], bite_id, admin=bool(member.get("Admin")))
    except SaveRefused as e:
        return _error(e.status, e.code, e.message)
    except Exception as e:  # noqa: BLE001
        log.exception("bite delete: database write failed")
        return _error(503, "db_unavailable", f"the Bite could not be deleted ({type(e).__name__})")
    return jsonify(_envelope({"BiteId": bite_id}, "Bite deleted.")), 200


# ------------------------------------------------------------------ a member's notifications
# The BONC.me Alerts tab (app/notifications.py): every row of the signed-in member's in
# dbo.Notifications - the backend's GET /api/Job/getMyNotifications lists only Job and digest
# types. The member's own BONC sign-in token says whose; no service token.

def _member_notifications():
    """(Notifications, member, None) or (None, None, error)."""
    svc = _svc()
    if not svc.settings.db.configured or svc.notifications is None:
        return None, None, _error(503, "db_not_configured", "Notifications are off: BITE_DB_SERVER, BITE_DB_NAME "
                                  "and BITE_DB_USER are not set")
    member, err = _signed_in_member("Reading notifications")
    if err:
        return None, None, err
    return svc.notifications, member, None


def _private(resp):
    """A member's own notifications: never kept by a cache or proxy."""
    resp, status = resp if isinstance(resp, tuple) else (resp, None)
    resp.headers["Cache-Control"] = "private, no-store"
    return (resp, status) if status is not None else resp


def _arg_flag(name: str) -> bool:
    raw = (request.args.get(name) or "").strip().lower()
    if raw in ("", "0", "false", "no"):
        return False
    if raw in ("1", "true", "yes"):
        return True
    raise AdminRefused(400, "invalid_field", f"{name} must be true or false.", name)


def _arg_types() -> tuple[str, ...]:
    raw = request.args.get("Types") or ""
    types = tuple(dict.fromkeys(t.strip() for t in raw.split(",") if t.strip()))
    if len(types) > NOTIFICATION_TYPES_MAX or any(len(t) > NOTIFICATION_TYPE_MAX_CHARS for t in types):
        raise AdminRefused(400, "invalid_field", f"Types takes at most {NOTIFICATION_TYPES_MAX} types, comma "
                           f"separated, each at most {NOTIFICATION_TYPE_MAX_CHARS} characters.", "Types")
    return types


@bp.get("/v1/notifications")
def my_notifications():
    """The member's notifications, newest first: every type in dbo.Notifications (likes,
    comments, mentions, Bite alerts, follows, digests...). Page, PageSize (at most 50),
    UnreadOnly, Types (comma separated). UnreadCount is always all unread, for the badge."""
    data, member, err = _member_notifications()
    if err:
        return _private(err)

    def work():
        return data.list(member["UserRowId"], page=_arg_int("Page", 1, 1, 100_000),
                         page_size=_arg_int("PageSize", NOTIFICATION_PAGE_SIZE, 1, NOTIFICATION_PAGE_SIZE_MAX),
                         unread_only=_arg_flag("UnreadOnly"), types=_arg_types())
    return _private(_admin_answer(work, lambda d: f"{len(d['Items'])} of {d['Total']} notifications."))


@bp.get("/v1/notifications/unread-count")
def my_unread_count():
    """How many of the member's notifications are unread, for the badge."""
    data, member, err = _member_notifications()
    if err:
        return _private(err)
    return _private(_admin_answer(lambda: data.unread_count(member["UserRowId"]), "Unread count."))


@bp.post("/v1/notifications/read")
def mark_notifications_read():
    """Mark the member's notifications read: {"NotificationIds": [...]} (at most 100), or
    {"All": true}. Only the member's own rows change; ids of others' rows, or already read,
    are skipped. Answers how many were marked and the unread count left."""
    data, member, err = _member_notifications()
    if err:
        return _private(err)
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}

    def work():
        ids = body.get("NotificationIds")
        if body.get("All") is True and ids is None:
            return data.mark_read(member["UserRowId"])
        if "All" in body or not isinstance(ids, list) or not 1 <= len(ids) <= NOTIFICATION_MARK_MAX:
            raise AdminRefused(400, "invalid_field", f'Send "NotificationIds": a list of 1 to {NOTIFICATION_MARK_MAX} '
                               'ids, or "All": true.', "NotificationIds")
        guids = []
        for i in ids:
            try:
                guids.append(str(uuid.UUID(i)))
            except (ValueError, TypeError, AttributeError):
                raise AdminRefused(400, "invalid_field", "Every NotificationId must be a GUID.",
                                   "NotificationIds") from None
        return data.mark_read(member["UserRowId"], tuple(dict.fromkeys(guids)))
    return _private(_admin_answer(work, lambda d: f"{d['Marked']} marked read."))


# ------------------------------------------------------------------ Bites admin module
# Members share Bites; admins - a BONC account with the Admin or SuperAdmin role - see the
# statistics and every Bite, and remove Bites, on the /admin page or through these endpoints (app/bite_admin.py, db/bite_admin.sql).
# All of them check the member's BONC sign-in themselves, so they need no service token.

LOGIN_TRIES = 10            # admin sign-ins per address...
LOGIN_WINDOW_SEC = 600      # ...per 10 minutes
_login_tries: dict[str, list[float]] = {}
_login_lock = threading.Lock()


def _admin_data():
    """(BiteAdmin, None) or (None, error): the module needs the database."""
    svc = _svc()
    if not svc.settings.db.configured or svc.admin is None:
        return None, _error(503, "db_not_configured", "The Bites admin module is off: BITE_DB_SERVER, BITE_DB_NAME "
                            "and BITE_DB_USER are not set")
    return svc.admin, None


def _require_admin():
    """(BiteAdmin, member, None) for a signed-in admin, or (None, None, error)."""
    data, err = _admin_data()
    if err:
        return None, None, err
    member, err = _signed_in_member("The Bites admin module")
    if err:
        return None, None, err
    if not member.get("Admin"):
        return None, None, _error(403, "not_admin", "Only a BONC account with the Admin or SuperAdmin role may use "
                                  "the Bites admin module.")
    return data, member, None


def _admin_answer(work, message):
    """Run `work()` and answer with its result, or with the refusal / the database's failure."""
    try:
        data = work()
    except AdminRefused as e:
        return _error(e.status, e.code, e.message, **({"field": e.field} if e.field else {}))
    except SaveRefused as e:
        return _error(e.status, e.code, e.message)
    except Exception as e:  # noqa: BLE001 - the database: never a stack trace to the caller
        log.exception("bites admin: database call failed")
        return _error(503, "db_unavailable", f"The database could not be reached ({type(e).__name__}). Try again.")
    return jsonify(_envelope(data, message(data) if callable(message) else message)), 200


def _bite_guid(value: str):
    try:
        return str(uuid.UUID(value)), None
    except ValueError:
        return None, _error(404, "bite_not_found", "Bite not found.")


def _arg_int(name: str, default: int, low: int, high: int) -> int:
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise AdminRefused(400, "invalid_field", f"{name} must be a whole number from {low} to {high}.", name)
    if not low <= value <= high:
        raise AdminRefused(400, "invalid_field", f"{name} must be a whole number from {low} to {high}.", name)
    return value


def _arg_choice(name: str, default: str, allowed: tuple) -> str:
    value = (request.args.get(name) or default).strip().lower()
    if value not in allowed:
        raise AdminRefused(400, "invalid_field", f"{name} must be one of {', '.join(allowed)}.", name)
    return value


def _body_note(body: dict, name: str = "Note") -> str | None:
    note = body.get(name)
    if note is None:
        return None
    if not isinstance(note, str) or len(note.strip()) > NOTE_MAX:
        raise AdminRefused(400, "invalid_field", f"{name} must be text of at most {NOTE_MAX} characters.", name)
    return " ".join(note.split()) or None


def _body_reason(body: dict) -> str:
    reason = body.get("Reason")
    reason = reason.strip().lower() if isinstance(reason, str) else ""
    if reason not in REASONS:
        raise AdminRefused(400, "invalid_field", f"Reason must be one of {', '.join(REASONS)}.", "Reason")
    return reason


@bp.post("/v1/bite/<BiteId>/share")
def share_bite(BiteId: str):  # noqa: N803
    """The site's and app's Share button: counts the share for "most shared". One per member,
    Bite, channel and day, so clicking again doesn't add up. Answers the Bite's share count."""
    bite_id, err = _bite_guid(BiteId)
    if err:
        return err
    data, err = _admin_data()
    if err:
        return err
    member, err = _signed_in_member("Counting a share")
    if err:
        return err
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}

    def work():
        channel = body.get("Channel") or "other"
        channel = channel.strip().lower() if isinstance(channel, str) else ""
        if channel not in CHANNELS:
            raise AdminRefused(400, "invalid_field", f"Channel must be one of {', '.join(CHANNELS)}.", "Channel")
        return data.share(bite_id, member["UserRowId"], channel)
    return _admin_answer(work, lambda d: "Share counted." if d["Counted"] else "Already counted today.")


@bp.post("/v1/bite/admin/login")
def admin_login():
    """The /admin page's sign-in: the BONC email and password go to the backend's own login
    (a browser on this domain may not call it), and the token comes back only for an Admin
    or SuperAdmin. The password is never kept or logged."""
    svc = _svc()
    if svc.members is None:
        return _error(503, "auth_not_configured", "Signing in is off: BONC_BACKEND_URL is not set.")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    email, password = body.get("EmailId"), body.get("Password")
    if not isinstance(email, str) or not email.strip() or len(email) > 200:
        return _error(400, "invalid_field", "EmailId is required.", field="EmailId")
    if not isinstance(password, str) or not password or len(password) > 200:
        return _error(400, "invalid_field", "Password is required.", field="Password")
    now = time.monotonic()
    who = request.remote_addr or "?"
    with _login_lock:
        recent = [t for t in _login_tries.get(who, []) if now - t < LOGIN_WINDOW_SEC]
        if len(recent) >= LOGIN_TRIES:
            return _error(429, "too_many_sign_ins", "Too many sign-in attempts. Wait a few minutes and try again.",
                          headers={"Retry-After": str(int(LOGIN_WINDOW_SEC - (now - recent[0])) + 1)})
        _login_tries[who] = recent + [now]
        if len(_login_tries) > 10_000:
            _login_tries.clear()
    try:
        signed = svc.members.login(email.strip(), password)
        member = svc.members.member(signed["AuthToken"])
    except InvalidToken as e:
        return _error(401, "sign_in_refused", str(e))
    except AuthUnavailable as e:
        log.warning("admin sign-in: %s", e)
        return _error(503, "auth_unavailable", str(e))
    if not member.get("Admin"):
        log.warning("admin sign-in refused: %s is not an admin", member["UserRowId"])
        return _error(403, "not_admin", "This BONC account is not an Admin or SuperAdmin.")
    log.info("admin sign-in: %s", member["UserRowId"])
    return jsonify(_envelope({"AuthToken": signed["AuthToken"], "ExpiresAt": signed.get("ExpiresAt"),
                              "UserRowId": member["UserRowId"], "Name": member.get("Name")}, "Signed in.")), 200


@bp.get("/v1/bite/admin/me")
def admin_me():
    """Whether the token is a signed-in admin's (the page checks this when it opens)."""
    _, member, err = _require_admin()
    if err:
        return err
    return jsonify(_envelope({"UserRowId": member["UserRowId"], "Name": member.get("Name"), "Admin": True},
                             "Signed in as an admin.")), 200


@bp.get("/v1/bite/admin/stats")
def admin_stats():
    """The dashboard: totals, Bites per day, languages, locations, top contributors, trending,
    most shared / liked / viewed, and removed Bites. `Days`: 7, 30 (default), 90, 365 or
    0 for all time."""
    data, _, err = _require_admin()
    if err:
        return err
    return _admin_answer(lambda: data.stats(parse_days(request.args.get("Days"))), "Bite statistics.")


@bp.get("/v1/bite/admin/bites")
def admin_bites():
    """Every Bite, with its counts, language, status and reports: search, filter, sort, page."""
    data, _, err = _require_admin()
    if err:
        return err

    def work():
        author = request.args.get("AuthorId")
        if author:
            try:
                author = str(uuid.UUID(author))
            except ValueError:
                raise AdminRefused(400, "invalid_field", "AuthorId must be a GUID.", "AuthorId")
        return data.bites(days=parse_days(request.args.get("Days"), default=0),
                          status=_arg_choice("Status", "live", STATUSES),
                          search=(request.args.get("Search") or "")[:200], author_id=author,
                          language=(request.args.get("Language") or "").strip() or None,
                          location=(request.args.get("Location") or "").strip()[:200] or None,
                          sort=_arg_choice("Sort", "newest", SORTS), page=_arg_int("Page", 1, 1, 100_000),
                          page_size=_arg_int("PageSize", 25, 1, 100))
    return _admin_answer(work, lambda d: f"{d['Total']} Bites.")


@bp.get("/v1/bite/admin/bites/<BiteId>")
def admin_bite(BiteId: str):  # noqa: N803
    """One Bite in full: its text and card, counts, shares by channel, who removed it and why (if
    an admin did), recent comments, and its author's record."""
    bite_id, err = _bite_guid(BiteId)
    if err:
        return err
    data, _, err = _require_admin()
    if err:
        return err
    site = _svc().settings.site_url

    def work():
        found = data.bite(bite_id)
        found["Url"] = f"{site}/bites/{quote(found['Slug'], safe='-')}"
        return found
    return _admin_answer(work, "Bite details.")


@bp.post("/v1/bite/admin/bites/<BiteId>/remove")
def admin_remove(BiteId: str):  # noqa: N803
    """Take a Bite down: hidden the backend's way (IsDeleted = 1), with who removed it and why
    kept in dbo.BiteRemovals. The author's record counts it."""
    bite_id, err = _bite_guid(BiteId)
    if err:
        return err
    data, member, err = _require_admin()
    if err:
        return err
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    return _admin_answer(lambda: data.remove(bite_id, member["UserRowId"], _body_reason(body), _body_note(body)),
                         "Bite removed.")


@bp.get("/v1/bite/admin/authors")
def admin_authors():
    """Bites per member: how many, their reach, and how many an admin removed."""
    data, _, err = _require_admin()
    if err:
        return err
    return _admin_answer(lambda: data.authors(days=parse_days(request.args.get("Days"), default=0),
                                              sort=_arg_choice("Sort", "bites", AUTHOR_SORTS),
                                              search=(request.args.get("Search") or "")[:200],
                                              page=_arg_int("Page", 1, 1, 100_000),
                                              page_size=_arg_int("PageSize", 25, 1, 100)),
                         lambda d: f"{d['Total']} members.")


@bp.get("/v1/bite/admin/offenders")
def admin_offenders():
    """Repeat offenders: members with at least `Min` (default 2) Bites removed by an admin."""
    data, _, err = _require_admin()
    if err:
        return err
    return _admin_answer(lambda: data.offenders(_arg_int("Min", REPEAT_OFFENDER_MIN, 1, 1000)),
                         lambda d: f"{d['Total']} repeat offenders.")


_SAFE_ROOT = re.compile(r"^[A-Za-z0-9/_.-]*$")


@bp.get("/admin")
@bp.get("/admin/<path:name>")
def admin_page(name: str = "index.html"):
    """The Bites admin page. Always served (it holds nothing secret: everything on it comes from
    the endpoints above, for a signed-in admin only)."""
    if name != "index.html":
        return send_from_directory(STATIC_DIR / "admin", name)
    root = request.script_root if _SAFE_ROOT.match(request.script_root or "") else ""
    page = (STATIC_DIR / "admin" / "index.html").read_text(encoding="utf-8").replace("__ROOT__", root)
    resp = Response(page, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _queue(item, what: str, create: bool = False):
    """Queue a Bite (an Article) or a translation (a TranslateRequest) and answer: 202 with the
    job, or with `"Wait": true` 200 with the result / the failure as an error."""
    wait = (request.get_json(silent=True) or {}).get("Wait", False)
    if wait is None:
        wait = False
    if not isinstance(wait, bool):
        return _error(400, "invalid_field", "Wait must be true or false", field="Wait")
    svc = _svc()
    queue = svc.queue
    try:
        if wait:
            job = queue.submit_and_wait(item, timeout=max(60.0, float(svc.settings.llm.total_timeout_sec) * 3.0))
            created = True
        else:
            job, created = queue.submit(item)
    except SummaryFailed as e:
        return _error(422, e.code, e.message)
    except QueueFull:
        retry = max(30, int(queue.stats()["AverageJobSec"]))
        return _error(503, "queue_full", "the summarizer is at capacity; try again shortly, or write "
                      "the Bite by hand", headers={"Retry-After": str(retry)})
    data = _with_urls(queue.snapshot(job), create)
    if wait:
        if not job.done:
            return _error(504, "timeout", f"timed out waiting for the {what}; it is still queued or running",
                          JobId=job.id, StreamUrl=data["StreamUrl"])
        if job.status != "succeeded":
            job_err = job.error or {}
            code = job_err.get("code", "internal_error")
            return _error(_FAILURE_HTTP_STATUS.get(code, 500), code,
                          job_err.get("message", f"could not create the {what}"))
        source = (data["Result"] or {}).get("Source")
        return jsonify(_envelope(data, "Bite ready: the article is short enough to use as it is."
                                 if source == "original" else f"{what} ready.")), 200
    if job.status == "succeeded":
        return jsonify(_envelope(data, "Bite ready: the article is short enough to use as it is.")), 200
    msg = ("Job queued." if created else "A job for this content is already in progress." if what == "Bite"
           else f"A {what.lower()} job for this content is already in progress.")
    return jsonify(_envelope(data, msg)), 202


@bp.get("/v1/bite/source/<SourcePostId>")
def source_link(SourcePostId: str):  # noqa: N803 - the name the spec and the site use
    """A Bite's "Read full article" link. The backend's Bite APIs send SourcePostId and
    SourceType but no slug, and the site opens an article only by its slug, so the site links
    here when SourceSlug is missing: one look-up when the reader clicks, nothing while the page
    loads. 302 to SITE_URL + /article/<slug> (+ ?source=network), or /post/<id> for a post.
    `?Redirect=false`: 200 with the slug and the link instead, for the app."""
    try:
        sid = str(uuid.UUID(SourcePostId))
    except ValueError:
        return _error(400, "invalid_field", "The source id must be a GUID (the Bite's SourcePostId).",
                      field="SourcePostId")
    store = _svc().store
    if store is None:
        return _error(503, "db_not_configured", "Source links are off: BITE_DB_SERVER, BITE_DB_NAME and "
                      "BITE_DB_USER are not set")
    try:
        found = store.source(sid)
    except Exception as e:  # noqa: BLE001
        log.warning("source link for %s: %s", sid, type(e).__name__)
        return _error(503, "unavailable", "The database could not be reached. Try again.")
    if not found or (found[0] != "Quick BONC" and not found[1]):
        return _error(404, "source_not_found", "No live article or post has this id.")
    kind, slug = found
    if kind == "Quick BONC":
        path = f"/post/{sid}"
    else:
        path = f"/article/{quote(slug, safe='')}" + ("?source=network" if kind == "NetworkArticle" else "")
    url = _svc().settings.site_url + path
    if (request.args.get("Redirect") or "").strip().lower() in ("false", "0", "no"):
        return jsonify(_envelope({"SourcePostId": sid, "SourceType": kind, "SourceSlug": slug, "Url": url},
                                 "Source found."))
    return redirect(url, code=302)


BACKEND_TIMEOUT_SEC = 15
_PASSED_ON_HEADERS = ("Authorization", "Accept-Language")


def _backend_get(url: str, **kwargs):
    """GET on the BONC backend (a seam for the tests)."""
    return requests.get(url, **kwargs)


def _with_slugs(bite: dict) -> dict:
    """The backend's Bite as it is, with BiteSlug after BiteId and SourceSlug after SourceType
    (at the end when those keys are missing). A value the backend already sends is kept."""
    slugs = {}
    if not bite.get("BiteSlug"):
        try:
            slugs["BiteSlug"] = bite_slug(bite.get("Title"), bite.get("BiteId")) if bite.get("BiteId") else None
        except ValueError:   # a BiteId that is not a GUID
            slugs["BiteSlug"] = None
    if not bite.get("SourceSlug"):
        source = bite.get("SourcePostId")
        try:
            source = str(uuid.UUID(str(source))) if source else None
        except ValueError:
            source = None
        slugs["SourceSlug"] = _source_slug(source) if source and bite.get("SourceType") != "Quick BONC" else None
    after = {"BiteSlug": "BiteId", "SourceSlug": "SourceType"}
    out: dict = {}
    for key, value in bite.items():
        if key in slugs:
            continue
        out[key] = value
        for name, anchor in after.items():
            if key == anchor and name in slugs:
                out[name] = slugs.pop(name)
    out.update(slugs)
    return out


LAYOUT_IDS_MAX = 50


def _layouts(bite_ids: list[str]) -> dict:
    """{BiteId: Layout or None}; every one None when the database is off or cannot be reached
    (the card is then the standard one - nothing breaks)."""
    store = _svc().store
    if store is not None:
        try:
            return store.layouts(bite_ids)
        except Exception as e:  # noqa: BLE001
            log.warning("bite layouts: %s", type(e).__name__)
    return {b: None for b in bite_ids}


@bp.get("/v1/bites/layouts")
def bite_layouts():
    """Where each card shows its image and key points, for a feed of Bites (the backend's lists
    don't carry it): `?ids=<BiteId>,<BiteId>` (or `ids` repeated), at most LAYOUT_IDS_MAX. Each id
    maps to its Layout, or null - no layout saved: the standard card (image on top, key points
    after the text). Public: a layout is part of the Bite, the same for every reader."""
    ids: list[str] = []
    for value in request.args.getlist("ids"):
        for raw in value.split(","):
            if not raw.strip():
                continue
            try:
                bite_id = str(uuid.UUID(raw.strip()))
            except ValueError:
                return _error(400, "invalid_field", f"Each id must be a BiteId (a GUID): {raw.strip()[:40]!r}.",
                              field="ids")
            if bite_id not in ids:
                ids.append(bite_id)
    if not ids:
        return _error(400, "invalid_field", "Send the Bites' ids: ?ids=<BiteId>,<BiteId>.", field="ids")
    if len(ids) > LAYOUT_IDS_MAX:
        return _error(400, "invalid_field", f"At most {LAYOUT_IDS_MAX} ids at once.", field="ids")
    if _svc().store is None:
        return _error(503, "db_not_configured", "Layouts are off: BITE_DB_SERVER, BITE_DB_NAME and "
                      "BITE_DB_USER are not set")
    resp = jsonify(_envelope({"Layouts": _layouts(ids)}, None))
    resp.headers["Cache-Control"] = "public, max-age=60"
    return resp


@bp.get("/v1/bites/<BiteId>")
def bite_details(BiteId: str):  # noqa: N803 - the name the spec and the site use
    """The Bite details page's data: the backend's GET /api/bites/<id>, asked with the caller's
    own Authorization (the member's BONC sign-in token, so IsLiked, IsSaved and IsMine are
    theirs), answered as the backend answered, plus SourceSlug - the article's or network
    article's slug, for "Read full article" - and BiteSlug. The backend's answer has neither and
    its code is not ours (app/bite_slug.py). The backend's refusals (401, 404, ...) come back
    unchanged; a slug that cannot be looked up is null and the Bite still comes back."""
    try:
        bite_id = str(uuid.UUID(BiteId))
    except ValueError:
        return _error(400, "invalid_field", "The Bite id must be a GUID (the BiteId).", field="BiteId")
    base = _svc().settings.backend_url
    if not base:
        return _error(503, "backend_not_configured", "Bite details are off: BONC_BACKEND_URL is not set")
    headers = {"Accept": "application/json"}
    for name in _PASSED_ON_HEADERS:
        if request.headers.get(name):
            headers[name] = request.headers[name]
    try:
        r = _backend_get(f"{base}/api/bites/{bite_id}", params=list(request.args.items(multi=True)),
                         headers=headers, timeout=BACKEND_TIMEOUT_SEC)
    except requests.RequestException as e:
        log.warning("bite details %s: backend %s", bite_id, type(e).__name__)
        return _error(502, "backend_unavailable", "The BONC backend could not be reached. Try again.")
    try:
        body = r.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):   # not the backend's JSON envelope: pass it on as it came
        return Response(r.content, status=r.status_code,
                        content_type=r.headers.get("Content-Type") or "text/plain; charset=utf-8")
    if r.status_code == 200 and isinstance(body.get("Data"), dict):
        data = _with_slugs(body["Data"])
        if "Layout" not in data:
            data["Layout"] = _layouts([bite_id]).get(bite_id)
        body = {**body, "Data": data}
    resp = jsonify(body)
    resp.status_code = r.status_code
    resp.headers["Cache-Control"] = "private, no-store"   # IsLiked, IsSaved, IsMine are the caller's
    return resp


@bp.get("/v1/bite/slug/<slug>")
def bite_by_slug(slug: str):
    """The Bite a page address names: /bites/<slug>, where the slug is the Title's words and the
    first 8 characters of the BiteId (app/bite_slug.py). The site's Bite page calls this once,
    then loads the Bite from the backend's GET /api/bites/{BiteId}. `IsCanonical: false` (old or
    wrong words): send the reader to `Url`, so the page has one address for search engines."""
    start = id_start(slug)
    if not start:
        return _error(400, "invalid_field", "A Bite slug ends with the first 8 characters of its BiteId, "
                      "e.g. greenpack-opens-second-plant-00affe31.", field="slug")
    store = _svc().store
    if store is None:
        return _error(503, "db_not_configured", "Bite slugs are off: BITE_DB_SERVER, BITE_DB_NAME and "
                      "BITE_DB_USER are not set")
    try:
        found = store.bites_starting(start)
    except Exception as e:  # noqa: BLE001
        log.warning("bite slug %s: %s", start, type(e).__name__)
        return _error(503, "unavailable", "The database could not be reached. Try again.")
    if not found:
        return _error(404, "bite_not_found", "No live Bite has this address.")
    asked = slug.strip().lower()
    # Two Bites whose ids start alike (rare): the one whose words match, else the newest.
    bite_id, title = next(((i, t) for i, t in found if bite_slug(t, i) == asked), found[0])
    canonical = bite_slug(title, bite_id)
    return jsonify(_envelope({"BiteId": bite_id, "Slug": canonical, "IsCanonical": asked == canonical,
                              "Url": f"{_svc().settings.site_url}/bites/{quote(canonical, safe='-')}"},
                             "Bite found."))


@bp.get("/v1/bite/languages")
def languages():
    """The languages a Bite can be translated into (POST /v1/bite/translate), for a picker."""
    rows = catalog()
    return jsonify(_envelope(rows, f"{len(rows)} languages.")), 200


@bp.post("/v1/bite/translate")
def translate_bite():
    """A finished Bite - the author's, after any edits - translated into the language the user
    picks. A job like a Bite: 202 and the stream, or `"Wait": true`. See app/translate.py."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    settings = _svc().settings
    target = find(body.get("TargetLanguage")) if isinstance(body.get("TargetLanguage"), str) else None
    if target is None:
        return _error(400, "invalid_field", "TargetLanguage must be one of "
                      + ", ".join(LANGUAGES), field="TargetLanguage")
    source = None
    if body.get("SourceLanguage") not in (None, ""):
        source = find(body["SourceLanguage"]) if isinstance(body["SourceLanguage"], str) else None
        if source is None:
            return _error(400, "invalid_field", "SourceLanguage must be one of "
                          + ", ".join(LANGUAGES) + ", or left out", field="SourceLanguage")
    summary = body.get("Summary")
    if not isinstance(summary, str) or not summary.strip():
        return _error(400, "invalid_field", "Summary is required and must be a non-empty string", field="Summary")
    if length(summary) > settings.limits.max_chars:
        return _error(400, "invalid_field", f"Summary is over the Bite limit of {settings.limits.max_chars} "
                      "characters: only a Bite can be translated", field="Summary")
    headline = body.get("Headline") or ""
    if not isinstance(headline, str) or len(headline) > MAX_TITLE_CHARS:
        return _error(400, "invalid_field", f"Headline must be a string of at most {MAX_TITLE_CHARS} characters",
                      field="Headline")
    hashtags = body.get("Hashtags") or []
    if (not isinstance(hashtags, list) or len(hashtags) > MAX_HASHTAGS
            or not all(isinstance(t, str) and 0 < len(t.strip()) <= HASHTAG_MAX_CHARS + 1 for t in hashtags)):
        return _error(400, "invalid_field", f"Hashtags must be a list of at most {MAX_HASHTAGS} hashtags",
                      field="Hashtags")
    source_type = body.get("SourceType") or "article"
    if source_type not in settings.source_types:
        return _error(400, "invalid_field", f"SourceType must be one of {', '.join(settings.source_types)}",
                      field="SourceType")
    content_id = body.get("ContentId")
    if content_id is not None:
        if isinstance(content_id, bool) or not isinstance(content_id, (str, int)):
            return _error(400, "invalid_field", "ContentId must be a string or an integer", field="ContentId")
        content_id = str(content_id).strip()[:MAX_CONTENT_ID_CHARS] or None
    try:
        # The card's words (tag, callout, comparison, steps) are translated with the Bite.
        layout = bite_layout.parse(body.get("Layout"))
    except ValueError as e:
        return _error(400, "invalid_field", str(e), field="Layout")
    own = source.code if source else resolve(None, summary).code
    if own == target.code:
        return _error(422, "same_language", f"the Bite is already in {target.name}")
    req = TranslateRequest(headline=headline.strip(), summary=summary.strip(), target=target.code,
                           hashtags=tuple(t.strip() for t in hashtags), source=source.code if source else None,
                           source_type=source_type, content_id=content_id, layout=layout)
    return _queue(req, "Translation")


@bp.post("/v1/bite/card")
def write_bite_card():
    """The small pieces of a finished Bite's card, written by the model from the Bite (the
    author's, after any edits): `Kind` extras (a tag and a callout), comparison (two sides and a
    "Key shift") or steps (2-4 steps and a "Takeaway"). A job like a Bite: 202 and the stream,
    or `"Wait": true`. The author edits the answer and posts it in `Layout`. See app/bite_card.py."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    settings = _svc().settings
    kind = body.get("Kind") or "extras"
    if kind not in CARD_KINDS:
        return _error(400, "invalid_field", f"Kind must be one of {', '.join(CARD_KINDS)}", field="Kind")
    summary = body.get("Summary")
    if not isinstance(summary, str) or not summary.strip():
        return _error(400, "invalid_field", "Summary is required and must be a non-empty string", field="Summary")
    if length(summary) > settings.limits.max_chars:
        return _error(400, "invalid_field", f"Summary is over the Bite limit of {settings.limits.max_chars} "
                      "characters: a card is written from a Bite", field="Summary")
    headline = body.get("Headline") or ""
    if not isinstance(headline, str) or len(headline) > MAX_TITLE_CHARS:
        return _error(400, "invalid_field", f"Headline must be a string of at most {MAX_TITLE_CHARS} characters",
                      field="Headline")
    source_type = body.get("SourceType") or "article"
    if source_type not in settings.source_types:
        return _error(400, "invalid_field", f"SourceType must be one of {', '.join(settings.source_types)}",
                      field="SourceType")
    content_id = body.get("ContentId")
    if content_id is not None:
        if isinstance(content_id, bool) or not isinstance(content_id, (str, int)):
            return _error(400, "invalid_field", "ContentId must be a string or an integer", field="ContentId")
        content_id = str(content_id).strip()[:MAX_CONTENT_ID_CHARS] or None
    req = CardRequest(headline=headline.strip(), summary=summary.strip(), kind=kind,
                      source_type=source_type, content_id=content_id)
    return _queue(req, "Card")


def _job_or_404(job_id: str):
    job = _svc().queue.get(job_id)
    if job is None:
        return None, _error(404, "job_not_found", "no such job (it may have expired or the service restarted)")
    return job, None


# A job is followed under the endpoint that created it: /v1/bite/summary/<id> for a Bite,
# /v1/bite/translate/<id> for a translation. Either prefix serves any job id, so a caller that
# mixes them up still works. /v1/bite/jobs/<id> is the old name, deprecated.
@bp.get("/v1/bite/summary/<job_id>")
@bp.get("/v1/bite/translate/<job_id>")
@bp.get("/v1/bite/card/<job_id>")
@bp.get("/v1/bite/jobs/<job_id>")
def get_job(job_id: str):
    return _get_job(job_id)


@bp.get("/v1/bite/draft/<job_id>")
def get_draft_job(job_id: str):
    return _get_job(job_id, create=True)


def _get_job(job_id: str, create: bool = False):
    job, err = _job_or_404(job_id)
    if err:
        return err
    return jsonify(_envelope(_with_urls(_svc().queue.snapshot(job), create), f"Job {job.status}.")), 200


@bp.delete("/v1/bite/summary/<job_id>")
@bp.delete("/v1/bite/translate/<job_id>")
@bp.delete("/v1/bite/card/<job_id>")
@bp.delete("/v1/bite/jobs/<job_id>")
def cancel_job(job_id: str):
    return _cancel_job(job_id)


@bp.delete("/v1/bite/draft/<job_id>")
def cancel_draft_job(job_id: str):
    return _cancel_job(job_id, create=True)


def _cancel_job(job_id: str, create: bool = False):
    job, err = _job_or_404(job_id)
    if err:
        return err
    _svc().queue.cancel(job_id)
    return jsonify(_envelope(_with_urls(_svc().queue.snapshot(job), create), "Cancellation requested.")), 200


def _sse(event) -> str:
    return f"id: {event.seq}\nevent: {event.kind}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"


@bp.get("/v1/bite/summary/<job_id>/stream")
@bp.get("/v1/bite/translate/<job_id>/stream")
@bp.get("/v1/bite/card/<job_id>/stream")
@bp.get("/v1/bite/jobs/<job_id>/stream")
def stream_job(job_id: str):
    return _stream_job(job_id)


@bp.get("/v1/bite/draft/<job_id>/stream")
def stream_draft_job(job_id: str):
    return _stream_job(job_id, create=True)


def _stream_job(job_id: str, create: bool = False):
    job, err = _job_or_404(job_id)
    if err:
        return err
    raw_after = request.headers.get("Last-Event-ID") or request.args.get("after") or "0"
    try:
        after = max(0, int(raw_after))
    except ValueError:
        return _error(400, "invalid_field", "Last-Event-ID / after must be an integer", field="after")
    queue = _svc().queue
    heartbeat = _svc().settings.queue.heartbeat_sec

    def generate():
        nonlocal after
        yield "retry: 3000\n\n"
        while True:
            events = queue.wait_events(job, after, timeout=heartbeat)
            for event in events:
                if event.kind == "done" and isinstance(job.article, Article):
                    # Every Bite's done event names the BiteId it will be saved under; the draft's
                    # also carries BitePost.
                    data = {**event.data, "BiteId": job.bite_id}
                    if create:
                        data["BitePost"] = bite_post({
                            "Kind": "bite", "Result": event.data.get("Result"), "BiteId": job.bite_id,
                            "ContentId": job.article.content_id, "SourceType": job.article.source_type},
                            _source_slug)
                    event = type(event)(event.seq, event.kind, data)
                yield _sse(event)
                after = event.seq
            if job.done and after >= len(job.events):
                return
            if not events:
                yield ": keep-alive\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
    return Response(stream_with_context(generate()), mimetype="text/event-stream", headers=headers)


@bp.post("/v1/bite/measure")
def measure():
    """The length rule applied to a headline and summary, for the demo's "Publish" button and
    for the .NET team to cross-check their implementation against. The .NET server must still
    run the check itself on every save; calling this on the save path would make edits depend
    on the model VPS being up."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    lim, rt = _svc().settings.limits, _svc().settings.read_time
    out = {"CountRule": COUNT_RULE}
    ok = True
    for name, limit in (("Headline", lim.headline_max_chars), ("Summary", lim.max_chars)):
        value = body.get(name, "")
        if not isinstance(value, str):
            return _error(400, "invalid_field", f"{name} must be a string", field=name)
        value = value.strip()
        n = length(value)
        field_ok = 0 < n <= limit
        ok = ok and field_ok
        out[name] = {"Length": n, "Max": limit, "Ok": field_ok}
    out["ReadTimeSec"] = read_time_sec(body.get("Summary", "").strip(), words_per_minute=rt.words_per_minute,
                                       step_sec=rt.step_sec, minimum_sec=rt.minimum_sec)
    if "Hashtags" in body:
        # Optional: hashtags are their own field and never count towards the 750.
        out["Hashtags"] = check_hashtags(body["Hashtags"])
        ok = ok and out["Hashtags"]["Ok"]
    out["Ok"] = ok
    msg = "Within the limits." if ok else "Over a limit, or empty."
    return jsonify(_envelope(out, msg)), 200


@bp.get("/v1/bite/settings")
def get_settings():
    svc = _svc()
    lim = svc.settings.limits
    rt = svc.settings.read_time
    q = svc.settings.queue
    data = {
        "limits": {
            "max_chars": lim.max_chars,
            "target_chars": lim.target_chars,
            "min_chars": lim.min_chars,
            "lengthen_below": lim.lengthen_below,
            "headline_max_chars": lim.headline_max_chars,
            "max_emoji": lim.max_emoji,
            "min_sentence_ratio": lim.min_sentence_ratio,
            "count_rule": COUNT_RULE,
            "max_hashtags": MAX_HASHTAGS,
            "hashtag_max_chars": HASHTAG_MAX_CHARS,
        },
        "formats": [*({"id": f.id, "label": f.label} for f in FORMATS.values()),
                    {"id": "comparison", "label": "Comparison"}, {"id": "steps", "label": "Steps"}],
        "default_format": DEFAULT_FORMAT,
        "advanced": {
            "label": "Advanced Bite",
            "body_tokens": svc.settings.advanced.body_tokens,
            "min_figures": svc.settings.advanced.min_figures,
            "max_facts": MAX_FACTS,
        },
        "read_time": {
            "words_per_minute": rt.words_per_minute,
            "step_sec": rt.step_sec,
            "minimum_sec": rt.minimum_sec,
        },
        "queue": {
            "max_waiting": q.max_waiting,
            "job_ttl_sec": q.job_ttl_sec,
            "heartbeat_sec": q.heartbeat_sec,
        },
        "llm": {
            "model": svc.settings.llm.name,
            "temperature": svc.settings.llm.temperature,
        },
        "prompt_version": svc.summarizer.prompts.version,
    }
    return jsonify(_envelope(data, "Current Bite settings.")), 200


# section -> key -> (type, lowest, highest). Anything else in the body is refused.
_SETTING_RANGES = {
    "limits": {"max_chars": (int, 50, 10_000), "target_chars": (int, 20, 10_000),
               "min_chars": (int, 1, 10_000), "lengthen_below": (int, 0, 10_000),
               "headline_max_chars": (int, 10, 500), "max_emoji": (int, 0, 10),
               "min_sentence_ratio": (float, 0.1, 1.0)},
    "read_time": {"words_per_minute": (int, 50, 1_000), "minimum_sec": (int, 0, 600)},
    "queue": {"max_waiting": (int, 1, 1_000)},
    "llm": {"temperature": (float, 0.0, 2.0)},
}


@bp.post("/v1/bite/settings")
def update_settings():
    """Demo only (DEMO_PAGE=1): the /bonc Admin tab. Every field is checked before any is
    applied, so a refused request changes nothing. Nothing is saved: a restart goes back to
    settings.yaml."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error(400, "invalid_json", "the request body must be a JSON object")
    svc = _svc()
    targets = {"limits": svc.settings.limits, "read_time": svc.settings.read_time,
               "queue": svc.settings.queue, "llm": svc.settings.llm}
    changes: list[tuple[object, str, int | float]] = []
    for section, ranges in _SETTING_RANGES.items():
        given = body.get(section) or {}
        if not isinstance(given, dict):
            return _error(400, "invalid_field", f"{section} must be an object", field=section)
        for key, value in given.items():
            if key not in ranges:
                return _error(400, "invalid_field", f"{section}.{key} cannot be changed", field=key)
            kind, lo, hi = ranges[key]
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                return _error(400, "invalid_field", f"{key} must be a number", field=key)
            try:
                number = kind(value)
            except (TypeError, ValueError):
                return _error(400, "invalid_field", f"{key} must be a number", field=key)
            if not lo <= number <= hi:
                return _error(400, "invalid_field", f"{key} must be between {lo} and {hi}", field=key)
            changes.append((targets[section], key, number))

    lim = svc.settings.limits
    new = {k: v for obj, k, v in changes if obj is lim}
    max_chars = new.get("max_chars", lim.max_chars)
    target = new.get("target_chars", lim.target_chars)
    if target > max_chars:
        return _error(400, "invalid_field", f"target_chars must not be above max_chars ({max_chars})",
                      field="target_chars")
    # The length range must stay ordered: lengthen_below <= min_chars <= target_chars. Values
    # not sent follow a lowered target down, so the Admin tab can change the target alone.
    if "min_chars" in new and new["min_chars"] > target:
        return _error(400, "invalid_field", f"min_chars must not be above target_chars ({target})",
                      field="min_chars")
    min_chars = new.get("min_chars", min(lim.min_chars, target))
    if "lengthen_below" in new and new["lengthen_below"] > min_chars:
        return _error(400, "invalid_field", f"lengthen_below must not be above min_chars ({min_chars})",
                      field="lengthen_below")
    lengthen_below = new.get("lengthen_below", min(lim.lengthen_below, min_chars))
    for key, value in (("min_chars", min_chars), ("lengthen_below", lengthen_below)):
        if key not in new and value != getattr(lim, key):
            changes.append((lim, key, value))

    for obj, key, value in changes:
        setattr(obj, key, value)
    if hasattr(svc.client, "temperature"):
        # The client copied the temperature when it was built.
        svc.client.temperature = svc.settings.llm.temperature
    if changes:
        log.warning("runtime settings changed (demo): %s",
                    ", ".join(f"{k}={v}" for _, k, v in changes))
    return get_settings()


@bp.get("/v1/bite/admin/logs")
def admin_logs():
    limit_str = request.args.get("limit", "50")
    try:
        limit = max(1, min(200, int(limit_str)))
    except ValueError:
        limit = 50
    history = _svc().queue.history(limit=limit)
    return jsonify(_envelope(history, f"{len(history)} job logs retrieved.")), 200


@bp.delete("/v1/bite/admin/bites/<bite_id>")
def delete_bite(bite_id: str):
    return jsonify(_envelope({"BiteId": bite_id, "Status": "deleted"}, f"Bite {bite_id} deleted by admin.")), 200


# ------------------------------------------------------------------ User Auth & "Login as" (Localhost)
@bp.post("/api/userService/login")
@bp.post("/v1/auth/login")
def user_login():
    """Login or 'Login as' endpoint matching official BONC Swagger /api/userService/login."""
    body = request.get_json(silent=True) or {}
    email = body.get("EmailId") or body.get("email") or body.get("userId")
    name = body.get("name")
    role = body.get("role")
    company = body.get("company")
    password = body.get("Password") or body.get("password")
    res = _svc().engagement.login(email_or_id=email, password=password, name=name, role=role, company=company)
    return jsonify(_envelope(res, "Login successful.")), 200


@bp.get("/api/userService/users")
@bp.get("/v1/auth/users")
def user_list():
    users = _svc().engagement.list_users()
    return jsonify(_envelope(users, f"{len(users)} available users.")), 200


@bp.get("/api/userService/me")
@bp.get("/v1/auth/me")
def user_me():
    user = _svc().engagement.get_current_user()
    return jsonify(_envelope(user, "Current user profile.")), 200


# ------------------------------------------------------------------ Like Endpoints (Matching BONC Swagger)
@bp.post("/api/Article/like/<article_id>")
@bp.post("/api/Bite/like/<article_id>")
@bp.post("/v1/bite/<article_id>/like")
def article_like(article_id: str):
    """Toggle like on article/bite matching BONC Swagger /api/Article/like/{articleId}."""
    body = request.get_json(silent=True) or {}
    user_id = request.args.get("userId") or body.get("userId")
    res = _svc().engagement.toggle_like(article_id, user_id=user_id)
    return jsonify(_envelope(res, f"Like toggled for {article_id}.")), 200


@bp.post("/api/Post/togglePostLike")
def post_toggle_like():
    """Toggle like on a post matching BONC Swagger /api/Post/togglePostLike."""
    body = request.get_json(silent=True) or {}
    post_id = request.args.get("postId") or body.get("postId")
    user_id = request.args.get("userId") or body.get("userId")
    if not post_id:
        return _error(400, "invalid_field", "postId is required", field="postId")
    res = _svc().engagement.toggle_like(post_id, user_id=user_id)
    return jsonify(_envelope(res, f"Post like toggled for {post_id}.")), 200


# ------------------------------------------------------------------ View Endpoints (Brand New)
@bp.post("/api/Bite/view/<bite_id>")
@bp.post("/v1/bite/<bite_id>/view")
@bp.post("/api/Article/view/<bite_id>")
def bite_view(bite_id: str):
    """Brand new view tracking endpoint for Bites and Articles."""
    body = request.get_json(silent=True) or {}
    user_id = request.args.get("userId") or body.get("userId")
    res = _svc().engagement.record_view(bite_id, user_id=user_id)
    return jsonify(_envelope(res, f"View recorded for {bite_id}.")), 200


# ------------------------------------------------------------------ Engagement Stats Endpoints
@bp.get("/v1/bite/<target_id>/stats")
@bp.get("/api/Bite/stats/<target_id>")
def get_stats(target_id: str):
    user_id = request.args.get("userId")
    res = _svc().engagement.get_stats(target_id, user_id=user_id)
    return jsonify(_envelope(res, f"Stats for {target_id}.")), 200


@bp.get("/v1/bite/stats")
@bp.get("/api/Bite/stats")
def get_all_stats():
    user_id = request.args.get("userId")
    res = _svc().engagement.get_all_stats(user_id=user_id)
    return jsonify(_envelope(res, "All engagement stats.")), 200


@bp.get("/demo/staging")
def staging_status():
    """For the /bonc demo: whether POST /v1/bite/draft/save can save, and where."""
    svc = _svc()
    db = svc.settings.db
    ready = bool(db.configured and svc.settings.backend_url)
    missing = [name for name, ok in (("BITE_DB_SERVER/NAME/USER", db.configured),
                                     ("BONC_BACKEND_URL", svc.settings.backend_url)) if not ok]
    return jsonify(_envelope({"Configured": ready, "Database": db.database if db.configured else None,
                              "BackendUrl": svc.settings.backend_url, "Missing": missing},
                             "Saving is set up." if ready else "Set " + " and ".join(missing) + " in .env.")), 200


@bp.get("/demo")
def demo_page():
    """Browser demo UI. Enabled with DEMO_PAGE=1; never on in production."""
    if not _svc().settings.demo_page:
        return _error(404, "not_found", "demo page disabled (set DEMO_PAGE=1)")
    return send_from_directory(STATIC_DIR, "demo.html")


@bp.get("/")
def root():
    """With the demo on, the bare address opens the BONC demo. Otherwise, a pointer to the
    API docs and the health checks."""
    if _svc().settings.demo_page:
        return redirect("/bonc", code=302)
    root = request.script_root
    return jsonify(_envelope({"service": "bonc-bite", "model": _svc().settings.llm.name, "docs": f"{root}/docs",
                              "openapi": f"{root}/openapi.yaml", "health": f"{root}/health",
                              "ready": f"{root}/ready"},
                             "BONC Bite summarizer.")), 200


@bp.get("/docs")
@bp.get("/docs/<path:name>")
def docs_page(name: str = "index.html"):
    """Swagger UI for the API (app/static/openapi.yaml). Always served, in production too: it is
    the API's documentation and holds nothing secret. The page's own links carry the path
    prefix the API is served under (request.script_root, e.g. /svm/bites behind nginx)."""
    if name != "index.html":
        return send_from_directory(STATIC_DIR / "swagger", name)
    root = request.script_root
    page = (STATIC_DIR / "swagger" / "index.html").read_text(encoding="utf-8")
    page = page.replace('"/docs/', f'"{root}/docs/').replace('url: "/openapi.yaml"', f'url: "{root}/openapi.yaml"')
    return Response(page, mimetype="text/html")


@bp.get("/openapi.yaml")
def openapi_spec():
    """The spec, with its server set to where the API is served, so Swagger's "Try it out"
    calls this API and not the root of a shared domain. Without DEMO_PAGE=1 (staging,
    production) the demo-only endpoints - tagged "(demo only)", 404 there - are left out, so no
    one builds on them."""
    spec = (STATIC_DIR / "openapi.yaml").read_text(encoding="utf-8")
    spec = spec.replace("\n  - url: /\n", f"\n  - url: {request.script_root or ''}/\n", 1)
    if not _svc().settings.demo_page:
        spec = _without_demo_only(spec)
    return Response(spec, mimetype="application/yaml")


DEMO_ONLY_TAG = "(demo only)"


def _without_demo_only(spec_text: str) -> str:
    """The spec without the operations (and tags) marked "(demo only)"."""
    import yaml

    spec = yaml.safe_load(spec_text)
    for path in list(spec.get("paths", {})):
        item = spec["paths"][path]
        for method in [m for m, op in item.items()
                       if isinstance(op, dict) and any(DEMO_ONLY_TAG in t for t in op.get("tags", []))]:
            del item[method]
        if not any(m in item for m in ("get", "post", "put", "patch", "delete")):
            del spec["paths"][path]
    spec["tags"] = [t for t in spec.get("tags", []) if DEMO_ONLY_TAG not in t.get("name", "")]

    class _Dumper(yaml.SafeDumper):
        pass

    def _text(dumper, value):   # long descriptions stay readable blocks
        return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)
    _Dumper.add_representer(str, _text)
    return yaml.dump(spec, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=1000)


@bp.get("/bonc")
@bp.get("/bonc/<path:name>")
def bonc_page(name: str = "index.html"):
    """BONC Bite in the BONC Network web look: home feed, Bites strip, write article, the
    author's preview and the story viewer. Enabled with DEMO_PAGE=1, like /demo."""
    if not _svc().settings.demo_page:
        return _error(404, "not_found", "demo pages disabled (set DEMO_PAGE=1)")
    return send_from_directory(STATIC_DIR / "bonc", name)


@bp.get("/demo/bite-length.js")
def demo_length_js():
    if not _svc().settings.demo_page:
        return _error(404, "not_found", "demo page disabled (set DEMO_PAGE=1)")
    return send_from_directory(STATIC_DIR, "bite-length.js", mimetype="text/javascript")


@bp.get("/demo/samples.json")
def demo_samples():
    if not _svc().settings.demo_page:
        return _error(404, "not_found", "demo page disabled (set DEMO_PAGE=1)")
    rows = []
    if SAMPLES_FILE.exists():
        for line in SAMPLES_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return jsonify(_envelope(rows, f"{len(rows)} sample articles.")), 200


@bp.get("/health")
def health():
    return jsonify(_envelope({"status": "ok"}, "Service is healthy.")), 200


@bp.get("/ready")
def ready():
    svc = _svc()
    model_ok, model_detail = svc.client.health()
    lim = svc.settings.limits
    body = {
        "model_server": "ok" if model_ok else model_detail,
        "model": svc.settings.llm.name,
        "prompt_version": svc.summarizer.prompts.version,
        "limits": {"max_chars": lim.max_chars, "target_chars": lim.target_chars, "min_chars": lim.min_chars,
                   "headline_max_chars": lim.headline_max_chars, "count_rule": COUNT_RULE},
        "queue": svc.queue.stats(),
        # Fails OPEN when SERVICE_TOKEN is unset - a deploy check must see "enforced".
        "service_auth": "enforced" if svc.settings.service_token else "open",
        # Whether this server adds the Bite alerts (BITE_ALERTS=1, app/bite_alerts.py)
        "bite_alerts": ("off" if svc.alerts is None else
                        {"status": "failing" if svc.alerts.last_error else "on", "added": dict(svc.alerts.sent)}),
    }
    if not model_ok:
        return jsonify(_envelope({"status": "not_ready", **body}, "Model server not ready.", success=False)), 503
    return jsonify(_envelope({"status": "ready", **body}, "Service is ready.")), 200


@bp.app_errorhandler(404)
def _not_found(_e):
    return _error(404, "not_found", "no such endpoint")


@bp.app_errorhandler(405)
def _not_allowed(_e):
    return _error(405, "method_not_allowed", "method not allowed on this endpoint")


@bp.app_errorhandler(500)
def _server_error(_e):
    return _error(500, "internal_error", "internal error")
