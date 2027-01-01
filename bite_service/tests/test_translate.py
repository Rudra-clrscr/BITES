"""Language detection (the model names it, the service checks it) and translating a Bite."""
import json

import pytest

from app.config import Settings
from app.language import resolve
from app.llm import ScriptedClient
from app.summarizer import Article, Summarizer, SummaryFailed
from app.translate import TranslateRequest, left_out_names, odd_words, structure, translate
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
    assert (resolve("espanol", FRENCH).code, resolve("Español", FRENCH).name) == ("es", "Spanish")
    assert (resolve("Dansk", FRENCH).code, resolve("Afrikaans", FRENCH).code) == ("da", "af")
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
    r = s.summarize(Article(title="", body=FRENCH, format="brief"))
    assert (r.Language, r.LanguageName) == ("fr", "French")
    assert list(client.schemas[0]["properties"])[-1] == "language"     # after the text: see formats.py


def test_a_short_article_gets_its_language_from_the_tags_call():
    s, _ = summarizer([json.dumps({"language": "Hindi", "key_terms": ["इंदौर"], "hashtags": ["#इंदौर"]})])
    r = s.summarize(Article(title="भर्ती", body="हमने इंदौर में नई यूनिट शुरू की है। आवेदन 30 नवंबर तक करें।", format="brief"))
    assert r.Source == "original" and (r.Language, r.LanguageName) == ("hi", "Hindi")


# -- translation -------------------------------------------------------------------------------

@pytest.mark.parametrize("text,fmt,fields", [
    ("One paragraph.", "brief", {"summary": "One paragraph."}),
    ("• a\n• b", "highlights", {"points": ["a", "b"]}),
    ("Intro.\n• a\n• b", "brief_highlights", {"intro": "Intro.", "points": ["a", "b"]}),
    ("• a\n• b\nSo what.", "highlights_takeaway", {"points": ["a", "b"], "takeaway": "So what."}),
    ("• a\nmiddle\n• b", "brief", {"summary": "• a\nmiddle\n• b"}),
    ("Intro.\n• a\n• b\nSo what.", "brief_highlights_takeaway",
     {"intro": "Intro.", "points": ["a", "b"], "takeaway": "So what."}),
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
    assert len(rows) == 24
    for expected in (
        {"Code": "ta", "Name": "Tamil", "Native": "தமிழ்", "Script": "tamil"},
        {"Code": "es", "Name": "Spanish", "Native": "Español", "Script": "latin"},
        {"Code": "fr", "Name": "French", "Native": "Français", "Script": "latin"},
        {"Code": "de", "Name": "German", "Native": "Deutsch", "Script": "latin"},
        {"Code": "nl", "Name": "Dutch", "Native": "Nederlands", "Script": "latin"},
        {"Code": "da", "Name": "Danish", "Native": "Dansk", "Script": "latin"},
        {"Code": "it", "Name": "Italian", "Native": "Italiano", "Script": "latin"},
        {"Code": "af", "Name": "Afrikaans", "Native": "Afrikaans", "Script": "latin"},
        {"Code": "ja", "Name": "Japanese", "Native": "日本語", "Script": "cjk"},
        {"Code": "ko", "Name": "Korean", "Native": "한국어", "Script": "hangul"},
        {"Code": "zh", "Name": "Chinese", "Native": "中文", "Script": "cjk"},
        {"Code": "ar", "Name": "Arabic", "Native": "العربية", "Script": "arabic"},
    ):
        assert expected in rows
    app.extensions["bite"].queue.stop()


@pytest.mark.parametrize("target,headline,points,script", [
    ("es", "GreenPack abre su segunda planta en Pune",
     ["GreenPack abrió su segunda planta en Pune en marzo de 2026.", "Emplea a 120 personas.", "Produce 4.5 toneladas al día."],
     "latin"),
    ("ja", "GreenPackがプネに第二工場を開設",
     ["GreenPackは2026年三月にプネに第二工場を開設しました。", "従業員数は120人で、食品包装材を製造しています。", "毎日4.5トンの生分解性包装材を生産しています。"],
     "cjk"),
    ("ko", "푸네에 두 번째 공장을 설립한 그린팩",
     ["그린팩은 2026년 삼월 인도 푸네에 두 번째 친환경 식품 포장 공장을 열었습니다.", "현재 이 공장에서는 120명의 직원이 함께 일하고 있습니다.", "사탕수수 섬유를 활용해 하루 4.5톤의 포장재를 생산합니다."],
     "hangul"),
    ("zh", "在浦那开设第二家环保包装工厂",
     ["该企业在2026年三月于浦那开设了第二家环保包装工厂。", "新工厂目前雇佣了120名员工并投入全面运营。", "工厂每天利用甘蔗渣生产4.5吨可堆肥食品包装。"],
     "cjk"),
    ("ar", "GreenPack تفتتح مصنعها الثاني في بوني",
     ["افتتحت GreenPack مصنعها الثاني في بوني في مارس 2026.", "يعمل فيه 120 موظفا.", "ينتج 4.5 طن يوميا."],
     "arabic"),
])
def test_translate_supports_new_languages(target, headline, points, script):
    s, _ = summarizer([json.dumps({"headline": headline, "points": points})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target=target))
    assert r.Language == target and r.Script == script and r.Warnings == []
    assert r.Summary.count("•") == 3


STEPS_LAYOUT = {"Image": "top", "KeyPoints": "end", "Style": "steps", "Tag": "Playbook",
                "Callout": {"Label": "Takeaway", "Text": "120 people from March 2026"}, "Comparison": None,
                "Steps": [{"Title": "Open the plant", "Text": "Pune, March 2026"}, {"Title": "Hire", "Text": ""}],
                "BlockPosition": "end"}
HINDI_CARD = {"tag": "प्लेबुक", "callout": "मार्च 2026 से 120 लोग",
              "steps": [{"title": "प्लांट खोलें", "text": "पुणे, मार्च 2026"}, {"title": "भर्ती करें", "text": ""}]}


def test_the_cards_words_are_translated_in_the_same_call():
    s, client = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **HINDI_CARD})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert len(client.calls) == 1
    props = client.schemas[0]["properties"]
    assert props["steps"]["minItems"] == props["steps"]["maxItems"] == 2
    assert props["steps"]["items"]["required"] == ["title", "text"]      # a step is one object
    assert "callout_label" not in props            # "Takeaway" is a key the apps know: kept
    assert r.Layout["Tag"] == "प्लेबुक" and r.Layout["Callout"] == {"Label": "Takeaway", "Text": "मार्च 2026 से 120 लोग"}
    assert r.Layout["Steps"] == [{"Title": "प्लांट खोलें", "Text": "पुणे, मार्च 2026"}, {"Title": "भर्ती करें", "Text": ""}]
    # positions and style untouched; the figures checked across the card too
    assert (r.Layout["Style"], r.Layout["KeyPoints"], r.Layout["BlockPosition"]) == ("steps", "end", "end")
    assert r.Warnings == []


def test_a_comparison_and_an_authors_own_label_are_translated():
    lay = {"Image": "top", "KeyPoints": "end", "Style": "comparison", "Tag": None,
           "Callout": {"Label": "Our view", "Text": "Faster"}, "Steps": None, "BlockPosition": "end",
           "Comparison": {"Left": {"Label": "Before", "Items": ["One plant", "60 people"]},
                          "Right": {"Label": "Now", "Items": ["Two plants", "120 people"]}}}
    answer = {"headline": "पुणे में प्लांट", "points": HINDI_POINTS, "callout_label": "हमारी राय", "callout": "तेज़",
              "left_label": "पहले", "left": ["एक प्लांट", "60 लोग"], "right_label": "अब", "right": ["दो प्लांट", "120 लोग"]}
    s, client = summarizer([json.dumps(answer)])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi", layout=lay))
    assert r.Layout["Callout"] == {"Label": "हमारी राय", "Text": "तेज़"}
    assert r.Layout["Comparison"] == {"Left": {"Label": "पहले", "Items": ["एक प्लांट", "60 लोग"]},
                                      "Right": {"Label": "अब", "Items": ["दो प्लांट", "120 लोग"]}}
    assert "60" not in [v for w in r.Warnings for v in w["Values"]]


def test_letters_of_a_third_script_in_the_card_are_asked_again():
    korean = {**HINDI_CARD, "steps": [{"title": "प्लांट खोलें", "text": "सबसे 어둡े अयल"}, {"title": "भर्ती करें", "text": ""}]}
    s, client = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **korean}),
                            json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **HINDI_CARD})])
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert r.Attempts == 2 and "IMPORTANT" in client.calls[1][-1]["content"]
    assert r.Layout["Steps"][0]["Text"] == "पुणे, मार्च 2026" and r.Warnings == []
    # still there after the retry: kept, with a warning
    s, _ = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **korean})] * 2)
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert {"Code": "script_mismatch", "Values": ["devanagari", "hangul"]} in r.Warnings
    # Vietnamese letters are Latin, but not a name
    viet = {**HINDI_CARD, "steps": [{"title": "प्लांट खोलें", "text": "सबसे tối अयाल"}, {"title": "भर्ती करें", "text": ""}]}
    s, _ = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **viet})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert {"Code": "script_mismatch", "Values": ["devanagari", "latin"]} in r.Warnings


def test_words_that_are_not_words_of_the_language_are_found():
    # what the app saw on 31 Dec: half Hindi, half English; English left as it was; a sign twice
    assert odd_words("मार्केट पULSE", "devanagari") == ["पULSE"]
    assert odd_words("हेलाइन bulbs टाईक", "devanagari") == ["bulbs"]
    assert odd_words("सबसे काले अisle में", "devanagari") == ["अisle"]
    assert odd_words("फ़ज़़़ीय से बदलें", "devanagari") == ["फ़ज़़़ीय"]
    # names, abbreviations (with Marathi's own ending), links, figures and hashtags are fine
    assert odd_words("GreenPack ने LED लगाए, LEDला मानक, iPhone, bonc.com पर 2.5 टन #LED", "devanagari") == []
    assert odd_words("the bulbs", "latin") == []          # English and Hinglish: checked by language


def test_a_word_left_in_english_is_asked_again_by_name():
    pulse = {**HINDI_CARD, "tag": "मार्केट पULSE"}
    s, client = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **pulse}),
                            json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **HINDI_CARD})])
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert r.Attempts == 2 and '"पULSE"' in client.calls[1][-1]["content"]
    assert r.Layout["Tag"] == "प्लेबुक" and r.Warnings == []
    # still there: the answer with fewer such words is kept, and they are named in a warning
    worse = {**pulse, "callout": "मार्च 2026 से 120 bulbs"}
    s, _ = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **pulse}),
                       json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **worse})])
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert r.Layout["Callout"]["Text"] == "मार्च 2026 से 120 लोग"
    assert {"Code": "untranslated_words", "Values": ["पULSE"]} in r.Warnings


# -- the translation model (Hy-MT3): numbered lines, not JSON -----------------------------------

HY_LINES = ["1. पुणे में GreenPack का प्लांट", "2. GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला।",
            "3. इसमें 120 लोग काम करते हैं।", "4. यह रोज़ 4.5 टन बनाता है।", "5. प्लेबुक।",
            "6. मार्च 2026 से 120 लोग", "7. प्लांट खोलें", "8. पुणे, मार्च 2026", "9. भर्ती करें",
            "10. GreenPack", "11. कंपोस्टेबल पैकेजिंग"]


def translator_on(s):
    from app.config import TranslatorSettings
    s.settings.translator = TranslatorSettings(model="bonc-translate")


def ask_steps(s):
    return translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                         hashtags=("#GreenPack", "#CompostablePackaging"), layout=STEPS_LAYOUT))


def test_the_translation_model_gets_numbered_lines_and_its_lines_make_the_answer():
    s, client = summarizer(["\n".join(HY_LINES)])
    translator_on(s)
    r = ask_steps(s)
    assert client.models == ["bonc-translate"] and client.schemas == [None]     # its own model, no JSON
    prompt = client.calls[0][-1]["content"]
    assert "into Hindi" in prompt and "\n5. Playbook\n" in prompt and "\n9. Hire\n" in prompt
    assert "10. GreenPack" in prompt and "11. Compostable Packaging" in prompt   # a name stays one word
    assert r.Headline == "पुणे में GreenPack का प्लांट" and r.Summary.count("•") == 3
    assert r.Layout["Tag"] == "प्लेबुक"          # the "।" it put after a label is taken off
    assert r.Layout["Steps"] == [{"Title": "प्लांट खोलें", "Text": "पुणे, मार्च 2026"}, {"Title": "भर्ती करें", "Text": ""}]
    assert r.Hashtags == ["#GreenPack", "#कंपोस्टेबलपैकेजिंग"]
    assert r.Model == "BONC B&G AI Translate" and r.Warnings == [] and r.Attempts == 1


def test_a_french_thousands_space_is_one_figure():
    from app.translate import _number_warnings
    assert _number_warnings("about Rs 2,500 a set, down from Rs 6,000", "environ 2\u202f500 roupies, contre 6 000") == []


def test_figures_are_read_the_way_the_language_writes_them():
    from app.translate import _number_warnings
    # Danish and German: a dot groups thousands, a comma is the decimal point
    assert _number_warnings("Rs 2,500 a set, 4.5 tonnes", "2.500 Rs pr. sæt, 4,5 tons", "da") == []
    assert _number_warnings("Rs 2,500 a set, 4.5 tonnes", "2.500 Rs je Satz, 4,5 Tonnen", "de") == []
    # an English-style figure left as it was still reads the same
    assert _number_warnings("Rs 2,500 a set", "Rs 2,500 pr. sæt", "da") == []
    # Hindi keeps the English way: 2.500 there is not 2,500
    assert _number_warnings("Rs 2,500 a set", "2.500 रुपये", "hi") != []


def test_an_abbreviation_hashtag_is_kept_and_not_sent():
    from app.translate import _pieces
    pieces = _pieces({"headline": "LED for cars", "hashtags": ["#LED", "#FY26", "#CarLighting"]})
    assert [t for _, t in pieces] == ["LED for cars", "Car Lighting"]


def test_lines_missing_are_asked_again_then_the_translation_fails():
    s, client = summarizer(["\n".join(HY_LINES[:6]), "\n".join(HY_LINES)])
    translator_on(s)
    assert ask_steps(s).Layout["Tag"] == "प्लेबुक" and client.models == ["bonc-translate"] * 2
    # still missing: no other model is asked
    s, client = summarizer(["\n".join(HY_LINES[:6]), "\n".join(HY_LINES[:9]), "never asked"])
    translator_on(s)
    with pytest.raises(SummaryFailed) as e:
        ask_steps(s)
    assert e.value.code == "invalid_output" and client.models == ["bonc-translate"] * 2


def test_an_error_of_the_translation_model_is_the_translations():
    from app.llm import LlmError
    s, client = summarizer([LlmError("bad_response", "model server answered 404"), "never asked"])
    translator_on(s)
    with pytest.raises(LlmError):
        ask_steps(s)
    assert client.models == ["bonc-translate"]


def test_every_language_goes_to_it_but_a_bite_in_hinglish():
    kannada = "\n".join(f"{i}. ಸಾಲು {i}" for i in range(1, 5))
    s, client = summarizer([kannada])
    translator_on(s)
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="kn"))
    assert client.models == ["bonc-translate"] and "into Kannada" in client.calls[0][-1]["content"]
    # a Bite IN Hinglish: the Bite model, with its JSON prompt (Hy-MT3 misreads Hinglish)
    s, client = summarizer([json.dumps({"headline": "GreenPack opens in Pune",
                                        "points": ["GreenPack opened a plant in Pune.", "It employs 120 people.",
                                                   "It makes 4.5 tonnes a day."]})])
    translator_on(s)
    r = translate(s, TranslateRequest(headline="Pune mein GreenPack ka plant", target="en", source="hi-Latn",
                                      summary="• GreenPack ne Pune mein plant khola.\n• Isme 120 log kaam karte hain.\n"
                                              "• Yeh roz 4.5 tonne banata hai."))
    assert client.models == [None] and client.schemas[0] is not None and r.Model == "BONC B&G AI"


HINGLISH_CHAKAN = ("• GreenPack Industries ne is March Chakan, Pune mein apna doosra plant khola.\n"
                   "• Isme 120 log kaam karte hain.\n• Yeh roz 4.5 ton compostable packaging banata hai.")


def _english(first_point: str) -> str:
    return json.dumps({"headline": "GreenPack opens a second plant in Pune",
                       "points": [first_point, "It employs 120 people.", "It makes 4.5 tonnes of compostable packaging a day."]})


def test_the_names_of_a_bite_in_latin_letters():
    src = "GreenPack ne Pune mein plant khola\n• Is March Chakan mein khola. Talk to Sahyadri, #Pune, LED."
    assert left_out_names(src, "GreenPack opened a plant in Pune this March.") == ["Chakan", "Sahyadri"]
    assert left_out_names(src, "GreenPack, Chakan (Pune) and Sahyadri") == []
    # not a word that starts a line or a sentence, a month, a hashtag or an abbreviation
    assert left_out_names("Talk to them. Start now in March, #Pune, with LED.", "") == []


def test_a_name_left_out_from_hinglish_into_english_is_asked_for_again():
    s, client = summarizer([_english("GreenPack Industries opened its second plant in Pune this March."),
                            _english("GreenPack Industries opened its second plant in Chakan, Pune, this March.")])
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack ne Pune mein doosra plant khola", summary=HINGLISH_CHAKAN,
                                      target="en", source="hi-Latn"))
    assert r.Attempts == 2 and "Chakan" in r.Summary and r.Warnings == []
    retry = client.calls[1][-1]["content"]
    assert "Chakan" in retry and "must be in" not in retry      # the names, not "wrong language"
    # left out twice: the answer, and a warning
    s, client = summarizer([_english("GreenPack Industries opened its second plant in Pune this March.")] * 2)
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="GreenPack ne Pune mein doosra plant khola", summary=HINGLISH_CHAKAN,
                                      target="en", source="hi-Latn"))
    assert {"Code": "name_left_out", "Values": ["Chakan"]} in r.Warnings


def test_a_name_of_the_points_kept_in_the_headline_alone_is_still_left_out():
    # staging, 1 Jan 2027: "Chakan" in the headline, gone from the points
    in_headline = json.dumps({"headline": "New plant opens in Chakan",
                              "points": ["GreenPack Industries opened its second plant in Pune this March.",
                                         "It employs 120 people.", "It makes 4.5 tonnes of compostable packaging a day."]})
    s, client = summarizer([in_headline, _english("GreenPack Industries opened its second plant in Chakan, Pune, this March.")])
    s.settings.retries.language = 1
    r = translate(s, TranslateRequest(headline="Chakan mein naya plant shuru", summary=HINGLISH_CHAKAN,
                                      target="en", source="hi-Latn"))
    assert r.Attempts == 2 and "Chakan" in r.Summary and r.Warnings == []
    # a name of the headline may move into the points
    s, client = summarizer([_english("GreenPack Industries opened its second plant in Chakan, Pune, this March.")])
    r = translate(s, TranslateRequest(headline="Chakan mein naya plant shuru", summary=HINGLISH_CHAKAN,
                                      target="en", source="hi-Latn"))
    assert r.Attempts == 1 and r.Warnings == []


def test_english_into_hinglish_is_its_everyday_hindi_in_latin_letters():
    lines = ["1. पुणे में GreenPack का दूसरा प्लांट", "2. GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला।",
             "3. इसमें 120 लोग काम करते हैं।", "4. यह रोज़ 4.5 टन बनाता है।"]
    s, client = summarizer(["\n".join(lines)])
    translator_on(s)
    r = translate(s, TranslateRequest(headline="GreenPack's second plant in Pune", summary=BITE, target="hi-Latn"))
    prompt = client.calls[0][-1]["content"]
    assert client.models == ["bonc-translate"] and "Hinglish" in prompt and "Devanagari" in prompt
    assert r.Headline == "Pune mein GreenPack ka doosra plant"
    assert r.Summary.split("\n")[1] == "• Isme 120 log kaam karte hain."
    assert r.Script == "latin" and r.Model == "BONC B&G AI Translate" and r.Warnings == []


def test_the_service_needs_a_translation_model(monkeypatch, tmp_path):
    import yaml
    from app.config import DEFAULT_SETTINGS
    raw = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    assert Settings.load().translator.model == "bonc-translate"
    raw["translator"]["model"] = ""
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="translator.model"):
        Settings.load(path)
    monkeypatch.setenv("TRANSLATE_MODEL", "other-translate")
    assert Settings.load(path).translator.model == "other-translate"


def test_its_odd_words_are_asked_of_it_again():
    pulse = [*HY_LINES[:4], "5. मार्केट पULSE", *HY_LINES[5:]]
    s, client = summarizer(["\n".join(pulse), "\n".join(HY_LINES)])
    translator_on(s)
    s.settings.retries.language = 1
    r = ask_steps(s)
    assert client.models == ["bonc-translate", "bonc-translate"]
    assert r.Layout["Tag"] == "प्लेबुक" and r.Attempts == 2 and r.Warnings == []


def test_a_piece_the_model_left_out_keeps_its_words_and_no_layout_is_none():
    s, _ = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, "tag": "",
                                   "callout": "मार्च 2026 से 120 लोग", "steps": [{"title": "", "text": "x"}]})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi",
                                      layout=STEPS_LAYOUT))
    assert r.Layout["Tag"] == "Playbook" and r.Layout["Steps"][0]["Title"] == "Open the plant"
    s, client = summarizer([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS})])
    r = translate(s, TranslateRequest(headline="GreenPack opens in Pune", summary=BITE, target="hi"))
    assert r.Layout is None and "tag" not in client.schemas[0]["properties"]


def test_translate_endpoint_takes_the_layout_and_checks_it():
    app, _ = make_app([json.dumps({"headline": "पुणे में प्लांट", "points": HINDI_POINTS, **HINDI_CARD})])
    c = app.test_client()
    bad = c.post("/v1/bite/translate", json={"Summary": BITE, "TargetLanguage": "hi", "Layout": {"Image": "nowhere"}})
    assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "Layout"
    r = c.post("/v1/bite/translate", json={"Headline": "GreenPack opens in Pune", "Summary": BITE,
                                            "TargetLanguage": "hi", "Layout": STEPS_LAYOUT, "Wait": True})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["Data"]["Result"]["Layout"]["Steps"][0]["Title"] == "प्लांट खोलें"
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
    job_id = job.get_json()["Data"]["JobId"]
    assert job.get_json()["Data"]["StreamUrl"] == f"/v1/bite/translate/{job_id}/stream"
    done = wait_done(c, job_id)
    assert done["Status"] == "succeeded" and done["Result"]["LanguageName"] == "Hindi"
    assert c.get(f"/v1/bite/translate/{job_id}").get_json()["Data"]["Status"] == "succeeded"
    events = c.get(f"/v1/bite/translate/{job_id}/stream").get_data(as_text=True)
    assert "event: done" in events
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

def test_hindi_into_hinglish_needs_no_model():
    s, client = summarizer([])
    translator_on(s)
    events = []
    t = translate(s, TranslateRequest(headline="GreenPack का दूसरा प्लांट", summary="\n".join("• " + p for p in HINDI_POINTS),
                                      target="hi-Latn", source="hi", hashtags=("#ग्रीनपैक", "#पुणे")),
                  on_event=lambda k, d: events.append((k, d)))
    assert client.calls == []                       # written in Latin letters, nothing asked
    assert t.Headline == "GreenPack ka doosra plant"
    assert t.Summary.split("\n")[0] == "• GreenPack ne March 2026 mein Pune mein doosra plant khola."
    assert t.Summary.split("\n")[1] == "• Isme 120 log kaam karte hain."
    assert t.Hashtags[1] == "#Pune"
    assert (t.Language, t.SourceLanguage, t.Script, t.Attempts) == ("hi-Latn", "hi", "latin", 1)
    assert not t.Warnings and ("summary", {"Delta": t.Summary}) in events


def test_a_hinglish_translation_without_hindi_words_is_not_hinglish():
    from app.language import lacks_hindi
    assert lacks_hindi("Tecnologia AI thế giới đang phát triển, kỷ nguyên AI Agent độc lập bắt đầu ngay")
    assert not lacks_hindi("GreenPack ne March 2026 mein Pune mein doosra plant khola aur 120 log kaam karte hain")
    assert not lacks_hindi("Short text")       # too short to tell
