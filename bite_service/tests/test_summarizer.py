import json

import pytest

from app.config import Limits, Settings
from app.llm import LlmError, ScriptedClient
from app.summarizer import Article, Summarizer, SummaryFailed, numbers_not_in_source
from app.textlen import length

LONG_BODY = ("GreenPack Industries opened its second plant in Pune in March 2026. "
             "The plant employs 120 people and produces 4.5 tonnes of compostable packaging a day. "
             "Founder Asha Rao said demand from FMCG brands doubled last year. ") * 30 + \
    "Visit our stall at PackExpo Mumbai to see samples."


def answer(headline, summary):
    return json.dumps({"headline": headline, "summary": summary})


def make(answers, **limits):
    settings = Settings()
    if limits:
        settings.limits = Limits(**{**Settings().limits.__dict__, **limits})
    client = ScriptedClient(answers)
    return Summarizer(settings, client), client


def article(body=LONG_BODY, title="GreenPack opens second plant"):
    return Article(title=title, body=body)


def test_happy_path_streams_and_returns_a_valid_bite():
    s, client = make([answer("\U0001F331 GreenPack doubles down in Pune",
                             "We opened our second plant in Pune in March 2026, with 120 people "
                             "making 4.5 tonnes of compostable packaging a day.")])
    events = []
    r = s.summarize(article(), on_event=lambda k, d: events.append((k, d)))
    assert r.Source == "model" and r.Attempts == 1 and r.Cut == "none"
    assert r.CharCount == length(r.Summary) <= 750
    assert r.Warnings == [{"Code": "input_truncated", "Values": []}]
    streamed = "".join(d["Delta"] for k, d in events if k == "summary")
    assert streamed == r.Summary
    assert "".join(d["Delta"] for k, d in events if k == "headline") == r.Headline
    # The system prompt carries the configured numbers, and the article is delimited.
    system, user = client.calls[0][0]["content"], client.calls[0][1]["content"]
    # A range, not a bare "at most" (small models undershoot that), in characters and words.
    assert "550 to 700 characters" in system and "words" in system and "80" in system
    # The format instruction comes AFTER the article, so system + article stay a cached prefix.
    assert user.startswith("<article>") and "</article>\n\nFormat: one paragraph." in user
    assert r.Format == "brief"


def test_too_long_is_retried_once_with_the_real_count():
    long_summary = "Plant news. " * 80  # 960 chars
    s, client = make([answer("H", long_summary), answer("H", "Short and sweet.")])
    events = []
    r = s.summarize(article(), on_event=lambda k, d: events.append((k, d)))
    assert r.Attempts == 2 and r.Summary == "Short and sweet."
    assert ("reset", {"Attempt": 2, "Reason": "too_long"}) in events
    retry = client.calls[1]
    assert retry[-2]["role"] == "assistant"
    assert str(length(long_summary.strip())) in retry[-1]["content"]


def test_still_too_long_after_retry_is_cut_at_a_sentence():
    long_summary = "The plant employs 120 people in Pune. " * 30  # ~1,100 chars
    s, _ = make([answer("H", long_summary), answer("H", long_summary)])
    r = s.summarize(article())
    assert r.Attempts == 2
    assert r.CharCount <= 750 and r.Cut == "sentence" and r.Summary.endswith(".")
    assert {"Code": "summary_cut", "Values": ["sentence"]} in r.Warnings


def test_never_returns_over_limit_for_hindi_or_emoji():
    hindi = "हमने पुणे में नया " \
            "प्लांट शुरू किया। " * 60
    s, _ = make([answer("\U0001F680" * 5 + " नया", hindi)] * 2)
    r = s.summarize(article())
    assert length(r.Summary) <= 750 and length(r.Headline) <= 80
    assert r.Headline.count("\U0001F680") == 1


def test_headline_over_80_is_cut_at_a_word():
    s, _ = make([answer("word " * 40, "Fine summary.")])
    r = s.summarize(article())
    assert length(r.Headline) <= 80 and r.Headline.endswith("…")


def test_invalid_output_is_retried_then_fails():
    s, _ = make(["not json", "still not json"])
    with pytest.raises(SummaryFailed) as e:
        s.summarize(article())
    assert e.value.code == "invalid_output"


def test_invalid_output_then_good_output_succeeds():
    s, _ = make(["{oops", answer("H", "Good.")])
    r = s.summarize(article())
    assert r.Summary == "Good." and r.Attempts == 2


def test_empty_summary_fails():
    s, _ = make([answer("H", "  "), answer("H", "")])
    with pytest.raises(SummaryFailed) as e:
        s.summarize(article())
    assert e.value.code == "empty_summary"


def test_model_server_down_propagates_llm_error():
    s, _ = make([LlmError("unavailable", "down")])
    with pytest.raises(LlmError) as e:
        s.summarize(article())
    assert e.value.code == "unavailable"


def test_short_article_is_used_as_is_even_with_the_model_down():
    s, client = make([])   # the key-terms call fails: the Bite still goes out
    r = s.summarize(article(body="<p>We hired 12 engineers in Indore this quarter. #hiring</p>"))
    assert r.Source == "original" and r.Attempts == 0
    assert r.Summary == "We hired 12 engineers in Indore this quarter. #hiring"
    assert r.Headline == "GreenPack opens second plant"
    assert r.Hashtags == ["#hiring"] and r.KeyTerms == []   # the author's own tag
    assert len(client.calls) == 1


def test_short_article_gets_key_terms_and_hashtags_from_the_model():
    s, client = make([json.dumps({"key_terms": ["engineers", "Indore", "Mars"],
                                  "hashtags": ["#Indore", "#EngineeringJobs", "#SpaceTravel"]})])
    events = []
    r = s.summarize(article(body="<p>We hired 12 engineers in Indore this quarter.</p>"),
                    on_event=lambda k, d: events.append((k, d)))
    assert r.Source == "original" and r.Summary == "We hired 12 engineers in Indore this quarter."
    assert r.KeyTerms == ["engineers", "Indore"]               # "Mars" is not in the article
    assert r.Hashtags == ["#Indore", "#EngineeringJobs"]       # nor is anything in #SpaceTravel
    assert r.Attempts == 1 and r.PromptVersion == s.prompts.version
    assert ("summary", {"Delta": r.Summary}) in events
    # Same system prompt and article as a summary job; only the instruction after it differs.
    assert client.calls[0][0]["content"] == s.system_prompt()
    assert "do not summarize it" in client.calls[0][1]["content"]


def test_short_article_without_title_uses_body_for_headline():
    s, _ = make([])
    r = s.summarize(article(body="word " * 30, title=""))
    assert r.Source == "original" and length(r.Headline) <= 80


def test_empty_article_is_refused():
    s, _ = make([])
    with pytest.raises(SummaryFailed) as e:
        s.summarize(article(body="<p> </p>"))
    assert e.value.code == "empty_article"


def test_invented_number_is_flagged():
    s, _ = make([answer("H", "The plant employs 150 people and makes 4.5 tonnes a day.")])
    r = s.summarize(article())
    assert {"Code": "number_not_in_source", "Values": ["150"]} in r.Warnings


def test_script_mismatch_is_flagged():
    hindi_body = ("हमने पुणे में "
                  "नया प्लांट शुरू "
                  "किया। ") * 80
    s, _ = make([answer("H", "We opened a new plant in Pune.")])
    r = s.summarize(article(body=hindi_body))
    assert {"Code": "script_mismatch", "Values": ["devanagari", "latin"]} in r.Warnings


def test_a_bite_in_the_wrong_script_is_rewritten_in_the_articles_language():
    hindi = ("हमारी कंपनी ने मार्च 2026 में पुणे में दूसरा प्लांट खोला। इसमें 120 लोग काम करते हैं "
             "और रोज़ 4.5 टन पैकेजिंग बनती है। ") * 20
    english = answer("New plant", "We opened a second plant in Pune in March 2026 with 120 people.")
    fixed = answer("नया प्लांट", "हमने मार्च 2026 में पुणे में 120 लोगों के साथ दूसरा प्लांट खोला।")
    s, client = make([english, fixed])
    s.settings.retries.language = 1
    events = []
    r = s.summarize(Article(title="", body=hindi), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "wrong_language"}) in events
    assert "Hindi, written in Devanagari script" in client.calls[1][-1]["content"]
    assert r.Script == "devanagari" and r.Summary.startswith("हमने")
    assert not any(w["Code"] == "script_mismatch" for w in r.Warnings)
    # Still wrong after the retry: the first answer is kept, and flagged.
    s, _ = make([english, english])
    s.settings.retries.language = 1
    r = s.summarize(Article(title="", body=hindi))
    assert r.Attempts == 2 and any(w["Code"] == "script_mismatch" for w in r.Warnings)


def test_numbers_check_normalises_grouping_and_devanagari_digits():
    assert numbers_not_in_source("₹2,50,000 and १२० people", "250000 rupees, 120 staff") == []
    assert numbers_not_in_source("2.5 lakh", "2,50,000") == ["2.5"]


def test_answer_cut_off_by_token_cap_is_kept_to_its_last_sentence():
    # What qwen2.5 did with a Hindi article at max_tokens=450: JSON stops mid-summary.
    cut_off = ('{"headline": "इंदौर से 11 राज्यों तक", '
               '"summary": "हमने 2018 में इंदौर में '
               'यूनिट शुरू की। आज हम 11 '
               'राज्यों में हैं। '
               'हमारी बिक्री 14 करोड़ '
               'रुपये रही। हम '
               'आने वाले')
    s, client = make([(cut_off, "length")])
    r = s.summarize(article())
    assert len(client.calls) == 1                      # no pointless retry into the same cap
    assert r.Summary.endswith("।") and "आने वाले" not in r.Summary
    assert r.Headline.startswith("इंदौर")
    assert r.Cut == "sentence"
    assert {"Code": "model_stopped_early", "Values": []} in r.Warnings


def test_cut_off_before_any_summary_is_still_a_failure():
    s, _ = make([('{"headline": "Half a headl', "length"), ('{"headline": "H', "length")])
    with pytest.raises(SummaryFailed) as e:
        s.summarize(article())
    assert e.value.code == "invalid_output"


def test_spaces_do_not_count_towards_the_limit():
    # 740 visible characters plus 185 spaces: over 750 with spaces, within it without.
    summary = " ".join(["abcd"] * 185)
    assert length(summary) == 740 and len(summary) > 750
    s, client = make([answer("H", summary)])
    r = s.summarize(article())
    assert r.Summary == summary and r.Cut == "none" and r.Attempts == 1
    assert r.CharCount == 740 and r.CountRule == "word_chars"
