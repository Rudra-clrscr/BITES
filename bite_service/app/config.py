"""Settings loaded from config/settings.yaml, with env-var overrides.

Env overrides (all optional):
    BITE_SETTINGS     path to the settings YAML
    LLM_BASE_URL      llama-server (or any OpenAI-compatible endpoint) base URL
    LLM_MODEL         the model's name on the model server (bonc-bg-ai on Ollama)
    MODEL_NAME        the model's name as shown: Result.Model, /ready (default "BONC B&G AI")
    LLM_API_KEY       sent as a bearer token to the model server, if it wants one
    SERVICE_TOKEN     when set, every /v1/bite call must send `Authorization: Bearer <token>`.
                      Unset (the BONC setup) means the endpoints are open to all.
                      GET /ready reports `service_auth: open|enforced`.
    DEMO_PAGE         1 to serve the browser demo at /demo (off by default; never in production)
    BONC_BACKEND_URL  the BONC backend (https://stageapi.boncnetwork.com on Staging). POST
                      /v1/bite/draft/save asks it who a member's sign-in token belongs to.
    BITE_DB_SERVER, BITE_DB_PORT (1433), BITE_DB_NAME, BITE_DB_USER, BITE_DB_PASSWORD
                      the BONC SQL Server database POST /v1/bite/draft/save writes Bites to
                      (app/bite_store.py). Unset: saving is off (503 db_not_configured).
    BITE_ALERTS       1 to add Bite alerts to the BONC notification bell (app/bite_alerts.py);
                      0 off. Overrides `alerts.enabled` in settings.yaml. Needs the database.

Values can also come from bite_service/.env (gitignored); real env vars win.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS = PROJECT_ROOT / "config" / "settings.yaml"
load_dotenv(PROJECT_ROOT / ".env")


@dataclass
class Limits:
    max_chars: int = 750
    target_chars: int = 700
    min_chars: int = 550
    lengthen_below: int = 500
    headline_max_chars: int = 80
    max_emoji: int = 1
    min_sentence_ratio: float = 0.5

    def __post_init__(self):
        if not 0 < self.target_chars <= self.max_chars:
            raise ValueError("limits.target_chars must be between 1 and limits.max_chars")
        if not 0 < self.min_chars <= self.target_chars:
            raise ValueError("limits.min_chars must be between 1 and limits.target_chars")
        if not 0 <= self.lengthen_below <= self.min_chars:
            raise ValueError("limits.lengthen_below must be between 0 and limits.min_chars")
        if self.headline_max_chars < 1:
            raise ValueError("limits.headline_max_chars must be at least 1")


@dataclass
class Retries:
    shorten: int = 1
    lengthen: int = 1
    invalid_output: int = 1
    facts: int = 1      # Advanced Bite: extra attempts when it misses figures or has wrong ones
    language: int = 1   # extra attempts when the Bite came back in another script than expected
    repeats: int = 1    # fresh attempts, with llm.loop_presence_penalty, when the points loop
    translate_fallback: int = 1  # 1: a Bite still in another language after `language` is
                                 # translated into its article's language; 0: flagged only


@dataclass
class SuggestSettings:
    """Suggested hashtags in more languages than the Bite's own (Result.SuggestedHashtags): its
    key terms translated, by one short model call after the Bite. Off (no languages) unless
    settings.yaml names them."""
    languages: tuple = ()   # codes of app/language.LANGUAGES, e.g. ("en", "hi")


@dataclass
class AdvancedSettings:
    """Advanced Bite: built on the article's facts and figures (see Summarizer.summarize)."""
    body_tokens: int = 1400        # more of the article than input.body_tokens: the figures are
                                   # often past the opening, which is where the theory is
    extra_output_tokens: int = 300  # on top of llm.max_tokens, for the facts list
    min_figures: int = 5           # the Bite should use at least this many of the article's
                                   # figures (or all of them, if it has fewer)

    def __post_init__(self):
        if self.body_tokens < 1 or self.extra_output_tokens < 0 or self.min_figures < 0:
            raise ValueError("advanced: body_tokens must be at least 1, the others at least 0")


@dataclass
class InputBudget:
    max_body_chars: int = 100_000
    body_tokens: int = 700
    tail_tokens: int = 120
    heading_tokens: int = 80
    title_tokens: int = 60
    latin_chars_per_token: float = 3.5
    devanagari_chars_per_token: float = 1.8
    other_chars_per_token: float = 1.8


@dataclass
class LlmSettings:
    base_url: str = "http://127.0.0.1:8080"
    model: str = "gemma-4-e4b-it-q4_k_m"
    # The Bite model's name wherever it is shown: Result.Model and /ready "model". `model` is
    # only what the model server calls it.
    name: str = "BONC B&G AI"
    api_key: str | None = None
    temperature: float = 0.3
    max_tokens: int = 900
    connect_timeout_sec: float = 5
    first_token_timeout_sec: float = 120
    total_timeout_sec: float = 240
    extra_body: dict = field(default_factory=dict)
    loop_presence_penalty: float = 1.5   # only for the retry of a Bite whose points repeat


@dataclass
class TranslatorSettings:
    """The translation model (app/translate.py): a model made only to translate, on the same model
    server as the Bite model. It makes every translation but those out of `bite_model_sources`.
    Settings.load requires `model`; it is empty only in Settings(), which the unit tests build, so
    their scripted answers stay the Bite model's."""
    model: str = ""             # its name on the model server; TRANSLATE_MODEL wins over it
    name: str = "BONC B&G AI Translate"   # Result.Model of a translation it made
    bite_model_sources: tuple = ("hi-Latn",)   # read by the Bite model: Hinglish
    temperature: float = 0.1    # its makers give 0.7; 0.1 makes up fewer words (settings.yaml)
    max_tokens: int = 1600


@dataclass
class QueueSettings:
    max_waiting: int = 20
    job_ttl_sec: int = 900
    heartbeat_sec: int = 15


@dataclass
class ReadTime:
    words_per_minute: int = 200
    step_sec: int = 5
    minimum_sec: int = 5


@dataclass
class Prompts:
    version: str
    system: str
    shorten: str
    lengthen: str = ""
    tags_only: str = ""   # key terms + hashtags for an article used as its own Bite
    advanced: str = ""    # Advanced Bite: follows the format's instruction
    facts_fix: str = ""   # Advanced Bite: the retry when figures are missing or wrong
    include_facts: str = ""  # Advanced Bite: the facts the author asked to have in it
    language_restart: str = ""  # the fresh attempt when a Bite is not in its article's language
    own_headline: str = ""      # the author wrote the title: the model writes no headline
    card_takeaway: str = ""     # Format comparison / steps: a takeaway short enough for its callout
    terms_translate: str = ""   # key terms into other languages, for suggested hashtags
    translate_system: str = ""  # translation of a Bite on request (POST /v1/bite/translate)
    translate: str = ""
    translate_fix: str = ""     # added when the translation came back in the wrong language
    translate_words: str = ""   # and names the words that were not words of it ({words})
    translate_names: str = ""   # added when names of the Bite were left out ({names})
    translator: str = ""        # the translation model's prompt ({language}, {text}): no JSON
    translator_hinglish: str = ""   # its prompt for Hinglish: everyday Hindi, in Devanagari ({text})
    # format id (app/formats.py) -> the instruction that follows the article
    formats: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "Prompts":
        from app.formats import FORMATS

        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        missing = [k for k in ("version", "system", "shorten", "lengthen", "tags_only", "advanced",
                                "facts_fix", "include_facts", "language_restart",
                                "own_headline", "terms_translate", "translate_system", "translate", "translate_fix",
                                "translator", "translator_hinglish", "formats")
                   if not raw.get(k)]
        if missing:
            raise ValueError(f"{path}: missing {', '.join(missing)}")
        formats = raw["formats"]
        if not isinstance(formats, dict):
            raise ValueError(f"{path}: formats must be a mapping of format id to instruction")
        missing = [f for f in FORMATS if not formats.get(f)]
        if missing:
            raise ValueError(f"{path}: formats has no instruction for {', '.join(missing)}")
        return cls(version=str(raw["version"]), system=raw["system"], shorten=raw["shorten"],
                   lengthen=raw["lengthen"], tags_only=raw["tags_only"],
                   advanced=raw["advanced"], facts_fix=raw["facts_fix"],
                   include_facts=raw["include_facts"],
                   language_restart=raw["language_restart"], own_headline=raw["own_headline"],
                   card_takeaway=str(raw.get("card_takeaway") or ""),
                   terms_translate=raw["terms_translate"],
                   translate_system=raw["translate_system"], translate=raw["translate"],
                   translate_fix=raw["translate_fix"],
                   translate_words=str(raw.get("translate_words") or ""),
                   translate_names=str(raw.get("translate_names") or ""),
                   translator=str(raw.get("translator") or ""),
                   translator_hinglish=str(raw.get("translator_hinglish") or ""),
                   formats={k: str(v) for k, v in formats.items()})


@dataclass
class AlertSettings:
    """Bite alerts in the BONC notification bell (app/bite_alerts.py)."""
    enabled: bool = False
    interval_sec: int = 15     # how often it looks for new likes, comment likes, view milestones
    catch_up_min: int = 10     # at start it looks this far back, so a deploy loses nothing


@dataclass
class DbSettings:
    """The BONC SQL Server database Bites are saved to (app/bite_store.py), from env vars only."""
    server: str | None = None
    port: int = 1433
    database: str | None = None
    user: str | None = None
    password: str | None = None
    timeout_sec: int = 15

    @property
    def configured(self) -> bool:
        return bool(self.server and self.database and self.user)

    @classmethod
    def from_env(cls) -> "DbSettings":
        env = lambda name: (os.environ.get(name) or "").strip() or None  # noqa: E731
        return cls(server=env("BITE_DB_SERVER"), port=int(env("BITE_DB_PORT") or 1433),
                   database=env("BITE_DB_NAME"), user=env("BITE_DB_USER"),
                   password=os.environ.get("BITE_DB_PASSWORD") or None)


@dataclass
class Settings:
    limits: Limits = field(default_factory=Limits)
    retries: Retries = field(default_factory=Retries)
    input: InputBudget = field(default_factory=InputBudget)
    llm: LlmSettings = field(default_factory=LlmSettings)
    translator: TranslatorSettings = field(default_factory=TranslatorSettings)
    queue: QueueSettings = field(default_factory=QueueSettings)
    read_time: ReadTime = field(default_factory=ReadTime)
    advanced: AdvancedSettings = field(default_factory=AdvancedSettings)
    suggest: SuggestSettings = field(default_factory=SuggestSettings)
    source_types: tuple[str, ...] = ("article", "network_article", "post", "group_post")
    prompt_file: Path = PROJECT_ROOT / "config" / "prompts" / "bite_summary.yaml"
    service_token: str | None = None
    demo_page: bool = False
    backend_url: str | None = None   # BONC_BACKEND_URL: checks the member's token on save
    site_url: str = "https://boncnetwork.com"   # SITE_URL: the BONC web site GET /v1/bite/source sends to
    db: DbSettings = field(default_factory=DbSettings)
    alerts: AlertSettings = field(default_factory=AlertSettings)

    @classmethod
    def load(cls, path: str | os.PathLike | None = None) -> "Settings":
        path = Path(path or os.environ.get("BITE_SETTINGS") or DEFAULT_SETTINGS)
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        llm = dict(raw.get("llm") or {})
        llm["base_url"] = os.environ.get("LLM_BASE_URL") or llm.get("base_url", LlmSettings.base_url)
        llm["model"] = os.environ.get("LLM_MODEL") or llm.get("model", LlmSettings.model)
        llm["name"] = os.environ.get("MODEL_NAME") or llm.get("name", LlmSettings.name)
        llm["api_key"] = os.environ.get("LLM_API_KEY") or llm.get("api_key")
        translator = dict(raw.get("translator") or {})
        translator["model"] = (os.environ.get("TRANSLATE_MODEL") or "").strip() or translator.get("model") or ""
        if not translator["model"]:
            raise ValueError(f"{path}: translator.model (or TRANSLATE_MODEL) is required")
        translator["bite_model_sources"] = tuple(translator.get("bite_model_sources") or ())
        alerts = dict(raw.get("alerts") or {})
        if (os.environ.get("BITE_ALERTS") or "").strip() in ("0", "1"):
            alerts["enabled"] = os.environ["BITE_ALERTS"].strip() == "1"
        prompt_file = Path(raw.get("prompt_file") or cls.prompt_file)
        if not prompt_file.is_absolute():
            prompt_file = PROJECT_ROOT / prompt_file
        return cls(
            limits=Limits(**(raw.get("limits") or {})),
            retries=Retries(**(raw.get("retries") or {})),
            input=InputBudget(**(raw.get("input") or {})),
            llm=LlmSettings(**llm),
            translator=TranslatorSettings(**translator),
            queue=QueueSettings(**(raw.get("queue") or {})),
            read_time=ReadTime(**(raw.get("read_time") or {})),
            advanced=AdvancedSettings(**(raw.get("advanced") or {})),
            suggest=SuggestSettings(languages=tuple((raw.get("suggest") or {}).get("languages") or ())),
            source_types=tuple(raw.get("source_types") or cls.source_types),
            prompt_file=prompt_file,
            service_token=os.environ.get("SERVICE_TOKEN") or None,
            demo_page=os.environ.get("DEMO_PAGE") == "1",
            backend_url=(os.environ.get("BONC_BACKEND_URL") or "").strip().rstrip("/") or None,
            site_url=(os.environ.get("SITE_URL") or "").strip().rstrip("/") or cls.site_url,
            db=DbSettings.from_env(),
            alerts=AlertSettings(**alerts),
        )

    def prompts(self) -> Prompts:
        return Prompts.load(self.prompt_file)
