"""A Bite's slug (/bites/<title words>-<first 8 of BiteId>) and GET /v1/bite/slug/<slug>."""
import pytest

from app.bite_slug import bite_slug, id_start
from app.bite_store import SLUG_CACHE_SEC, BiteStore
from app.config import DbSettings
from tests.test_api import app_client, make_app  # noqa: F401 (app_client: a fixture)

BITE = "00affe31-0e5d-49bc-8db3-110e2e36ebde"
TWIN = "00affe31-9999-4999-8999-999999999999"     # starts like BITE: a rare clash
TITLE = "Five habits that shortened our remote team's weekly meetings"
SLUG = "five-habits-that-shortened-our-remote-team-s-weekly-meetings-00affe31"


@pytest.mark.parametrize("title, slug", [
    (TITLE, SLUG),
    ("🌱 GreenPack opens 2nd plant in Pune!", "greenpack-opens-2nd-plant-in-pune-00affe31"),
    ("पुणे की कंपनी ने दूसरा प्लांट खोला", "पुणे-की-कंपनी-ने-दूसरा-प्लांट-खोला-00affe31"),   # words kept, unlike articles
    ("  --  ", "00affe31"),
    ("", "00affe31"),
    (None, "00affe31"),
])
def test_the_slug_is_the_titles_words_and_the_ids_start(title, slug):
    assert bite_slug(title, BITE.upper()) == slug


def test_a_long_title_is_cut_at_a_word():
    slug = bite_slug("word " * 40, BITE)
    words = slug[:-len("-00affe31")]
    assert len(words) <= 80 and words.endswith("word") and not words.startswith("-")
    assert bite_slug("x" * 200, BITE) == "x" * 80 + "-00affe31"     # one long word: cut at 80


@pytest.mark.parametrize("slug, start", [
    (SLUG, "00affe31"), ("00AFFE31", "00affe31"), ("any-words-00affe31", "00affe31"),
    ("no-id-here", None), ("words-00affe3", None), ("words00affe31", None), ("", None),
])
def test_the_id_start_is_the_last_8_characters(slug, start):
    assert id_start(slug) == start


class SlugDb:
    def __init__(self, rows=None, fail=False):
        self.rows = rows if rows is not None else {"00AFFE31%": [(BITE, TITLE)]}
        self.queries, self.fail = 0, fail

    def connect(self):
        return self

    def cursor(self):
        return self

    def close(self):
        pass

    def execute(self, sql, params):
        assert "FROM dbo.Bites" in sql and "IsDeleted" in sql
        self.queries += 1
        if self.fail:
            raise OSError("database down")
        self.found = self.rows.get(params[0], [])

    def fetchall(self):
        return self.found


def store(db, clock=None):
    return BiteStore(DbSettings(server="db", database="d", user="u"), connect=db.connect, clock=clock)


@pytest.fixture
def slugs():
    app, _ = make_app()
    db = SlugDb()
    app.extensions["bite"].store = store(db)
    yield app.test_client(), db, app
    app.extensions["bite"].queue.stop()


def test_the_page_finds_its_bite(slugs):
    client, _, _ = slugs
    r = client.get(f"/v1/bite/slug/{SLUG}")
    assert r.status_code == 200
    assert r.get_json()["Data"] == {"BiteId": BITE, "Slug": SLUG, "IsCanonical": True,
                                    "Url": f"https://boncnetwork.com/bites/{SLUG}"}


def test_old_or_wrong_words_still_find_it_and_name_the_right_address(slugs):
    client, _, _ = slugs
    data = client.get("/v1/bite/slug/an-old-title-00AFFE31").get_json()["Data"]
    assert data["BiteId"] == BITE and data["Slug"] == SLUG and data["IsCanonical"] is False
    assert client.get("/v1/bite/slug/00affe31").get_json()["Data"]["IsCanonical"] is False


def test_a_hindi_address_is_encoded_in_the_url(slugs):
    client, db, app = slugs
    db.rows = {"00AFFE31%": [(BITE, "दूसरा प्लांट")]}
    data = client.get("/v1/bite/slug/दूसरा-प्लांट-00affe31").get_json()["Data"]
    assert data["IsCanonical"] is True and data["Slug"] == "दूसरा-प्लांट-00affe31"
    assert data["Url"].startswith("https://boncnetwork.com/bites/%E0%A4") and data["Url"].endswith("-00affe31")


def test_two_bites_starting_alike_are_told_apart_by_their_words(slugs):
    client, db, _ = slugs
    db.rows = {"00AFFE31%": [(TWIN, "A newer Bite"), (BITE, TITLE)]}     # newest first
    assert client.get(f"/v1/bite/slug/{SLUG}").get_json()["Data"]["BiteId"] == BITE
    assert client.get("/v1/bite/slug/a-newer-bite-00affe31").get_json()["Data"]["BiteId"] == TWIN
    # Words that match neither: the newest.
    assert client.get("/v1/bite/slug/something-else-00affe31").get_json()["Data"]["BiteId"] == TWIN


@pytest.mark.parametrize("slug, status, code", [
    ("no-id-here", 400, "invalid_field"),
    ("unknown-words-12345678", 404, "bite_not_found"),
])
def test_an_address_that_finds_nothing_says_why(slugs, slug, status, code):
    client, _, _ = slugs
    r = client.get(f"/v1/bite/slug/{slug}")
    assert r.status_code == status and r.get_json()["Data"]["code"] == code


def test_without_a_database(app_client):
    client, _ = app_client
    r = client.get(f"/v1/bite/slug/{SLUG}")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "db_not_configured"


def test_when_the_database_is_down(slugs):
    client, _, app = slugs
    app.extensions["bite"].store = store(SlugDb(fail=True))
    r = client.get(f"/v1/bite/slug/{SLUG}")
    assert r.status_code == 503 and r.get_json()["Data"]["code"] == "unavailable"


def test_found_bites_are_kept_briefly_and_a_new_one_is_found_at_once():
    db, now = SlugDb(rows={}), [0.0]
    s = store(db, clock=lambda: now[0])
    assert s.bites_starting("00affe31") == []
    db.rows = {"00AFFE31%": [(BITE.upper(), TITLE)]}                    # posted a moment later
    assert s.bites_starting("00AFFE31") == [(BITE, TITLE)]
    assert s.bites_starting("00affe31") == [(BITE, TITLE)]
    assert db.queries == 2
    now[0] = SLUG_CACHE_SEC + 1
    s.bites_starting("00affe31")
    assert db.queries == 3
