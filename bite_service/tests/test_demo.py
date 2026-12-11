import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import create_app
from app.config import Settings
from app.llm import ScriptedClient
from tests.conftest import CONTRACTS

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def make(demo=True, token=None):
    s = Settings()
    s.demo_page = demo
    s.service_token = token
    app = create_app(s, ScriptedClient([]), start_worker=False)
    return app.test_client()


def test_demo_is_off_by_default():
    c = make(demo=False)
    for url in ("/demo", "/demo/samples.json", "/demo/bite-length.js", "/bonc", "/bonc/bonc.js"):
        r = c.get(url)
        assert r.status_code == 404 and r.get_json()["Data"]["code"] == "not_found"


def test_demo_page_and_assets_are_served_without_the_token():
    c = make(token="s3cret")
    page = c.get("/demo")
    assert page.status_code == 200 and b"BONC Bite Demo" in page.data
    assert c.get("/demo/bite-length.js").status_code == 200
    bonc = c.get("/bonc")
    assert bonc.status_code == 200 and b"BONC Bites" in bonc.data
    assert b"adminView" in bonc.data and b"panelAdminLogs" in bonc.data and b"panelAdminSettings" in bonc.data
    assert b"topAdminBtn" in bonc.data and b"cfgMaxChars" in bonc.data
    assert b"tabCreateBite" in bonc.data and b"createBitePanel" in bonc.data
    assert b"cbTitle" in bonc.data and b"cbBody" in bonc.data and b"cbSubmit" in bonc.data
    assert b"cbStep1" in bonc.data and b"cbStep2" in bonc.data and b"cbWriteOwnBtn" in bonc.data
    assert b"cbSwatches" in bonc.data and b"cbFontPick" in bonc.data and b"cbPostBiteBtn" in bonc.data
    assert b"cbPreviewModal" in bonc.data and b"cbPostSearch" in bonc.data
    assert b"cbSelectedPostBar" in bonc.data and b"cbCreateFromPostBtn" in bonc.data
    assert b"cbBlurSwatch" in bonc.data and b"cbTrimNotice" in bonc.data and b"cbRegenBtn" in bonc.data
    assert c.get("/bonc/bonc.css").status_code == 200 and c.get("/bonc/bonc.js").status_code == 200
    assert c.get("/bonc/../api.py").status_code == 404     # no path traversal out of static/bonc
    samples = c.get("/demo/samples.json").get_json()["Data"]
    assert {s["id"] for s in samples} >= {"synthetic-en-1", "synthetic-hi-1", "synthetic-injection-1"}
    # The API itself is still behind the token.
    assert c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "S"}).status_code == 401


def test_root_opens_the_demo_when_it_is_on():
    r = make(token="s3cret").get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/bonc")
    off = make(demo=False).get("/")
    assert off.status_code == 200 and off.get_json()["Data"]["ready"] == "/ready"


def test_measure_applies_the_rule():
    c = make()
    d = c.post("/v1/bite/measure", json={"Headline": "Hello world", "Summary": "क्ष a b"}).get_json()["Data"]
    assert d["Headline"] == {"Length": 10, "Max": 80, "Ok": True}
    assert d["Summary"]["Length"] == 3 and d["Ok"] is True and d["CountRule"] == "word_chars"


def test_measure_refuses_over_limit_and_empty():
    c = make()
    over = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "x " * 751}).get_json()["Data"]
    assert over["Summary"] == {"Length": 751, "Max": 750, "Ok": False} and over["Ok"] is False
    # 750 visible characters plus spaces is fine: spaces are free.
    edge = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "x " * 750}).get_json()["Data"]
    assert edge["Ok"] is True
    empty = c.post("/v1/bite/measure", json={"Headline": "  ", "Summary": "S"}).get_json()["Data"]
    assert empty["Headline"]["Ok"] is False


def test_measure_rejects_bad_input():
    c = make()
    assert c.post("/v1/bite/measure", json={"Headline": 1, "Summary": "S"}).status_code == 400
    assert c.post("/v1/bite/measure", data="x", content_type="text/plain").status_code == 400


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_javascript_counter_matches_the_shared_vectors():
    script = f"""
const L = require({json.dumps(str(STATIC / "bite-length.js"))});
const v = require({json.dumps(str(CONTRACTS / "bite_length_vectors.json"))}).vectors;
const bad = v.filter(x => L.biteLength(x.text) !== x.length).map(x => [x.note, L.biteLength(x.text), x.length]);
console.log(JSON.stringify(bad));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == []
