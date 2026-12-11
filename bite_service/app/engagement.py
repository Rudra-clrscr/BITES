"""Engagement and User Authentication store for Localhost BONC Bite demo.

DEMO ONLY. In BONC, members, login, likes and views belong to the .NET server. The routes that
use this store are served only with DEMO_PAGE=1 (see api._DEMO_ONLY) and are not in the contract.

Handles:
  - User accounts and 'Login as' feature for switching profiles on localhost
  - Real like counts and multi-user like toggling per user
  - Real view counts and unique impression tracking
  - File persistence on localhost
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger("bite.engagement")

# Read when a store is built, so the test suite can point it at a temporary file.
DEFAULT_STATE_FILE = Path(__file__).resolve().parent / "data" / "engagement_state.json"

DEMO_USERS: list[dict[str, Any]] = [
    {
        "id": "u-rudra",
        "email": "rudra@boncnetwork.com",
        "name": "Rudra Pratap Singh",
        "role": "Packaging Innovator & Business Director",
        "company": "Rudra Logistics & Packaging",
        "avatar": "RP",
    },
    {
        "id": "u-asha",
        "email": "asha@greenpack.com",
        "name": "Asha Rao",
        "role": "Founder, GreenPack Industries",
        "company": "GreenPack Industries",
        "avatar": "AR",
    },
    {
        "id": "u-neha",
        "email": "neha@agrolink.com",
        "name": "Neha Kapoor",
        "role": "CEO, AgroLink Exports",
        "company": "AgroLink Exports",
        "avatar": "NK",
    },
    {
        "id": "u-rajesh",
        "email": "rajesh@apexlogistics.com",
        "name": "Rajesh Sharma",
        "role": "Director, Apex Logistics",
        "company": "Apex Logistics",
        "avatar": "RS",
    },
    {
        "id": "u-vikram",
        "email": "vikram@synthchem.com",
        "name": "Vikram Patel",
        "role": "Procurement Head, SynthChem",
        "company": "SynthChem India",
        "avatar": "VP",
    },
]

# Baseline engagement for known seed demo items
SEED_BASELINES: dict[str, dict[str, int]] = {
    "seed-1": {"likes": 182, "views": 2300},
    "seed-2": {"likes": 77, "views": 1100},
    "seed-3": {"likes": 54, "views": 640},
    "synthetic-en-1": {"likes": 142, "views": 1850},
    "synthetic-hi-1": {"likes": 89, "views": 940},
}


class EngagementStore:
    def __init__(self, storage_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._storage_path = storage_path if storage_path is not None else DEFAULT_STATE_FILE

        self._users: dict[str, dict[str, Any]] = {u["id"]: dict(u) for u in DEMO_USERS}
        self._active_user_id: str = "u-rudra"
        # target_id -> {"base_likes": int, "base_views": int, "liked_users": set, "viewers": set, "views_extra": int}
        self._items: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            if self._storage_path and self._storage_path.exists():
                data = json.loads(self._storage_path.read_text(encoding="utf-8"))
                self._active_user_id = data.get("active_user_id", "u-rudra")
                for u in data.get("custom_users", []):
                    if isinstance(u, dict) and "id" in u:
                        self._users[u["id"]] = u

                for target_id, item_data in data.get("items", {}).items():
                    self._items[target_id] = {
                        "base_likes": item_data.get("base_likes", 0),
                        "base_views": item_data.get("base_views", 0),
                        "liked_users": set(item_data.get("liked_users", [])),
                        "viewers": set(item_data.get("viewers", [])),
                        "views_extra": item_data.get("views_extra", 0),
                    }
        except Exception as e:
            log.warning("Could not load engagement state from %s: %s", self._storage_path, e)

    def _save(self) -> None:
        if not self._storage_path:
            return
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            custom_users = [u for u in self._users.values() if u["id"] not in {d["id"] for d in DEMO_USERS}]
            items_export = {}
            for target_id, d in self._items.items():
                items_export[target_id] = {
                    "base_likes": d["base_likes"],
                    "base_views": d["base_views"],
                    "liked_users": list(d["liked_users"]),
                    "viewers": list(d["viewers"]),
                    "views_extra": d["views_extra"],
                }
            payload = {
                "active_user_id": self._active_user_id,
                "custom_users": custom_users,
                "items": items_export,
            }
            self._storage_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            log.warning("Could not persist engagement state to %s: %s", self._storage_path, e)

    def _ensure_item(self, target_id: str) -> dict[str, Any]:
        if target_id not in self._items:
            base = SEED_BASELINES.get(target_id, {"likes": 0, "views": 0})
            self._items[target_id] = {
                "base_likes": base["likes"],
                "base_views": base["views"],
                "liked_users": set(),
                "viewers": set(),
                "views_extra": 0,
            }
        return self._items[target_id]

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._users.values())

    def get_current_user(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._users.get(self._active_user_id, DEMO_USERS[0]))

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            u = self._users.get(user_id)
            return dict(u) if u else None

    def login(self, email_or_id: str | None = None, password: str | None = None,
              name: str | None = None, role: str | None = None, company: str | None = None) -> dict[str, Any]:
        with self._lock:
            found_user = None
            if email_or_id:
                clean_id = email_or_id.strip().lower()
                for u in self._users.values():
                    if u["id"].lower() == clean_id or u["email"].lower() == clean_id:
                        found_user = u
                        break

            if not found_user and name and name.strip():
                # Register custom demo user
                clean_name = name.strip()
                slug = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-") or "user"
                user_id = f"u-{slug}"
                initials = "".join([part[0].upper() for part in clean_name.split()[:2]]) or "U"
                new_user = {
                    "id": user_id,
                    "email": f"{slug}@boncnetwork.com",
                    "name": clean_name,
                    "role": (role or "Member").strip(),
                    "company": (company or "BONC Member Business").strip(),
                    "avatar": initials,
                }
                self._users[user_id] = new_user
                found_user = new_user

            if not found_user:
                found_user = self._users.get("u-rudra", DEMO_USERS[0])

            self._active_user_id = found_user["id"]
            self._save()

            return {
                "Token": f"bonc_local_token_{found_user['id']}",
                "UserId": found_user["id"],
                "User": dict(found_user),
            }

    def toggle_like(self, target_id: str, user_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            if not user_id:
                user_id = self._active_user_id

            item = self._ensure_item(target_id)
            liked_users = item["liked_users"]

            if user_id in liked_users:
                liked_users.remove(user_id)
                liked = False
            else:
                liked_users.add(user_id)
                liked = True

            total_likes = max(0, item["base_likes"] + len(liked_users))
            self._save()

            return {
                "TargetId": target_id,
                "UserId": user_id,
                "Liked": liked,
                "LikesCount": total_likes,
            }

    def record_view(self, target_id: str, user_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            item = self._ensure_item(target_id)
            item["views_extra"] += 1
            if user_id:
                item["viewers"].add(user_id)

            total_views = item["base_views"] + item["views_extra"]
            unique_viewers = max(len(item["viewers"]), 1 if user_id else 0)
            self._save()

            return {
                "TargetId": target_id,
                "ViewsCount": total_views,
                "UniqueViewers": unique_viewers,
            }

    def get_stats(self, target_id: str, user_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            if not user_id:
                user_id = self._active_user_id

            item = self._ensure_item(target_id)
            total_likes = max(0, item["base_likes"] + len(item["liked_users"]))
            total_views = item["base_views"] + item["views_extra"]
            liked = user_id in item["liked_users"]

            return {
                "TargetId": target_id,
                "LikesCount": total_likes,
                "ViewsCount": total_views,
                "Liked": liked,
            }

    def get_all_stats(self, user_id: str | None = None) -> dict[str, dict[str, Any]]:
        with self._lock:
            if not user_id:
                user_id = self._active_user_id

            result = {}
            for target_id, item in self._items.items():
                total_likes = max(0, item["base_likes"] + len(item["liked_users"]))
                total_views = item["base_views"] + item["views_extra"]
                liked = user_id in item["liked_users"]
                result[target_id] = {
                    "LikesCount": total_likes,
                    "ViewsCount": total_views,
                    "Liked": liked,
                }
            return result
