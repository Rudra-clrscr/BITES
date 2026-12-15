"""Multilingual Bites: an article in any language gets its Bite in that same language. Script
and language detection, and the checks that keep the Bite in its article's language."""
import json

import pytest

from app.config import Settings
from app.facts import numbers
from app.language import LANGUAGES, describe, detect, reads_as_english
from app.llm import ScriptedClient
from app.summarizer import Article, Summarizer, numbers_not_in_source
from app.textlen import script_of

TAMIL = ("2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் நிறுவனத்தைத் தொடங்கினோம். இன்று எங்களிடம் 210 "
         "பணியாளர்கள் உள்ளனர், மாதம் 3.2 லட்சம் மீட்டர் துணியை உற்பத்தி செய்கிறோம். ") * 12
HINDI = ("हमारी कंपनी GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला। इसमें 120 लोग काम करते हैं "
         "और रोज़ 4.5 टन पैकेजिंग बनती है। ") * 12


def answer(headline, summary):
    return json.dumps({"headline": headline, "summary": summary})


def make(answers):
    settings = Settings()
    settings.retries.language = 1
    client = ScriptedClient(answers)
    return Summarizer(settings, client), client


# -- scripts and languages ---------------------------------------------------------------------

@pytest.mark.parametrize("text,script", [
    ("எங்கள் இரண்டாவது ஆலை", "tamil"), ("আমাদের নতুন গুদাম", "bengali"),
    ("ਸਾਡਾ ਨਵਾਂ ਪਲਾਂਟ", "gurmukhi"), ("અમારો નવો પ્લાન્ટ", "gujarati"),
    ("ನಮ್ಮ ಹೊಸ ಘಟಕ", "kannada"), ("మా కొత్త ప్లాంట్", "telugu"), ("ഞങ്ങളുടെ പുതിയ പ്ലാന്റ്", "malayalam"),
    ("ଆମର ନୂଆ କାରଖାନା", "oriya"), ("ہمارا نیا کارخانہ", "arabic"), ("Наш новый завод", "cyrillic"),
    ("我们的新工厂", "cjk"), ("हमारा नया प्लांट", "devanagari"), ("Our new plant", "latin"),
    ("Humne नया plant शुरू kiya", "mixed"), ("120 / 45%", "unknown"),
])
def test_script_of_tells_the_major_scripts_apart(text, script):
    assert script_of(text) == script


@pytest.mark.parametrize("text,code", [
    ("हमने 2018 में इंदौर में यूनिट शुरू की और आज हम 11 राज्यों में हैं।", "hi"),
    ("आम्ही २०२१ मध्ये संस्था सुरू केली आणि आज संस्थेचे ८५० सभासद आहेत.", "mr"),
    ("We opened our second plant in Pune and the team is now 120 people.", "en"),
    ("TechFab ne Ahmedabad mein naya unit shuru kiya hai aur 45 logon ko job mili hai.", "hi-Latn"),
    ("எங்கள் இரண்டாவது ஆலை", "ta"), ("আমাদের নতুন গুদাম", "bn"), ("ہم نے نیا کارخانہ کھولا ہے", "ur"),
    ("私たちは東京に新しい工場を開設しました。", "ja"),
    ("우리는 서울에 두 번째 공장을 열었습니다.", "ko"),
    ("我们在上海开设了第二家工厂。", "zh"),
    ("افتتحنا مصنعنا الثاني في الرياض ويعمل فيه 120 موظفا.", "ar"),
])
def test_detect_names_the_language(text, code):
    assert detect(text).code == code


def test_detect_does_not_guess_what_it_cannot_tell():
    assert detect("Nous avons ouvert une usine") is None          # Latin, but not English
    assert detect("On a ouvert une deuxième usine à Lyon avec 120 personnes.") is None
    assert detect("GreenPack hat in Berlin ein zweites Werk eröffnet.") is None
    assert detect("We hebben een tweede fabriek in Utrecht geopend.") is None
    assert detect("Vi har åbnet en ny fabrik for emballage.") is None
    assert detect("Abbiamo aperto il secondo stabilimento in Italia.") is None
    assert detect("Ons het 'n tweede aanleg in Kaapstad geopen.") is None
    assert detect("نحن فتحنا مصنعا جديدا") is None                  # Arabic, not Urdu
    assert detect("Наш новый завод") is None
    assert detect("") is None


def test_prompt_names():
    assert LANGUAGES["ta"].prompt_name == "Tamil, written in Tamil script"
    assert LANGUAGES["en"].prompt_name == "English"
    assert LANGUAGES["es"].prompt_name == "Spanish"
    assert LANGUAGES["ja"].prompt_name == "Japanese, written in kanji and kana"
    assert LANGUAGES["ko"].prompt_name == "Korean, written in Hangul script"
    assert LANGUAGES["zh"].prompt_name == "Chinese, written in Han script"
    assert LANGUAGES["ar"].prompt_name == "Arabic, written in Arabic script"
    assert "Latin letters" in LANGUAGES["hi-Latn"].prompt_name
    assert describe(None, "cyrillic") == "the article's own language, written in Cyrillic script"


def test_figures_in_any_digit_system_match():
    assert numbers("২৬ কোটি, ১৮%") == {"26", "18"}
    assert numbers("12,000 روپے") == numbers("۱۲٬۰۰۰ روپے") == numbers("١٢٬٠٠٠") == {"12000"}
    assert numbers("3.2 லட்சம்") == {"3.2"}
    assert numbers_not_in_source("আয় ২৬ কোটি টাকা", "revenue of 26 crore") == []


# -- the summarizer ----------------------------------------------------------------------------

def test_a_tamil_bite_in_english_is_rewritten_in_tamil():
    english = answer("New plant", "We opened a plant in Coimbatore in 2016 with 6 looms.")
    tamil = answer("புதிய ஆலை", "2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் தொடங்கினோம்.")
    s, client = make([english, tamil])
    events = []
    r = s.summarize(Article(title="", body=TAMIL, format="brief"), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    assert "Tamil, written in Tamil script" in client.calls[1][-1]["content"]
    assert r.Script == "tamil" and r.Language == "ta"
    assert not any(w["Code"] == "script_mismatch" for w in r.Warnings)


def test_hashtags_come_from_the_key_terms_when_the_model_translated_them_all():
    bengali = ("দার্জিলিং চা এখন সরাসরি ইউরোপে যায়। আমরা শিলিগুড়িতে ৪২০ টন চা প্যাক করি এবং রপ্তানি করি। ") * 12
    s, _ = make([json.dumps({"headline": "দার্জিলিং চা", "summary": "দার্জিলিং চা এখন সরাসরি ইউরোপে যায়।",
                             "key_terms": ["দার্জিলিং", "ইউরোপ", "রপ্তানি", "Mars"],
                             "hashtags": ["#DargilingChai", "#ExportBusiness"]})])
    r = s.summarize(Article(title="", body=bengali, format="brief"))
    assert r.KeyTerms == ["দার্জিলিং", "ইউরোপ", "রপ্তানি"]
    assert r.Hashtags == ["#দার্জিলিং", "#ইউরোপ", "#রপ্তানি"]


def test_the_system_prompt_asks_for_the_articles_own_language():
    s, client = make([answer("नया प्लांट", "GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला। "
                                           "इसमें 120 लोग काम करते हैं और रोज़ 4.5 टन पैकेजिंग बनती है।")])
    r = s.summarize(Article(title="", body=HINDI, format="brief"))
    assert "Write in the SAME language and script as the article, never translate" in client.calls[0][0]["content"]
    assert r.Language == "hi" and r.Script == "devanagari" and r.Attempts == 1


def test_a_short_article_reports_its_language():
    s, _ = make([json.dumps({"key_terms": ["इंदौर"], "hashtags": ["#इंदौर"]})])
    r = s.summarize(Article(title="भर्ती", body="हमने इंदौर में नई यूनिट शुरू की है। आवेदन 30 नवंबर तक करें।", format="brief"))
    assert r.Source == "original" and r.Language == "hi"


def test_an_english_headline_on_a_hindi_bite_is_retried():
    first = answer("GreenPack opens second Pune plant", "GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला।")
    fixed = answer("पुणे में GreenPack का दूसरा प्लांट", "GreenPack ने मार्च 2026 में पुणे में दूसरा प्लांट खोला।")
    s, _ = make([first, fixed])
    events = []
    r = s.summarize(Article(title="", body=HINDI, format="brief"), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    assert r.Headline.startswith("पुणे") and not any(w["Code"] == "script_mismatch" for w in r.Warnings)


def test_repeated_points_are_dropped():
    from app.formats import get_format
    same = "২০২৪ সালে জার্মানি ও নেদারল্যান্ডসের ক্রেতাদের সাথে সরাসরি চুক্তি স্বাক্ষর করা হয়েছে।"
    text = get_format("highlights").compose(
        {"points": ["প্রথম কথা: চায়ের দাম ১৮% বেড়েছে।", same, same, same + " ", "নতুন গুদামে ৪০টি চাকরি হবে।"]},
        lambda t: t.strip())
    assert text.count(same) == 1 and text.count("\n") == 2


def _points(*points):
    return json.dumps({"headline": "தறி ஆலை", "points": list(points)})


LOOP = _points(*["2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் நிறுவனத்தைத் தொடங்கினோம்."] * 6)
GOOD = _points("2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் நிறுவனத்தைத் தொடங்கினோம்.",
               "இன்று எங்களிடம் 210 பணியாளர்கள் உள்ளனர்.",
               "மாதம் 3.2 லட்சம் மீட்டர் துணியை உற்பத்தி செய்கிறோம்.")


def test_looping_points_get_a_fresh_attempt_with_a_presence_penalty():
    s, client = make([LOOP, GOOD])
    s.settings.retries.lengthen = 0
    events = []
    r = s.summarize(Article(title="", body=TAMIL, format="highlights"), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "repeated_points"}) in events
    assert client.presence_penalties == [None, 1.5]
    assert client.calls[1] == client.calls[0]          # from the article again, not a follow-up turn
    assert r.Summary.count("•") == 3


def test_a_loop_retry_that_is_no_longer_is_not_kept():
    s, client = make([GOOD, LOOP])
    s.settings.retries.lengthen = 0
    r = s.summarize(Article(title="", body=TAMIL, format="highlights"))
    assert r.Attempts == 1 and client.presence_penalties == [None]   # 3 distinct points: no loop
    s, client = make([_points(*["2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் தொடங்கினோம்."] * 3,
                              "இன்று 210 பணியாளர்கள் உள்ளனர்."), LOOP])
    s.settings.retries.lengthen = 0
    r = s.summarize(Article(title="", body=TAMIL, format="highlights"))
    assert r.Attempts == 2 and r.Summary.count("•") == 2       # the first answer (minus repeats) stays


# -- Hinglish -> English (same script, so the script check cannot see it) ---------------------

HINGLISH = ("Dosto, humari company TechFab Solutions ne Ahmedabad mein naya CNC unit start kar diya hai. "
            "Is unit mein 18 CNC machines hain aur 45 logon ko direct job mili hai. FY26 mein humara "
            "turnover 22 crore cross kar gaya. ") * 6
# What qwen3.5:2b wrote for the Hinglish sample, and what a Hinglish Bite looks like.
ENGLISH_BITE = ("TechFab Solutions launched a new CNC machining unit in Ahmedabad with 18 machines and 45 "
                "direct jobs. With 6 OEM clients, FY26 turnover crossed 22 crore.")
HINGLISH_BITE = ("TechFab Solutions ne Ahmedabad mein naya CNC machining unit shuru kiya jisme 18 CNC machines "
                 "aur 45 logon ko direct job mili hai. FY26 mein company ne 22 crore turnover cross kiya.")


def test_reads_as_english():
    assert reads_as_english(ENGLISH_BITE)
    assert not reads_as_english(HINGLISH_BITE)
    # English business words in a Hinglish sentence are normal Hinglish.
    assert not reads_as_english("Is quarter mein humara revenue and profit dono badhe, aur team 120 ki hai.")
    assert not reads_as_english("TechFab opens CNC unit in Ahmedabad")       # too little to tell


def test_a_hinglish_bite_in_english_is_rewritten_in_hinglish():
    s, client = make([answer("TechFab opens a new CNC unit", ENGLISH_BITE),
                      answer("TechFab ka naya CNC unit", HINGLISH_BITE)])
    events = []
    r = s.summarize(Article(title="", body=HINGLISH, format="brief"), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    # A fresh attempt from the article, not a follow-up: the English answer is not in it, and the
    # original request carries a reminder of the article's language.
    first, second = client.calls
    assert len(second) == len(first) and all(m["role"] != "assistant" for m in second)
    assert second[-1]["content"].startswith(first[-1]["content"])
    assert "Hinglish (Hindi written in Latin letters" in second[-1]["content"]
    assert ENGLISH_BITE not in json.dumps(second, ensure_ascii=False)
    assert r.Summary == HINGLISH_BITE and r.Language == "hi-Latn"
    assert not any(w["Code"] in ("script_mismatch", "language_mismatch") for w in r.Warnings)


def test_a_hinglish_bite_still_in_english_is_flagged():
    s, _ = make([answer("TechFab unit", ENGLISH_BITE), answer("TechFab unit", ENGLISH_BITE)])
    r = s.summarize(Article(title="", body=HINGLISH, format="brief"))
    assert r.Attempts == 2
    assert {"Code": "language_mismatch", "Values": ["hi-Latn", "en"]} in r.Warnings


def test_an_english_article_in_english_is_not_retried():
    english = ("We opened our second plant in Pune and the team is now 120 people. The plant makes "
               "4.5 tonnes of packaging a day for the food industry. ") * 6
    s, _ = make([answer("Second Pune plant", ENGLISH_BITE)])
    r = s.summarize(Article(title="", body=english, format="brief"))
    assert r.Attempts == 1 and r.Language == "en"
    assert not any(w["Code"] == "language_mismatch" for w in r.Warnings)


def test_a_script_mismatch_starts_again_from_the_article():
    english = answer("New plant", "We opened a plant in Coimbatore in 2016 with 6 looms.")
    tamil = answer("புதிய ஆலை", "2016-ல் கோயம்புத்தூரில் 6 தறிகளுடன் தொடங்கினோம்.")
    s, client = make([english, tamil])
    s.summarize(Article(title="", body=TAMIL, format="brief"))
    # Not a follow-up: the model would repeat the English it can see. The original request,
    # with the reminder of the article's language added to it.
    assert [m["role"] for m in client.calls[1]] == ["system", "user"]
    assert client.calls[1][1]["content"].startswith(client.calls[0][1]["content"])
    assert "IMPORTANT: this article is in Tamil" in client.calls[1][1]["content"]


# -- a Hindi article full of English terms -----------------------------------------------------

HINDI_TECH = ("वैश्विक टेक्नोलॉजी की दुनिया अब Generative AI से आगे बढ़कर Agentic AI के दौर में पहुँच गई है। "
              "अब Autonomous Agents खुद काम पूरा करते हैं और Enterprise Databases से डेटा निकालते हैं। "
              "भारत ने IndiaAI Mission के तहत 18,000 से ज़्यादा GPU जुटाए हैं। Custom ASIC चिप्स "
              "40 प्रतिशत कम बिजली खर्च करती हैं। ") * 10


def test_hindi_with_english_terms_is_hindi_not_mixed():
    from app.textlen import written_in
    assert script_of(HINDI_TECH) == "mixed"            # what is reported for the text
    assert written_in(HINDI_TECH) == "devanagari"      # what its language is written in
    assert detect(HINDI_TECH).code == "hi"
    assert written_in("Agentic AI: Autonomous Agents now run workflows") == "latin"
    assert written_in("Generative AI से आगे बढ़कर Agentic AI के दौर में") == "devanagari"


def make_with_fallback(answers):
    s, client = make(answers)
    s.settings.retries.translate_fallback = 1
    return s, client


ENGLISH_BITE = answer("AI agents now run workflows",
                      "Generative AI has moved on to Agentic AI: autonomous agents pull data from enterprise "
                      "databases. India has pooled over 18,000 GPUs under the IndiaAI Mission.")


def test_an_english_bite_of_a_hindi_article_is_retried_then_translated():
    hindi = json.dumps({"headline": "AI एजेंट अब खुद काम करते हैं",
                        "summary": "Generative AI अब Agentic AI बन गया है: Autonomous Agents Enterprise Databases "
                                   "से डेटा निकालते हैं। भारत ने IndiaAI Mission के तहत 18,000 से ज़्यादा GPU जुटाए हैं।"})
    s, client = make_with_fallback([ENGLISH_BITE, ENGLISH_BITE, hindi])
    events = []
    r = s.summarize(Article(title="", body=HINDI_TECH, format="brief"), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    assert ("reset", {"Attempt": 3, "Reason": "translating"}) in events
    assert "Translate this Bite into Hindi" in client.calls[2][1]["content"]
    assert r.Headline == "AI एजेंट अब खुद काम करते हैं" and r.Summary.startswith("Generative AI अब")
    assert r.Language == "hi" and r.Attempts == 3
    assert not [w for w in r.Warnings if w["Code"] in ("script_mismatch", "language_mismatch")]


def test_only_an_english_headline_is_translated_and_the_summary_kept():
    summary = ("Generative AI अब Agentic AI बन गया है: Autonomous Agents Enterprise Databases से डेटा "
               "निकालते हैं। भारत ने IndiaAI Mission के तहत 18,000 से ज़्यादा GPU जुटाए हैं।")
    mixed = answer("AI agents now run workflows", summary)
    s, client = make_with_fallback([mixed, mixed, answer("AI एजेंट अब काम चलाते हैं", "AI एजेंट अब काम चलाते हैं")])
    r = s.summarize(Article(title="", body=HINDI_TECH, format="brief"))
    assert r.Headline == "AI एजेंट अब काम चलाते हैं" and r.Summary == summary
    assert '"summary": "AI agents now run workflows"' in client.calls[2][1]["content"]   # the headline only


def test_without_the_fallback_a_bite_still_in_english_is_flagged():
    s, _ = make([ENGLISH_BITE, ENGLISH_BITE])
    r = s.summarize(Article(title="", body=HINDI_TECH, format="brief"))
    assert r.Summary.startswith("Generative AI has moved on")
    assert {"Code": "script_mismatch", "Values": ["devanagari", "latin"]} in r.Warnings


def test_the_fallback_translates_the_hashtags_too():
    english = json.dumps({"headline": "AI agents now run workflows",
                          "summary": "Generative AI has moved on to Agentic AI: autonomous agents pull data from "
                                     "enterprise databases. India has pooled over 18,000 GPUs.",
                          "key_terms": ["autonomous agents"], "hashtags": ["#AutonomousAgents", "#SovereignAI"]})
    hindi = json.dumps({"headline": "AI एजेंट अब खुद काम करते हैं",
                        "summary": "Generative AI अब Agentic AI बन गया है। भारत ने 18,000 से ज़्यादा GPU जुटाए हैं।",
                        "hashtags": ["#स्वायत्तएजेंट", "#संप्रभुएआई"]})
    s, client = make_with_fallback([english, english, hindi])
    r = s.summarize(Article(title="", body=HINDI_TECH, format="brief"))
    assert '"#AutonomousAgents"' in client.calls[2][1]["content"]      # sent with the Bite
    # "#AutonomousAgents" is in the article as written; "#SovereignAI" is not, its translation is.
    assert r.Hashtags[:3] == ["#AutonomousAgents", "#स्वायत्तएजेंट", "#संप्रभुएआई"]
