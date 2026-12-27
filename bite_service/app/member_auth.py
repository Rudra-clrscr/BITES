"""Who is saving a Bite: the BONC member a sign-in token belongs to, checked with the BONC backend.

POST /v1/bite/draft/save writes the Bite with that member as its author, so the author can never
come from the request itself. The token is the member's BONC sign-in token (the AuthToken of
POST /api/userService/login). The check, as in the moderation service (D:\\BONC\\flask_api):

    1. read which member the token names (its UserRowId claim; NOT trusted on its own),
    2. GET {BONC_BACKEND_URL}/api/userService/getUserDetail?userRowId=<it>, with the token:
       the backend checks the token's signature and expiry (401 when it is not valid),
    3. the answer must be that same member, and an active one.

Acceptances are remembered for a few minutes (by a hash of the token, never the token itself),
so an author saving twice costs one check. Refusals and failures are asked again every time.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import time

import requests

log = logging.getLogger("bite.member_auth")

CACHE_SEC = 300
TIMEOUT_SEC = 10


ADMIN_ROLES = {"admin", "superadmin"}   # may delete anyone's Bite, as on the backend


def _roles(detail: dict) -> list[str]:
    """The member's roles. `UserRoles` is a string ("Basic", or several joined by commas);
    `RoleNames`/`RoleName` are read too, as the moderation service does."""
    out: list[str] = []
    for key in ("UserRoles", "RoleNames", "RoleName", "Roles"):
        value = detail.get(key)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                out += [r.strip() for r in re.split(r"[,;|]", item) if r.strip()]
    return out


class InvalidToken(Exception):
    """The token is missing, not a BONC sign-in token, refused by the backend, or the member is inactive."""


class AuthUnavailable(Exception):
    """The backend could not be asked, or gave an answer that cannot be trusted."""


def _claims(token: str) -> dict:
    """The JWT's payload, unchecked: only to learn which member to ask the backend about."""
    parts = token.split(".")
    if len(parts) != 3 or len(token) > 8192:
        return {}
    try:
        data = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


class MemberAuth:
    def __init__(self, backend_url: str, *, clock=time.monotonic, http=requests.get, post=requests.post):
        self.url = backend_url.rstrip("/") + "/api/userService/getUserDetail"
        self.login_url = backend_url.rstrip("/") + "/api/userService/login"
        self.clock = clock
        self.http = http
        self.post = post
        self._ok: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def login(self, email: str, password: str) -> dict:
        """Sign in with the backend's own POST /api/userService/login, for the Bites admin page
        (the backend does not let a browser on another domain call it). The email and password
        are passed on once and never kept or logged. {"AuthToken", "ExpiresAt"}, or raises
        InvalidToken (refused: wrong email or password) / AuthUnavailable."""
        try:
            r = self.post(self.login_url, json={"EmailId": email, "Password": password}, timeout=TIMEOUT_SEC,
                          headers={"Accept": "application/json"})
        except requests.RequestException as e:
            raise AuthUnavailable(f"could not reach the BONC backend to sign in ({type(e).__name__})") from e
        try:
            body = r.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise AuthUnavailable(f"the BONC backend answered {r.status_code} to the sign-in, not in JSON")
        data = body.get("Data") if isinstance(body.get("Data"), dict) else body
        token = data.get("AuthToken") if isinstance(data, dict) else None
        if body.get("Success") is False or not isinstance(token, str) or not token.strip():
            if r.status_code >= 500:
                raise AuthUnavailable(f"the BONC backend answered {r.status_code} to the sign-in")
            raise InvalidToken(str(body.get("Message") or "The email or password is not right."))
        return {"AuthToken": token.strip(), "ExpiresAt": data.get("TokenExpireDate")}

    def member(self, token: str) -> dict:
        """{"UserRowId", "Name", "Admin"} of the token's member, or raises InvalidToken /
        AuthUnavailable."""
        token = (token or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        if not token:
            raise InvalidToken("a BONC sign-in token is required: sign in to BONC")
        key = hashlib.sha256(token.encode()).hexdigest()
        now = self.clock()
        with self._lock:
            hit = self._ok.get(key)
            if hit and hit[0] > now:
                return hit[1]
        user_id = str(_claims(token).get("UserRowId") or "").strip()
        if not user_id or len(user_id) > 128:
            raise InvalidToken("not a BONC sign-in token (it names no member)")
        try:
            r = self.http(self.url, params={"userRowId": user_id}, timeout=TIMEOUT_SEC,
                          headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        except requests.RequestException as e:
            raise AuthUnavailable(f"could not reach the BONC backend to check the sign-in ({type(e).__name__})") from e
        if r.status_code in (401, 403):
            raise InvalidToken("the BONC sign-in token is not valid or has expired: sign in again")
        if r.status_code != 200:
            raise AuthUnavailable(f"the BONC backend answered {r.status_code} to the sign-in check")
        try:
            body = r.json()
        except ValueError as e:
            raise AuthUnavailable("the BONC backend's sign-in check did not answer in JSON") from e
        detail = body.get("Data") if isinstance(body, dict) and isinstance(body.get("Data"), dict) else body
        if not isinstance(detail, dict) or (isinstance(body, dict) and body.get("Success") is False):
            raise AuthUnavailable("the BONC backend's sign-in check gave no member")
        if str(detail.get("UserRowId") or "").strip().lower() != user_id.lower():
            raise AuthUnavailable("the BONC backend answered for a different member than the token names")
        if detail.get("IsActive") is False or detail.get("IsDeleted") is True:
            raise InvalidToken("this BONC account is not active")
        name = " ".join(str(detail.get(k) or "").strip() for k in ("FirstName", "LastName")).strip()
        member = {"UserRowId": user_id.lower(), "Name": name or detail.get("FullName") or None,
                  "Admin": any(r.lower() in ADMIN_ROLES for r in _roles(detail))}
        with self._lock:
            self._ok[key] = (now + CACHE_SEC, member)
        return member
