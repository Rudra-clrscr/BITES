import json
import threading
import time

import pytest

from app.config import QueueSettings, Settings
from app.jobs import JobQueue, QueueFull
from app.llm import Completion, LlmError, ScriptedClient
from app.summarizer import Article, Summarizer

BODY = "GreenPack opened a plant in Pune with 120 people. " * 40


class GatedClient:
    """Each call blocks until the test releases it, so the test controls who is running."""

    def __init__(self):
        self.gates: list[threading.Event] = []
        self.started = threading.Semaphore(0)
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()
        self.fail_next: Exception | None = None

    def health(self):
        return True, "ok"

    def complete(self, messages, *, schema=None, on_delta=None, cancel=None):
        gate = threading.Event()
        with self.lock:
            self.gates.append(gate)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        self.started.release()
        try:
            while not gate.wait(0.01):
                if cancel is not None and cancel.is_set():
                    raise LlmError("cancelled", "cancelled")
            if self.fail_next:
                e, self.fail_next = self.fail_next, None
                raise e
            text = json.dumps({"headline": "H", "summary": "A plant in Pune with 120 people."})
            if on_delta:
                on_delta(text)
            return Completion(text=text, ttft_ms=1, total_ms=2)
        finally:
            with self.lock:
                self.active -= 1

    def release(self, i):
        self.gates[i].set()


def wait_until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def setup():
    client = GatedClient()
    q = JobQueue(Summarizer(Settings(), client), QueueSettings(max_waiting=2, job_ttl_sec=900))
    q.start()
    yield q, client
    for g in client.gates:
        g.set()
    q.stop()


def art(cid=None):
    return Article(title="T", body=BODY, content_id=cid, format="brief")


def test_runs_one_at_a_time_in_order_with_positions(setup):
    q, client = setup
    a, _ = q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    b, _ = q.submit(art("2"))
    c, _ = q.submit(art("3"))
    assert q.snapshot(a)["Position"] == 0 and q.snapshot(a)["Status"] == "running"
    assert q.snapshot(b)["Position"] == 1 and q.snapshot(c)["Position"] == 2
    assert q.snapshot(c)["EstimatedWaitSec"] > q.snapshot(b)["EstimatedWaitSec"]

    client.release(0)
    assert wait_until(lambda: a.status == "succeeded")
    assert client.started.acquire(timeout=2)
    assert q.snapshot(b)["Position"] == 0 and q.snapshot(c)["Position"] == 1
    # c was told it moved up.
    assert [e.data["Position"] for e in c.events if e.kind == "queue"][-1] == 1

    client.release(1)
    assert client.started.acquire(timeout=2)
    client.release(2)
    assert wait_until(lambda: c.status == "succeeded")
    assert client.max_active == 1
    assert a.result["Summary"] == "A plant in Pune with 120 people."
    assert a.events[-1].kind == "done"


def test_queue_full_is_refused(setup):
    q, client = setup
    q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    q.submit(art("2"))
    q.submit(art("3"))
    with pytest.raises(QueueFull):
        q.submit(art("4"))


def test_same_content_returns_the_same_job(setup):
    q, client = setup
    a, created_a = q.submit(art("42"))
    b, created_b = q.submit(art("42"))
    assert a is b and created_a and not created_b
    assert client.started.acquire(timeout=2)
    client.release(0)
    assert wait_until(lambda: a.done)
    c, created_c = q.submit(art("42"))   # finished: a regenerate gets a new job
    assert c is not a and created_c


def test_cancel_waiting_job(setup):
    q, client = setup
    q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    b, _ = q.submit(art("2"))
    c, _ = q.submit(art("3"))
    q.cancel(b.id)
    assert b.status == "cancelled" and b.events[-1].kind == "cancelled"
    assert q.snapshot(c)["Position"] == 1


def test_cancel_running_job(setup):
    q, client = setup
    a, _ = q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    q.cancel(a.id)
    assert wait_until(lambda: a.status == "cancelled")


def test_model_failure_fails_the_job_and_the_next_still_runs(setup):
    q, client = setup
    client.fail_next = LlmError("timeout", "too slow")
    a, _ = q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    client.release(0)
    assert wait_until(lambda: a.status == "failed")
    assert a.error == {"code": "timeout", "message": "too slow"}
    b, _ = q.submit(art("2"))
    assert client.started.acquire(timeout=2)
    client.release(1)
    assert wait_until(lambda: b.status == "succeeded")


def test_short_article_is_queued_for_its_hashtags_and_keeps_its_text(setup):
    q, client = setup
    job, _ = q.submit(Article(title="T", body="Short post about 12 hires.", format="brief"))
    assert job.status in ("queued", "running")
    assert wait_until(lambda: len(client.gates) == 1)
    client.release(0)
    assert wait_until(lambda: job.done)
    assert job.status == "succeeded" and job.result["Source"] == "original"
    assert job.result["Summary"] == "Short post about 12 hires."


def test_finished_jobs_expire():
    now = [1000.0]
    q = JobQueue(Summarizer(Settings(), ScriptedClient(["{}"])), QueueSettings(job_ttl_sec=60),
                 clock=lambda: now[0])
    q.start()
    try:
        job, _ = q.submit(Article(title="T", body="Short.", format="brief"))
        assert wait_until(lambda: job.done) and q.get(job.id) is job
        now[0] += 61
        assert q.get(job.id) is None
    finally:
        q.stop()


def test_wait_events_resumes_from_a_sequence_number(setup):
    q, client = setup
    a, _ = q.submit(art("1"))
    assert client.started.acquire(timeout=2)
    client.release(0)
    assert wait_until(lambda: a.done)
    all_events = q.wait_events(a, 0, timeout=0)
    tail = q.wait_events(a, 2, timeout=0)
    assert tail == all_events[2:]
    assert [e.seq for e in all_events] == list(range(1, len(all_events) + 1))
