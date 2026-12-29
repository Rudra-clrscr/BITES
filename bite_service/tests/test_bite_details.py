"""GET /v1/bites/<id>: the backend's Bite details, passed on with SourceSlug and BiteSlug added."""
import pytest
import requests

import app.api as api
from tests.test_api import make_app
from tests.test_source_link import ARTICLE, NETWORK, POST, SourceDb, store

BITE_ID = "79c6de2b-1475-441f-840d-76377b1ce756"
BACKEND = "https://backend.test"


def backend_bite(**changes):
    """The backend's GET /api/bites/{id} answer, as it comes (prod, 26 Dec 2026), trimmed."""
    data = {"BiteId": BITE_ID,
            "Title": "Pfizer, Divi's Laboratories, and Sun Pharma Are breaking Raw Material Volatility",
            "KeyPoints": [], "Hashtags": ["api", "pharmaindustry"],
            "SourcePostId": NETWORK, "SourceType": "NetworkArticle", "SourceAuthor": "Mihaana Personal care",
            "AuthorId": "b6d830e5-163f-4854-b521-b566be3b4881", "Views": 1, "Likes": 0,
            "IsLiked": False, "IsSaved": False, "IsReposted": False, "IsMine": False}
    data.update(changes)
    return {"Success": True, "Message": None, "Data": data}


class Answer:
    def __init__(self, status=200, body=None, text=None, content_type="application/json"):
        self.status_code, self.body = status, body
        self.content = (text if text is not None else "").encode()
        self.headers = {"Content-Type": content_type}

    def json(self):
        if self.body is None:
            raise ValueError("not JSON")
        return self.body


@pytest.fixture
def details(monkeypatch):
    """A client whose backend answers what `backend.answer` holds and records each call."""
    app, _ = make_app()
    svc = app.extensions["bite"]
    svc.settings.backend_url = BACKEND
    db = SourceDb()
    svc.store = store(db)

    class Backend:
        answer = Answer(body=backend_bite())
        calls = []

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    backend = Backend()
    monkeypatch.setattr(api, "_backend_get", backend.get)
    yield app.test_client(), backend, db, svc
    svc.queue.stop()


def test_adds_the_source_slug_and_the_bite_slug_and_keeps_the_rest(details):
    client, backend, db, _ = details
    r = client.get(f"/v1/bites/{BITE_ID}", headers={"Authorization": "Bearer member-token"})
    assert r.status_code == 200
    body = r.get_json()
    data = body["Data"]
    assert data["SourceSlug"] == "annual-report-for-the-fy-25-26-211ceb11"
    assert data["BiteSlug"] == ("pfizer-divi-s-laboratories-and-sun-pharma-are-breaking-raw-material-"
                                "volatility-79c6de2b")
    # everything the backend sent is there, unchanged, with each slug beside its field
    sent = backend_bite()["Data"]
    assert {k: v for k, v in data.items() if k not in ("SourceSlug", "BiteSlug", "Layout")} == sent
    assert data["Layout"] is None and list(data)[-1] == "Layout"   # no layout saved: the standard card
    keys = list(data)
    assert keys[keys.index("BiteId") + 1] == "BiteSlug"
    assert keys[keys.index("SourceType") + 1] == "SourceSlug"
    assert body["Success"] is True and body["Message"] is None
    assert r.headers["Cache-Control"] == "private, no-store"


def test_asks_the_backend_with_the_members_own_token(details):
    client, backend, _, _ = details
    client.get(f"/v1/bites/{BITE_ID.upper()}?lang=hi",
               headers={"Authorization": "Bearer member-token", "Accept-Language": "hi", "Cookie": "x=1"})
    url, kwargs = backend.calls[-1]
    assert url == f"{BACKEND}/api/bites/{BITE_ID}"
    assert kwargs["headers"]["Authorization"] == "Bearer member-token"
    assert kwargs["headers"]["Accept-Language"] == "hi"
    assert "Cookie" not in kwargs["headers"]
    assert kwargs["params"] == [("lang", "hi")]
    assert kwargs["timeout"] == api.BACKEND_TIMEOUT_SEC


def test_an_article_gets_its_slug_and_a_post_gets_none(details):
    client, backend, db, _ = details
    backend.answer = Answer(body=backend_bite(SourcePostId=ARTICLE, SourceType="Article"))
    assert client.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]["SourceSlug"] == "greenpack-opens-second-pune-plant"
    before = db.queries
    backend.answer = Answer(body=backend_bite(SourcePostId=POST, SourceType="Quick BONC"))
    assert client.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]["SourceSlug"] is None
    assert db.queries == before   # a post has no slug: not even looked up


def test_a_bite_from_scratch_has_no_source_slug(details):
    client, backend, db, _ = details
    backend.answer = Answer(body=backend_bite(SourcePostId=None, SourceType=None))
    data = client.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]
    assert data["SourceSlug"] is None and data["BiteSlug"].endswith("-79c6de2b")
    assert db.queries == 0


def test_the_slug_is_looked_up_once_for_many_views(details):
    client, _, db, _ = details
    for _ in range(3):
        client.get(f"/v1/bites/{BITE_ID}")
    assert db.queries == 1


def test_the_bite_still_comes_back_when_the_database_is_down(details):
    client, _, _, svc = details
    svc.store = store(SourceDb(fail=True))
    r = client.get(f"/v1/bites/{BITE_ID}")
    assert r.status_code == 200
    assert r.get_json()["Data"]["SourceSlug"] is None
    svc.store = None
    assert client.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]["SourceSlug"] is None


def test_a_slug_the_backend_already_sends_is_kept(details):
    client, backend, db, _ = details
    backend.answer = Answer(body=backend_bite(SourceSlug="from-the-backend", BiteSlug="its-own"))
    data = client.get(f"/v1/bites/{BITE_ID}").get_json()["Data"]
    assert data["SourceSlug"] == "from-the-backend" and data["BiteSlug"] == "its-own"
    assert db.queries == 0


@pytest.mark.parametrize("status,message", [(401, "Unauthorized access :- the token is missing or invalid"),
                                            (404, "Bite not found")])
def test_the_backends_refusals_come_back_unchanged(details, status, message):
    client, backend, db, _ = details
    backend.answer = Answer(status, {"Success": False, "Message": message})
    r = client.get(f"/v1/bites/{BITE_ID}")
    assert r.status_code == status
    assert r.get_json() == {"Success": False, "Message": message}
    assert db.queries == 0


def test_an_answer_that_is_not_json_is_passed_on(details):
    client, backend, _, _ = details
    backend.answer = Answer(502, text="<html>Bad Gateway</html>", content_type="text/html")
    r = client.get(f"/v1/bites/{BITE_ID}")
    assert r.status_code == 502 and r.data == b"<html>Bad Gateway</html>"
    assert r.headers["Content-Type"].startswith("text/html")


def test_an_unreachable_backend_is_a_502(details):
    client, backend, _, _ = details
    backend.answer = requests.ConnectionError("down")
    r = client.get(f"/v1/bites/{BITE_ID}")
    assert r.status_code == 502
    assert r.get_json()["Data"]["code"] == "backend_unavailable"


def test_the_id_must_be_a_guid(details):
    client, backend, _, _ = details
    r = client.get("/v1/bites/not-a-guid")
    assert r.status_code == 400 and r.get_json()["Data"]["field"] == "BiteId"
    assert backend.calls == []


def test_off_without_the_backend_url(details):
    client, backend, _, svc = details
    svc.settings.backend_url = None
    r = client.get(f"/v1/bites/{BITE_ID}")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "backend_not_configured"


def test_open_even_when_the_service_has_a_token(details):
    """Its Authorization is the member's BONC token, not the service token."""
    client, backend, _, svc = details
    svc.settings.service_token = "service-secret"
    r = client.get(f"/v1/bites/{BITE_ID}", headers={"Authorization": "Bearer member-token"})
    assert r.status_code == 200
    assert backend.calls[-1][1]["headers"]["Authorization"] == "Bearer member-token"
