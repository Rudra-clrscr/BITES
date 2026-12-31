"""The model server, behind one small interface.

Everything else in the service talks to an `LlmClient`. `LlamaServerClient` is the real one:
the OpenAI-compatible /v1/chat/completions endpoint, which Ollama (the VPS and laptops),
llama.cpp's `llama-server` and any hosted OpenAI-compatible API all speak. Swapping the
model or the host is a settings change; nothing above this file notices.

`ScriptedClient` replays canned answers for tests and for running the service with no model.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

import requests


class LlmError(Exception):
    """A failure to get an answer. `code` is one of: `unavailable` (cannot connect or 5xx),
    `timeout`, `bad_response`, `cancelled`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Completion:
    text: str
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    ttft_ms: int | None = None
    total_ms: int | None = None
    server_timings: dict = field(default_factory=dict)


OnDelta = Callable[[str], None]


class LlmClient(Protocol):
    def complete(self, messages: list[dict], *, schema: dict | None, on_delta: OnDelta | None = None,
                 cancel: threading.Event | None = None, max_tokens: int | None = None,
                 presence_penalty: float | None = None, model: str | None = None,
                 temperature: float | None = None, extra_body: dict | None = None) -> Completion: ...

    def health(self) -> tuple[bool, str]: ...


class LlamaServerClient:
    def __init__(self, base_url: str, *, api_key: str | None = None, temperature: float = 0.3,
                 max_tokens: int = 900, connect_timeout_sec: float = 5,
                 first_token_timeout_sec: float = 120, total_timeout_sec: float = 240,
                 extra_body: dict | None = None, model: str | None = None,
                 session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.connect_timeout = connect_timeout_sec
        self.first_token_timeout = first_token_timeout_sec
        self.total_timeout = total_timeout_sec
        self.extra_body = dict(extra_body or {})
        self.model = model
        self.session = session or requests.Session()

    @classmethod
    def from_settings(cls, llm) -> "LlamaServerClient":
        return cls(llm.base_url, api_key=llm.api_key, temperature=llm.temperature,
                   max_tokens=llm.max_tokens, connect_timeout_sec=llm.connect_timeout_sec,
                   first_token_timeout_sec=llm.first_token_timeout_sec,
                   total_timeout_sec=llm.total_timeout_sec, extra_body=llm.extra_body,
                   model=llm.model)

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def health(self) -> tuple[bool, str]:
        try:
            r = self.session.get(f"{self.base_url}/health", timeout=(self.connect_timeout, 5))
        except requests.RequestException as e:
            return False, f"unreachable: {type(e).__name__}"
        if r.status_code == 200:
            return True, "ok"
        if r.status_code == 404:
            # Not llama-server (Ollama, a hosted API): any OpenAI-compatible host lists models.
            try:
                r = self.session.get(f"{self.base_url}/v1/models", headers=self._headers(),
                                     timeout=(self.connect_timeout, 5))
            except requests.RequestException as e:
                return False, f"unreachable: {type(e).__name__}"
            if r.status_code != 200:
                return False, f"status {r.status_code}"
            # Ollama lists the models it has: a model that was never pulled/created would only
            # fail on the first Bite. Hosts whose list does not parse are trusted as before.
            try:
                ids = {m.get("id") for m in r.json().get("data") or []}
            except (ValueError, AttributeError):
                return True, "ok"
            if self.model and ids and self.model not in ids and f"{self.model}:latest" not in ids:
                return False, f"model {self.model} not found on the model server"
            return True, "ok"
        # llama-server answers 503 while the model is still loading.
        return False, f"status {r.status_code}"

    def complete(self, messages, *, schema=None, on_delta=None, cancel=None,
                 max_tokens=None, presence_penalty=None, model=None, temperature=None,
                 extra_body=None) -> Completion:
        """`max_tokens` overrides the client's cap for this one request; `presence_penalty`
        is sent for this one request only (else the model's own setting applies). `model`,
        `temperature` and `extra_body` replace the client's own for this one request: the
        translation model (app/translate.py) is another model on the same server, and the
        Bite model's extra fields (its thinking switch) are not for it."""
        body = {
            "messages": messages,
            "stream": True,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.max_tokens,
            "stream_options": {"include_usage": True},
            **(self.extra_body if extra_body is None else extra_body),
        }
        if presence_penalty is not None:
            body["presence_penalty"] = presence_penalty
        if model or self.model:
            body["model"] = model or self.model
        if schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "bite", "strict": True, "schema": schema}}
        started = time.monotonic()
        # The read timeout is per socket read, so it bounds the wait for the FIRST token
        # (prompt processing) and any stall after it. The overall cap is checked in the loop.
        try:
            resp = self.session.post(f"{self.base_url}/v1/chat/completions", json=body,
                                     headers=self._headers(), stream=True,
                                     timeout=(self.connect_timeout, self.first_token_timeout))
        except requests.ConnectTimeout:
            raise LlmError("unavailable", "model server did not accept the connection in time") from None
        except requests.ConnectionError:
            raise LlmError("unavailable", "model server is not reachable") from None
        except requests.Timeout:
            raise LlmError("timeout", "model server did not start answering in time") from None

        with resp:
            if resp.status_code >= 500 or resp.status_code == 429:
                raise LlmError("unavailable", f"model server answered {resp.status_code}")
            if resp.status_code != 200:
                raise LlmError("bad_response", f"model server answered {resp.status_code}")
            return self._read_stream(resp, started, on_delta, cancel)

    def _read_stream(self, resp, started, on_delta, cancel) -> Completion:
        pieces: list[str] = []
        out = Completion(text="")
        try:
            for line in resp.iter_lines(decode_unicode=False):
                if cancel is not None and cancel.is_set():
                    raise LlmError("cancelled", "generation was cancelled")
                if time.monotonic() - started > self.total_timeout:
                    raise LlmError("timeout", "generation took longer than the total timeout")
                if not line or not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    raise LlmError("bad_response", "model server sent a malformed stream event") from None
                if "error" in event:
                    raise LlmError("bad_response", "model server reported an error mid-stream")
                for choice in event.get("choices") or []:
                    delta = (choice.get("delta") or {}).get("content")
                    if delta:
                        if out.ttft_ms is None:
                            out.ttft_ms = int((time.monotonic() - started) * 1000)
                        pieces.append(delta)
                        if on_delta:
                            on_delta(delta)
                    if choice.get("finish_reason"):
                        out.finish_reason = choice["finish_reason"]
                usage = event.get("usage")
                if usage:
                    out.prompt_tokens = usage.get("prompt_tokens")
                    out.completion_tokens = usage.get("completion_tokens")
                if event.get("timings"):
                    out.server_timings = event["timings"]
        except requests.Timeout:
            raise LlmError("timeout", "model server stalled mid-answer") from None
        except requests.RequestException:
            raise LlmError("unavailable", "connection to the model server dropped") from None
        out.text = "".join(pieces)
        out.total_ms = int((time.monotonic() - started) * 1000)
        return out


class ScriptedClient:
    """Replays answers in order. Each answer is a string (streamed in small chunks), a
    (string, finish_reason) pair, or an exception instance (raised). Records every request in
    `.calls`."""

    def __init__(self, answers: list, *, chunk: int = 4, delay_sec: float = 0.0, healthy: bool = True):
        self.answers = list(answers)
        self.chunk = chunk
        self.delay = delay_sec
        self.healthy = healthy
        self.calls: list[list[dict]] = []
        self.schemas: list[dict | None] = []
        self.max_tokens: list[int | None] = []
        self.presence_penalties: list = []
        self.models: list[str | None] = []   # the model each request named (None: the client's own)

    def health(self):
        return (True, "ok") if self.healthy else (False, "scripted: down")

    def complete(self, messages, *, schema=None, on_delta=None, cancel=None,
                 max_tokens=None, presence_penalty=None, model=None, temperature=None,
                 extra_body=None) -> Completion:
        self.calls.append(messages)
        self.models.append(model)
        self.schemas.append(schema)
        self.max_tokens.append(max_tokens)
        self.presence_penalties.append(presence_penalty)
        if not self.answers:
            raise LlmError("unavailable", "scripted client has no answers left")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        finish = "stop"
        if isinstance(answer, tuple):
            answer, finish = answer
        started = time.monotonic()
        for i in range(0, len(answer), self.chunk):
            if cancel is not None and cancel.is_set():
                raise LlmError("cancelled", "generation was cancelled")
            if self.delay:
                time.sleep(self.delay)
            if on_delta:
                on_delta(answer[i:i + self.chunk])
        ms = int((time.monotonic() - started) * 1000)
        return Completion(text=answer, finish_reason=finish, prompt_tokens=None,
                          completion_tokens=None, ttft_ms=0, total_ms=ms)
