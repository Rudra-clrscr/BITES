"""Hashtags: their own field, suggested by the model, never inside the summary or headline."""
import json

from app.config import Settings
from app.formats import FORMATS
from app.hashtags import MAX_HASHTAGS, check, from_text, is_valid, normalize
from app.llm import ScriptedClient
from app.summarizer import Article, Summarizer
from app.textlen import length

from tests.test_api import make_app
from tests.test_summarizer import LONG_BODY

TAGS = ["#CompostablePackaging", "#Pune", "#Manufacturing"]


def run(answer, body=LONG_BODY, fmt="brief", finish="stop"):
    raw = answer if isinstance(answer, str) else json.dumps(answer)
    s = Summarizer(Settings(), ScriptedClient([(raw, finish)]))
    return s.summarize(Article(title="GreenPack opens second plant", body=body, format=fmt))


def test_valid_hashtags():
    for tag in ("#Pune", "#CompostablePackaging", "#FY26_Results", "#पैकेजिंग", "#MakeInIndia2026"):
        assert is_valid(tag), tag
    for tag in ("Pune", "#", "#2026", "#Two Words", "#a-b", "#" + "x" * 31, "##Pune"):
        assert not is_valid(tag), tag


def test_normalize_cleans_what_the_model_offers():
    raw = ["#compostable packaging", "Pune", "#pune", "#2026", "", "#Supply-Chain", 7, "#FMCG"]
    assert normalize(raw) == ["#CompostablePackaging", "#Pune", "#SupplyChain", "#FMCG"]
    assert len(normalize([f"#Tag{i}" for i in range(9)])) == MAX_HASHTAGS


def test_hashtags_already_in_the_article_are_found():
    text = "We shipped to Denmark! #Handloom #Bhagalpur #1 email@x.com &#39; #handloom"
    assert from_text(text) == ["#Handloom", "#Bhagalpur"]


def test_every_format_asks_for_hashtags_after_the_text():
    for fmt in FORMATS.values():
        props = list(fmt.schema()["properties"])
        # Key terms first, then the hashtags picked from them, both after the text.
        assert props[-3:] == ["key_terms", "hashtags", "language"] and props[0] == "headline"
        assert fmt.schema()["properties"]["hashtags"]["maxItems"] == MAX_HASHTAGS
    assert "hashtags" in Settings().prompts().system


def test_model_hashtags_are_returned_cleaned_and_not_counted():
    r = run({"headline": "#GreenPack opens in Pune", "summary": "We opened our #Pune plant in March 2026.",
             "hashtags": ["#compostable packaging", "Pune", "#2026"]})
    assert r.Hashtags == ["#CompostablePackaging", "#Pune"]
    assert "#" not in r.Summary and "#" not in r.Headline   # tags live only in Hashtags
    assert r.CharCount == length(r.Summary)


def test_a_hashtag_with_no_word_from_the_article_is_dropped():
    # Seen live: the model copied "#CompostablePackaging" from the prompt into a pump article.
    pump = "Our Pune industrial pump company started a supplier pilot for impellers. " * 20
    r = run({"headline": "H", "summary": "Our Pune pump company started a six-month supplier pilot.",
             "hashtags": ["#CompostablePackaging", "#IndustrialPumps", "#BusinessNetworks", "#PunePilot"]},
            body=pump)
    assert r.Hashtags == ["#IndustrialPumps", "#PunePilot"]


def test_relevance_works_for_hindi_tags():
    from app.hashtags import relevant
    assert relevant("#पैकेजिंग", "हमने पुणे में पैकेजिंग का नया प्लांट खोला")
    assert not relevant("#निर्यात", "हमने पुणे में पैकेजिंग का नया प्लांट खोला")


def test_key_terms_come_back_with_the_bite_cleaned():
    r = run({"headline": "H", "summary": "We opened our second plant in Pune in March 2026.",
             "key_terms": ["GreenPack Industries", " compostable  packaging ", "Pune", "pune", "Moon base"],
             "hashtags": ["#GreenPack", "#CompostablePackaging", "#Pune"]})
    assert r.KeyTerms == ["GreenPack Industries", "compostable packaging", "Pune"]
    assert r.Hashtags == ["#GreenPack", "#CompostablePackaging", "#Pune"]


def test_missing_hashtags_never_fail_the_bite():
    r = run({"headline": "H", "summary": "We opened our second plant in Pune in March 2026."})
    assert r.Hashtags == [] and r.Summary


def test_bullets_cut_off_in_the_hashtags_keep_every_point():
    full = json.dumps({"headline": "H", "points": ["One point here.", "Two point here.", "Three point here.",
                                                   "Four point here with more words."]})
    raw = full[:-1] + ', "hashtags": ["#Pune", "#Compo'
    r = run(raw, fmt="highlights", finish="length")
    assert r.Summary.count("•") == 4 and r.Hashtags == ["#Pune"]
    assert not any(w["Code"] == "model_stopped_early" for w in r.Warnings)


def test_short_article_offers_the_authors_own_hashtags():
    s = Summarizer(Settings(), ScriptedClient([]))
    r = s.summarize(Article(title="", body="First order shipped to Denmark! #Handloom #Bhagalpur", format="brief"))
    assert r.Source == "original" and r.Hashtags == ["#Handloom", "#Bhagalpur"]


def test_check_applies_the_rule_to_an_authors_list():
    assert check(TAGS)["Ok"]
    assert check(["#Pune", "#pune"])["Duplicates"] == ["#pune"]
    assert check(["#Pune", "no hash"])["Invalid"] == ["no hash"]
    assert not check([f"#Tag{i}" for i in range(6)])["Ok"]
    assert not check("#Pune")["Ok"]


def test_measure_checks_hashtags_when_sent():
    app, _ = make_app()
    c = app.test_client()
    try:
        ok = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "S", "Hashtags": TAGS}).get_json()["Data"]
        assert ok["Ok"] and ok["Hashtags"]["Count"] == 3
        bad = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "S", "Hashtags": ["#a b"]}).get_json()["Data"]
        assert not bad["Ok"] and bad["Hashtags"]["Invalid"] == ["#a b"]
        none = c.post("/v1/bite/measure", json={"Headline": "H", "Summary": "S"}).get_json()["Data"]
        assert none["Ok"] and "Hashtags" not in none
    finally:
        app.extensions["bite"].queue.stop()
