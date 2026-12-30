"""One job at a time against the model, everyone else in line.

llama-server runs with `--parallel 1`: a second concurrent request would only halve the speed
of both. So jobs go through a single worker thread, in order, and each waiting job is told its
place ("You're #3 in line") and a rough wait, instead of a spinner that looks frozen.

THE QUEUE LIVES IN THIS PROCESS. That is why gunicorn must run exactly one worker for this
service (deploy/gunicorn.conf.py forces it), and why a restart drops queued jobs: their
streams simply end, the .NET server then gets 404 for the job id, and it offers the author
the manual path. A queue that must survive restarts
means Redis or SQL, and is not worth it while generation is seconds-to-a-minute and failure
already falls back to writing the Bite by hand.

Every job keeps an append-only list of events. A stream reads from any point in it, so a
dropped SSE connection resumes with Last-Event-ID and misses nothing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone

from app.bite_card import CardRequest, write_card
from app.card_formats import CARD_FORMATS, write_card_format
from app.config import QueueSettings
from app.llm import LlmError
from app.summarizer import Article, Summarizer, SummaryFailed
from app.translate import TranslateRequest, translate

log = logging.getLogger("bite.jobs")

TERMINAL = ("succeeded", "failed", "cancelled")


class QueueFull(Exception):
    pass


@dataclass(frozen=True)
class Event:
    seq: int
    kind: str      # queue | started | fact | headline | summary | reset | card | done | failed | cancelled
    data: dict


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z") if ts else None


class Job:
    def __init__(self, job_id: str, article: Article, now: float):
        self.id = job_id
        self.article = article
        self.status = "queued"
        self.created = now
        self.started: float | None = None
        self.finished: float | None = None
        self.events: list[Event] = []
        self.result: dict | None = None
        self.error: dict | None = None
        self.cancel = threading.Event()
        self.partial = {"headline": "", "summary": ""}
        # A Bite's id, reserved now: the answer to the create call already carries it, and
        # POST /v1/bite/draft/save writes the Bite under it. None for a translation.
        self.bite_id = None if isinstance(article, (TranslateRequest, CardRequest)) else str(uuid.uuid4())

    @property
    def done(self) -> bool:
        return self.status in TERMINAL

    @property
    def key(self) -> str | None:
        return _key(self.article)


def _key(a: Article | TranslateRequest) -> str | None:
    """What makes two requests the same job: the content, the format AND whether it is an
    Advanced Bite, so asking for the bullet version while the paragraph is still running is a
    second job, not the first one. A translation: the content, the target language and the text
    (an edited Bite is translated again)."""
    if not a.content_id:
        return None
    if isinstance(a, CardRequest):   # the card of this text: asked twice, written once
        text = hashlib.sha1(f"{a.headline}\n{a.summary}".encode()).hexdigest()[:12]
        return f"card:{a.kind}:{a.source_type}:{a.content_id}:{text}"
    if isinstance(a, TranslateRequest):
        card = json.dumps(a.layout, sort_keys=True, ensure_ascii=False) if a.layout else ""
        text = hashlib.sha1(f"{a.headline}\n{a.summary}\n{' '.join(a.hashtags)}\n{card}".encode()).hexdigest()[:12]
        return f"translate:{a.source_type}:{a.content_id}:{a.target}:{text}"
    key = f"{a.source_type}:{a.content_id}:{a.format}" + (":advanced" if a.advanced else "")
    if a.format in CARD_FORMATS:   # the ticks change the Bite
        key += f":brief={int(a.add_brief)}:takeaway={int(a.add_takeaway)}"
    if a.include_facts:   # a rewrite with the author's facts is its own job
        key += ":include:" + hashlib.sha1("\n".join(sorted(a.include_facts)).encode()).hexdigest()[:12]
    return key


class JobQueue:
    def __init__(self, summarizer: Summarizer, settings: QueueSettings, *, clock=time.time,
                 typical_job_sec: float = 60.0):
        self.summarizer = summarizer
        self.settings = settings
        self.clock = clock
        self._cv = threading.Condition()
        self._jobs: dict[str, Job] = {}
        self._waiting: deque[Job] = deque()
        self._running: Job | None = None
        self._active_by_key: dict[str, Job] = {}
        self._avg_job_sec = typical_job_sec   # moving average, seeds the wait estimate
        self._thread: threading.Thread | None = None
        self._stopping = False

    # -- lifecycle ---------------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="bite-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5) -> None:
        with self._cv:
            self._stopping = True
            if self._running:
                self._running.cancel.set()
            self._cv.notify_all()
        if self._thread:
            self._thread.join(timeout)

    # -- reading ---------------------------------------------------------------------------

    def get(self, job_id: str) -> Job | None:
        with self._cv:
            self._purge()
            return self._jobs.get(job_id)

    def stats(self) -> dict:
        with self._cv:
            return {"Waiting": len(self._waiting), "Running": self._running is not None,
                    "MaxWaiting": self.settings.max_waiting,
                    "AverageJobSec": round(self._avg_job_sec, 1)}

    def _position(self, job: Job) -> int | None:
        if job is self._running:
            return 0
        try:
            return self._waiting.index(job) + 1
        except ValueError:
            return None

    def _wait_estimate(self, position: int | None) -> int | None:
        if position is None:
            return None
        if position == 0:
            return 0
        # The running job is on average half done; then everyone ahead, then this one.
        return round(self._avg_job_sec * (position - 0.5))

    def snapshot(self, job: Job) -> dict:
        with self._cv:
            pos = self._position(job)
            return {
                "JobId": job.id,
                "Kind": ("translate" if isinstance(job.article, TranslateRequest)
                         else "card" if isinstance(job.article, CardRequest) else "bite"),
                "BiteId": job.bite_id,
                "Status": job.status,
                "Position": pos,
                "EstimatedWaitSec": self._wait_estimate(pos) if job.status == "queued" else None,
                "SourceType": job.article.source_type,
                "ContentId": job.article.content_id,
                "Format": job.article.format,
                "Advanced": bool(job.article.advanced),
                "IncludeFacts": list(job.article.include_facts),
                "TargetLanguage": getattr(job.article, "target", None),
                "Partial": {"Headline": job.partial["headline"], "Summary": job.partial["summary"]},
                "Result": job.result,
                "Error": job.error,
                "CreatedAt": _iso(job.created),
                "StartedAt": _iso(job.started),
                "FinishedAt": _iso(job.finished),
                "LastEventId": len(job.events),
            }

    def wait_events(self, job: Job, after: int, timeout: float) -> list[Event]:
        """Events after `after`, waiting up to `timeout` for one. [] on timeout; a finished
        job with nothing new also returns [] at once."""
        with self._cv:
            self._cv.wait_for(lambda: len(job.events) > after or job.done, timeout)
            return job.events[after:]

    def history(self, limit: int = 50) -> list[dict]:
        """Returns recent job snapshots sorted by creation time descending."""
        with self._cv:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)[:limit]
            return [self.snapshot(j) for j in jobs]

    # -- writing ---------------------------------------------------------------------------

    def submit(self, article: Article) -> tuple[Job, bool]:
        """Queue `article`. Returns (job, created). A job already queued or running for the
        same SourceType + ContentId + Format is returned instead of a second one
        (`created=False`), so a double tap does not cost two generations.

        Raises SummaryFailed("empty_article") and QueueFull.
        """
        # Refuse an empty article here, outside the lock: cheap, and needs no model. A short
        # article is queued like any other: its text is used as is, but the model still finds
        # its key terms and hashtags (a short call, see Summarizer.summarize).
        if isinstance(article, Article):
            self.summarizer.original_if_short(article)
        with self._cv:
            self._purge()
            key = _key(article)
            if key and key in self._active_by_key:
                return self._active_by_key[key], False
            job = Job(uuid.uuid4().hex, article, self.clock())
            self._jobs[job.id] = job
            if len(self._waiting) >= self.settings.max_waiting:
                del self._jobs[job.id]
                raise QueueFull()
            self._waiting.append(job)
            if key:
                self._active_by_key[key] = job
            self._publish_positions()
            log.info("job %s content=%s queued at %s", job.id, key, self._position(job))
            return job, True

    def wait_done(self, job: Job, timeout: float | None = None) -> bool:
        """Block until `job` reaches a terminal state or the queue stops. Returns job.done."""
        with self._cv:
            self._cv.wait_for(lambda: job.done or self._stopping, timeout=timeout)
            return job.done

    def submit_and_wait(self, article: Article, timeout: float | None = None) -> Job:
        """Queue `article` and wait for completion. Runs inline if the background worker
        thread has not been started (e.g. `start_worker=False`)."""
        job, _ = self.submit(article)
        with self._cv:
            worker_running = self._thread is not None and not self._stopping
            if not worker_running and not job.done:
                if job in self._waiting:
                    self._waiting.remove(job)
                self._running = job
                job.status = "running"
                job.started = self.clock()
                self._add(job, "started", {"Position": 0})
                self._publish_positions()
        if not worker_running and not job.done:
            self._run_job(job)
            return job
        self.wait_done(job, timeout=timeout)
        return job

    def cancel(self, job_id: str) -> Job | None:
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None or job.done:
                return job
            if job is self._running:
                job.cancel.set()          # the worker finishes it as cancelled
                return job
            self._waiting.remove(job)
            self._finish(job, "cancelled", "cancelled", {"code": "cancelled",
                                                         "message": "the job was cancelled"})
            self._publish_positions()
            return job

    # -- internals (call with the lock held) ------------------------------------------------

    def _add(self, job: Job, kind: str, data: dict) -> None:
        if kind == "reset":
            job.partial = {"headline": "", "summary": ""}
        elif kind in ("headline", "summary"):
            job.partial[kind] += data.get("Delta", "")
        job.events.append(Event(len(job.events) + 1, kind, data))
        self._cv.notify_all()

    def _publish_positions(self) -> None:
        for i, job in enumerate(self._waiting):
            pos = i + 1
            self._add(job, "queue", {"Position": pos, "EstimatedWaitSec": self._wait_estimate(pos)})

    def _finish(self, job: Job, status: str, kind: str, data: dict) -> None:
        job.status = status
        job.finished = self.clock()
        if status == "succeeded":
            job.result = data["Result"]
        else:
            job.error = data
        if job.key and self._active_by_key.get(job.key) is job:
            del self._active_by_key[job.key]
        self._add(job, kind, data)

    def _purge(self) -> None:
        cutoff = self.clock() - self.settings.job_ttl_sec
        for job_id in [j.id for j in self._jobs.values() if j.done and (j.finished or 0) < cutoff]:
            del self._jobs[job_id]

    # -- the worker ------------------------------------------------------------------------

    def _run_job(self, job: Job) -> None:
        def on_event(kind, data, job=job):
            with self._cv:
                self._add(job, kind, data)

        outcome: tuple[str, str, dict]
        try:
            if isinstance(job.article, CardRequest):
                result = write_card(self.summarizer, job.article, on_event=on_event, cancel=job.cancel)
            elif isinstance(job.article, TranslateRequest):
                result = translate(self.summarizer, job.article, on_event=on_event, cancel=job.cancel)
            elif job.article.format in CARD_FORMATS:
                result = write_card_format(self.summarizer, job.article, on_event=on_event, cancel=job.cancel)
            else:
                result = self.summarizer.summarize(job.article, on_event=on_event, cancel=job.cancel)
            outcome = ("succeeded", "done", {"Result": result.as_dict()})
        except (SummaryFailed, LlmError) as e:
            if job.cancel.is_set() or e.code == "cancelled":
                outcome = ("cancelled", "cancelled", {"code": "cancelled",
                                                      "message": "the job was cancelled"})
            else:
                outcome = ("failed", "failed", {"code": e.code, "message": e.message})
        except Exception:  # noqa: BLE001 - a bug must fail one job, not kill the worker
            log.exception("job %s crashed", job.id)
            outcome = ("failed", "failed", {"code": "internal_error",
                                            "message": "the summarizer hit an internal error"})
        with self._cv:
            self._running = None
            self._finish(job, *outcome)
            took = (job.finished or 0) - (job.started or 0)
            if outcome[0] == "succeeded":
                self._avg_job_sec = 0.8 * self._avg_job_sec + 0.2 * took
                res = outcome[2].get("Result") or {}
                timing = res.get("Timing") or {}
                warn_codes = [w.get("Code") for w in (res.get("Warnings") or []) if isinstance(w, dict)]
                log.info(
                    "job %s succeeded in %.1fs attempts=%s format=%s advanced=%s chars=%s cut=%s "
                    "prompt_tok=%s comp_tok=%s ttft_ms=%s warnings=%s",
                    job.id, took, res.get("Attempts"), res.get("Format"), res.get("Advanced"),
                    res.get("CharCount"), res.get("Cut"), timing.get("PromptTokens"),
                    timing.get("CompletionTokens"), timing.get("TtftMs"), warn_codes,
                )
            else:
                log.info("job %s %s in %.1fs (%s)", job.id, outcome[0], took, outcome[2]["code"])

    def _work(self) -> None:
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._waiting or self._stopping)
                if self._stopping:
                    return
                job = self._waiting.popleft()
                self._running = job
                job.status = "running"
                job.started = self.clock()
                self._add(job, "started", {"Position": 0})
                self._publish_positions()
            self._run_job(job)
