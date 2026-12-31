import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CONTRACTS = ROOT.parent / "contracts"


@pytest.fixture(autouse=True)
def _ignore_developer_env(monkeypatch):
    """Keep the suite independent of bite_service/.env, as the moderation suite does: a
    SERVICE_TOKEN or LLM_BASE_URL a developer keeps there must not leak into the tests."""
    for name in ("SERVICE_TOKEN", "LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "BITE_SETTINGS", "DEMO_PAGE",
                 "BONC_BACKEND_URL",
                 "BITE_DB_SERVER", "BITE_DB_PORT", "BITE_DB_NAME", "BITE_DB_USER", "BITE_DB_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("TRANSLATE_MODEL", raising=False)


@pytest.fixture(autouse=True)
def _no_lengthen_retry_by_default(monkeypatch):
    """Canned answers in the tests are short summaries of long articles, so the "expand it"
    retry would ask the scripted client for an answer it does not have. Off unless a test
    turns it on (settings.retries.lengthen = 1); settings.yaml still has it on."""
    from app import config
    original = config.Retries.__init__

    def init(self, *args, **kwargs):
        kwargs.setdefault("lengthen", 0)
        kwargs.setdefault("language", 0)     # same for the "wrong language" retry
        kwargs.setdefault("translate_fallback", 0)   # and for its translation after that
        original(self, *args, **kwargs)

    monkeypatch.setattr(config.Retries, "__init__", init)


@pytest.fixture(autouse=True)
def _private_engagement_state(monkeypatch, tmp_path):
    """The demo's likes and logins go to a file of each test's own, never the developer's
    app/data/engagement_state.json."""
    from app import engagement
    monkeypatch.setattr(engagement, "DEFAULT_STATE_FILE", tmp_path / "engagement_state.json")
