"""The API docs (Swagger UI at /docs, the spec at /openapi.yaml) and the model's name."""
import dataclasses
import json
import re

import yaml

from app.summarizer import BiteResult
from tests.test_api import LONG, make_app, wait_done


def _spec(c):
    r = c.get("/openapi.yaml")
    assert r.status_code == 200
    return yaml.safe_load(r.get_data(as_text=True))


def test_docs_are_served_without_a_token_and_without_the_demo():
    app, _ = make_app(token="s3cret", demo=False)
    c = app.test_client()
    page = c.get("/docs")
    assert page.status_code == 200 and b"swagger-ui-bundle.js" in page.data and b'url: "/openapi.yaml"' in page.data
    assert c.get("/docs/swagger-ui-bundle.js").status_code == 200
    assert c.get("/docs/swagger-ui.css").status_code == 200
    assert c.get("/docs/../api.py").status_code == 404           # nothing outside static/swagger
    assert _spec(c)["openapi"].startswith("3.")
    app.extensions["bite"].queue.stop()


def test_the_spec_matches_the_routes():
    app, _ = make_app()
    spec = _spec(app.test_client())
    routes = {}
    for rule in app.url_map.iter_rules():
        path = re.sub(r"<(?:path:)?(\w+)>", lambda m: "{id}" if m.group(1) == "job_id" else "{%s}" % m.group(1), rule.rule)
        routes.setdefault(path, set()).update(m.lower() for m in rule.methods - {"HEAD", "OPTIONS"})
    for path, ops in spec["paths"].items():
        methods = {m for m in ops if m in ("get", "post", "delete", "put", "patch")}
        assert path in routes, path
        assert methods <= routes[path], (path, methods, routes[path])
    for path in ("/v1/bite/summary", "/v1/bite/summary/{id}", "/v1/bite/summary/{id}/stream", "/v1/bite/translate/{id}", "/v1/bite/translate/{id}/stream", "/v1/bite/measure",
                 "/health", "/ready"):
        assert path in spec["paths"]
    app.extensions["bite"].queue.stop()


def test_the_spec_describes_every_result_field():
    app, _ = make_app()
    spec = _spec(app.test_client())
    documented = set(spec["components"]["schemas"]["Result"]["properties"])
    assert documented == {f.name for f in dataclasses.fields(BiteResult)}
    example = spec["paths"]["/v1/bite/summary"]["post"]["responses"]["200"]["content"]["application/json"]["example"]
    assert set(example["Data"]["Result"]) == documented
    app.extensions["bite"].queue.stop()


def test_the_model_is_called_bonc_bg_ai_everywhere_it_shows():
    app, _ = make_app()
    c = app.test_client()
    ready = c.get("/ready").get_json()["Data"]
    assert ready["model"] == "BONC B&G AI"
    job = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG}).get_json()["Data"]
    result = wait_done(c, job["JobId"])["Result"]
    assert result["Model"] == "BONC B&G AI"
    for shown in (json.dumps(ready), json.dumps(result), c.get("/openapi.yaml").get_data(as_text=True)):
        assert "qwen" not in shown.lower()
    app.extensions["bite"].queue.stop()


def test_links_carry_the_path_nginx_serves_the_api_under():
    """URL_PREFIX: nginx serves the API at https://<shared domain>/svm/bites/, strips the prefix and
    sends it as X-Forwarded-Prefix."""
    app, _ = make_app()
    c = app.test_client()
    h = {"X-Forwarded-Prefix": "/svm/bites"}
    page = c.get("/docs", headers=h).get_data(as_text=True)
    assert 'src="/svm/bites/docs/swagger-ui-bundle.js"' in page and 'url: "/svm/bites/openapi.yaml"' in page
    spec = yaml.safe_load(c.get("/openapi.yaml", headers=h).get_data(as_text=True))
    assert spec["servers"][0]["url"] == "/svm/bites/"
    job = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG}, headers=h).get_json()["Data"]
    assert job["StreamUrl"] == f"/svm/bites/v1/bite/summary/{job['JobId']}/stream"
    # Without the header (its own domain, or a laptop) nothing changes.
    assert yaml.safe_load(c.get("/openapi.yaml").get_data(as_text=True))["servers"][0]["url"] == "/"
    assert 'src="/docs/swagger-ui-bundle.js"' in c.get("/docs").get_data(as_text=True)
    app.extensions["bite"].queue.stop()


def test_the_spec_leaves_out_demo_only_endpoints_unless_the_demo_runs():
    """Staging and production (no DEMO_PAGE) answer 404 on them: they are not shown there."""
    import yaml
    app, _ = make_app()
    shown = yaml.safe_load(app.test_client().get("/openapi.yaml").get_data(as_text=True))
    assert not [t for t in shown["tags"] if "(demo only)" in t["name"]]
    for path, item in shown["paths"].items():
        for op in item.values():
            if isinstance(op, dict):
                assert not any("(demo only)" in t for t in op.get("tags", [])), path
    assert "/v1/bite/stats" not in shown["paths"] and "/v1/bite/draft/save" in shown["paths"]
    assert "Bite alerts" in shown["info"]["description"] and "BiteViewMilestone" in shown["info"]["description"]
    demo, _ = make_app(demo=True)
    full = yaml.safe_load(demo.test_client().get("/openapi.yaml").get_data(as_text=True))
    assert "/v1/bite/stats" in full["paths"] and any("(demo only)" in t["name"] for t in full["tags"])
    assert set(shown["paths"]) < set(full["paths"])
