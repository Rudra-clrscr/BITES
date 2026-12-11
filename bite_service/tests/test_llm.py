"""LlamaServerClient.health against llama-server and Ollama answers (no network)."""
from app.llm import LlamaServerClient


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _Session:
    def __init__(self, answers):
        self.answers = answers

    def get(self, url, **_kw):
        return self.answers[url.rsplit("/", 1)[-1]]


def _client(model, answers):
    return LlamaServerClient("http://m", model=model, session=_Session(answers))


def _models(*ids):
    return _Resp(200, {"object": "list", "data": [{"id": i} for i in ids]})


def test_llama_server_health_ok():
    assert _client("x", {"health": _Resp(200)}).health() == (True, "ok")


def test_llama_server_loading_is_not_ready():
    assert _client("x", {"health": _Resp(503)}).health() == (False, "status 503")


def test_ollama_with_the_model_is_ready():
    c = _client("bonc-bg-ai", {"health": _Resp(404), "models": _models("qwen3.5:2b", "bonc-bg-ai:latest")})
    assert c.health() == (True, "ok")


def test_ollama_without_the_model_is_not_ready():
    ok, detail = _client("bonc-bg-ai", {"health": _Resp(404), "models": _models("qwen3.5:2b")}).health()
    assert not ok and "bonc-bg-ai" in detail


def test_ollama_latest_tag_matches_a_bare_name():
    assert _client("bite", {"health": _Resp(404), "models": _models("bite:latest")}).health() == (True, "ok")


def test_host_with_an_unreadable_list_is_trusted():
    assert _client("x", {"health": _Resp(404), "models": _Resp(200)}).health() == (True, "ok")
