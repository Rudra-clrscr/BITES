"""BONC Bite summarizer service."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import Settings
from app.engagement import EngagementStore
from app.jobs import JobQueue
from app.llm import LlamaServerClient, LlmClient
from app.summarizer import Summarizer


@dataclass
class BiteService:
    settings: Settings
    client: LlmClient
    summarizer: Summarizer
    queue: JobQueue
    engagement: EngagementStore = field(default_factory=EngagementStore)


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
    app.extensions["bite"] = BiteService(settings, client, summarizer, queue, engagement)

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
