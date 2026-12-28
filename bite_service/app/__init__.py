"""BONC Bite summarizer service."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app.bite_admin import BiteAdmin
from app.bite_alerts import AlertWatcher
from app.bite_store import BiteStore
from app.config import Settings
from app.engagement import EngagementStore
from app.jobs import JobQueue
from app.llm import LlamaServerClient, LlmClient
from app.member_auth import MemberAuth
from app.notifications import Notifications
from app.summarizer import Summarizer


@dataclass
class BiteService:
    settings: Settings
    client: LlmClient
    summarizer: Summarizer
    queue: JobQueue
    engagement: EngagementStore = field(default_factory=EngagementStore)
    store: BiteStore | None = None      # POST /v1/bite/draft/save: None until the database is set
    members: MemberAuth | None = None   # who a sign-in token belongs to: None without BONC_BACKEND_URL
    alerts: AlertWatcher | None = None  # Bite alerts in the bell: None unless BITE_ALERTS=1
    admin: BiteAdmin | None = None      # the Bites admin module (/admin): None until the database is set
    notifications: Notifications | None = None   # a member's notifications: None until the database is set


def create_app(settings: Settings | None = None, client: LlmClient | None = None,
               start_worker: bool = True, engagement: EngagementStore | None = None) -> Flask:
    settings = settings or Settings.load()
    client = client or LlamaServerClient.from_settings(settings.llm)
    summarizer = Summarizer(settings, client)
    queue = JobQueue(summarizer, settings.queue)
    engagement = engagement or EngagementStore()
    if start_worker:
        queue.start()

    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    app.config["MAX_CONTENT_LENGTH"] = settings.input.max_body_chars * 4 + 16_384  # UTF-8 worst case
    app.extensions["bite"] = BiteService(
        settings, client, summarizer, queue, engagement,
        store=BiteStore(settings.db) if settings.db.configured else None,
        members=MemberAuth(settings.backend_url) if settings.backend_url else None,
        admin=BiteAdmin(settings.db) if settings.db.configured else None,
        notifications=Notifications(settings.db) if settings.db.configured else None)

    store = app.extensions["bite"].store
    if store is not None and start_worker:
        import threading
        threading.Thread(target=store.warm, name="bite-db-warm", daemon=True).start()
    if settings.alerts.enabled and settings.db.configured and start_worker:
        app.extensions["bite"].alerts = AlertWatcher(settings.db, settings.alerts)
        app.extensions["bite"].alerts.start()

    from app.api import bp
    app.register_blueprint(bp)

    # Behind nginx (the only way in on a server: the API listens on 127.0.0.1). With URL_PREFIX
    # nginx serves the API under a path of a shared domain (e.g. /svm/bites), strips it and sends
    # it as X-Forwarded-Prefix; this puts it in request.script_root, so the links the API hands
    # out (StreamUrl, the Swagger page and its spec) carry it.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_prefix=1)

    if not settings.service_token:
        logging.getLogger("bite").warning(
            "SERVICE_TOKEN is not set: the /v1/bite endpoints are open to all.")
    return app
