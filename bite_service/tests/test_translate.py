"""Language detection (the model names it, the service checks it) and translating a Bite."""
import json

import pytest

from app.config import Settings
from app.language import resolve
from app.llm import ScriptedClient
from app.summarizer import Article, Summarizer, SummaryFailed
from app.translate import TranslateRequest, structure, translate
from tests.test_api import make_app, wait_done

HINDI = ("हमारी कंपनी GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला। इसमें 120 लोग काम करते हैं "
         "और रोज़ 4.5 टन पैकेजिंग बनती है। ") * 12
FRENCH = ("Nous avons ouvert notre deuxième usine à Lyon en mars 2026 avec 120 personnes. Elle produit "
          "4,5 tonnes d'emballages compostables par jour pour l'industrie alimentaire. ") * 8
BITE = "• GreenPack opened a second plant in Pune in March 2026.\n• It employs 120 people.\n• It makes 4.5 tonnes a day."
HINDI_POINTS = ["GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला।", "इसमें 120 लोग काम करते हैं।",
                "यह रोज़ 4.5 टन बनाता है।"]


def summarizer(answers):
    client = ScriptedClient(answers)
    return Summarizer(Settings(), client), client


# -- detection ---------------------------------------------------------------------------------

def test_the_services_own_detection_wins_over_the_models_guess():
    assert resolve("Marathi", HINDI).code == "hi"            # the marker words say Hindi
    assert resolve(None, HINDI).name == "Hindi"


def test_the_model_names_what_detection_cannot_tell():
    d = resolve("French", FRENCH)
    assert (d.code, d.name) == ("fr", "French")
    assert (resolve("francais", FRENCH).code, resolve("Français", FRENCH).name) == ("fr", "French")
    assert resolve("Klingon", FRENCH).code is None and resolve("Klingon", FRENCH).name == "Klingon"
    assert resolve("", FRENCH).name is None and resolve("<script>", FRENCH).name is None


def test_the_models_language_must_fit_the_script():
    assert resolve("Hinglish", FRENCH).code is None            # no Hinglish words: a guess
    assert resolve("English", FRENCH).code is None
    assert resolve("Hindi", "Хинди текст").code is None        # the script says no
    assert resolve("Tamil", "Наш новый завод в Москве").code is None


def test_a_bite_reports_the_language_the_model_named():
    s, client = summarizer([json.dumps({"language": "French", "headline": "Nouvelle usine à Lyon",
                                        "summary": "Nous avons ouvert notre deuxième usine à Lyon en mars 2026."})])
    s.settings.retries.lengthen = 0
    r = s.summarize(Article(title="", body=FRENCH))
    assert (r.Language, r.LanguageName) == ("fr", "French")
    assert list(client.schemas[0]["properties"])[-1] == "language"     # after the text: see formats.py


def test_a_short_article_gets_its_language_from_the_tags_call():
    s, _ = summarizer([json.dumps({"language": "Hindi", "key_terms": ["इंदौर"], "hashtags": ["#इंदौर"]})])
    r = s.summarize(Article(title="भर्ती", body="हमने इंदौर में नई यूनिट शुरू की है। आवेदन 30 नवंबर तक करें।"))
    assert r.Source == "original" and (r.Language, r.LanguageName) == ("hi", "Hindi")


# -- translation -------------------------------------------------------------------------------

@pytest.mark.parametrize("text,fmt,fields", [
    ("One paragraph.", "brief", {"summary": "One paragraph."}),
    ("• a\n• b", "highlights", {"points": ["a", "b"]}),
    ("Intro.\n• a\n• b", "brief_highlights", {"intro": "Intro.", "points": ["a", "b"]}),
    ("• a\n• b\nSo what.", "highlights_takeaway", {"points": ["a", "b"], "takeaway": "So what."}),
    ("• a\nmiddle\n• b", "brief", {"summary": "• a\nmiddle\n• b"}),
])
def test_structure(text, fmt, fields):
    assert structure(text) == (fmt, fields)


def test_a_bulleted_bite_is_translated_point_for_point():
    s, client = summarizer([json.dumps({"headline": "पुणे में GreenPack का दूसरा प्लांट", "points": HINDI_POINTS,
                                        "hashtags": ["#ग्रीनपैक", "#पुणे"]})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      hashtags=("#GreenPack", "#Pune")))
    points = client.schemas[0]["properties"]["points"]
    assert points["minItems"] == points["maxItems"] == 3            # exactly as many points
    assert r.Summary.count("•") == 3 and r.Format == "highlights"
    assert (r.Language, r.LanguageName, r.SourceLanguage) == ("hi", "Hindi", "en")
    assert r.Hashtags == ["#ग्रीनपैक", "#पुणे"] and r.Script == "devanagari" and r.Warnings == []
    assert "Hindi, written in Devanagari script" in client.calls[0][0]["content"]
    assert "GreenPack opens in Pune" in client.calls[0][1]["content"]


def test_a_dropped_figure_is_flagged():
    s, _ = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS[:2] + ["यह रोज़ पैकेजिंग बनाता है।"]})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi"))
    assert {"Code": "number_left_out", "Values": ["4.5"]} in r.Warnings


def test_a_translation_in_the_wrong_language_is_asked_again():
    english = json.dumps({"headline": "GreenPack opens in Pune", "points": ["a b c"] * 3})
    hindi = json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS})
    s, client = summarizer([english, hindi])
    s.settings.retries.language = 1          # off by default in the tests (conftest.py)
    events = []
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi"),
                  on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    assert all(m["role"] != "assistant" for m in client.calls[1])      # a fresh request
    assert "IMPORTANT" in client.calls[1][-1]["content"] and r.Script == "devanagari"


def test_a_bite_already_in_that_language_is_refused():
    s, _ = summarizer([])
    with pytest.raises(SummaryFailed) as e:
        translate(s, TranslateRequest(headline="", summary=BITE, target="en"))
    assert e.value.code == "same_language"


# -- the API -----------------------------------------------------------------------------------

def test_languages_endpoint():
    app, _ = make_app()
    rows = app.test_client().get("/v1/bite/languages").get_json()["Data"]
    assert {"Code": "ta", "Name": "Tamil", "Native": "தமிழ்", "Script": "tamil"} in rows
    app.extensions["bite"].queue.stop()


def test_translate_endpoint_waits_for_the_translation():
    app, _ = make_app([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS})])
    c = app.test_client()
    r = c.post("/v1/bite/translate", json={"Headline": "GreenPack opens in Pune", "Summary": BITE,
                                            "TargetLanguage": "Hindi", "ContentId": 7, "Wait": True})
    assert r.status_code == 200 and r.get_json()["Message"] == "Translation ready."
    data = r.get_json()["Data"]
    assert data["Kind"] == "translate" and data["TargetLanguage"] == "hi"
    assert data["Result"]["Language"] == "hi" and data["Result"]["Summary"].count("•") == 3
    app.extensions["bite"].queue.stop()


def test_translate_endpoint_queues_without_wait():
    app, _ = make_app([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS})])
    c = app.test_client()
    job = c.post("/v1/bite/translate", json={"Summary": BITE, "TargetLanguage": "hi"})
    assert job.status_code == 202
    done = wait_done(c, job.get_json()["Data"]["JobId"])
    assert done["Status"] == "succeeded" and done["Result"]["LanguageName"] == "Hindi"
    app.extensions["bite"].queue.stop()


@pytest.mark.parametrize("payload,status,code", [
    ({"Summary": BITE, "TargetLanguage": "Klingon"}, 400, "invalid_field"),
    ({"Summary": BITE}, 400, "invalid_field"),
    ({"Summary": "", "TargetLanguage": "hi"}, 400, "invalid_field"),
    ({"Summary": "x" * 800, "TargetLanguage": "hi"}, 400, "invalid_field"),
    ({"Summary": BITE, "TargetLanguage": "hi", "Hashtags": ["#a"] * 6}, 400, "invalid_field"),
    ({"Summary": BITE, "TargetLanguage": "en"}, 422, "same_language"),
    ({"Summary": BITE, "TargetLanguage": "hi", "SourceLanguage": "hi"}, 422, "same_language"),
])
def test_translate_endpoint_refusals(payload, status, code):
    app, _ = make_app()
    r = app.test_client().post("/v1/bite/translate", json=payload)
    assert r.status_code == status and r.get_json()["Data"]["code"] == code
    app.extensions["bite"].queue.stop()


# -- Hindi into Hinglish -----------------------------------------------------------------------

def test_hindi_into_hinglish_goes_through_english():
    english = json.dumps({"headline": "GreenPack opens second Pune plant",
                          "points": ["GreenPack opened a second plant in Pune in March 2026.",
                                     "It employs 120 people.", "It makes 4.5 tonnes a day."]})
    hinglish = json.dumps({"headline": "GreenPack ne Pune mein doosra plant khola",
                           "points": ["GreenPack ne March 2026 mein Pune mein doosra plant khola.",
                                      "Isme 120 log kaam karte hain.", "Ye roz 4.5 ton banata hai."]})
    s, client = summarizer([english, hinglish])
    events = []
    t = translate(s, TranslateRequest(headline="GreenPack का दूसरा प्लांट", summary="\n".join("• " + p for p in HINDI_POINTS),
                                      target="hi-Latn", source="hi"), on_event=lambda k, d: events.append((k, d)))
    assert "into English" in client.calls[0][1]["content"] and "into Hinglish" in client.calls[1][1]["content"]
    assert '"GreenPack opened a second plant' in client.calls[1][1]["content"]     # the English goes in
    assert t.Headline == "GreenPack ne Pune mein doosra plant khola" and t.Summary.count("•") == 3
    assert (t.Language, t.SourceLanguage, t.Attempts) == ("hi-Latn", "hi", 2)
    assert not t.Warnings
    # Only the second step streams: the preview never shows the English in between.
    assert "GreenPack opened" not in "".join(d.get("Delta", "") for _, d in events)


def test_a_hinglish_translation_without_hindi_words_is_not_hinglish():
    from app.language import lacks_hindi
    assert lacks_hindi("Tecnologia AI thế giới đang phát triển, kỷ nguyên AI Agent độc lập bắt đầu ngay")
    assert not lacks_hindi("GreenPack ne March 2026 mein Pune mein doosra plant khola aur 120 log kaam karte hain")
    assert not lacks_hindi("Short text")       # too short to tell
