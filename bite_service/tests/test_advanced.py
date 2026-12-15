"""Advanced Bite: facts first, the Bite built on them, one retry when figures are missing or wrong."""
import json

from app import create_app
from app.config import Settings
from app.facts import check
from app.formats import FORMATS
from app.llm import ScriptedClient
from app.summarizer import Article, Summarizer

BODY = ("Pune Pumps signed a six-month pilot with two Maharashtra suppliers in April 2026. "
        "Median procurement lead time rose from 9 to 14 days in the second quarter. "
        "The pilot targets 10 days and covers 3,400 stainless steel impellers. "
        "Supplier coordination matters for every manufacturer, and the industry keeps "
        "talking about resilience and long-term partnerships. ") * 12

FACTS = ["pilot of six months with two Maharashtra suppliers, April 2026",
         "lead time rose from 9 to 14 days",
         "target of 10 days",
         "3,400 stainless steel impellers"]

THEORY = ("Pune Pumps is working with suppliers to improve coordination, a topic the whole "
          "industry discusses as it looks for resilience and long-term partnerships.")
FACTUAL = ("Pune Pumps started a six-month pilot with two Maharashtra suppliers in April 2026. "
           "Lead time rose from 9 to 14 days; the pilot targets 10 days across 3,400 impellers.")


def answer(summary, facts=FACTS, headline="Pune Pumps starts supplier pilot"):
    return json.dumps({"facts": facts, "headline": headline, "summary": summary,
                       "key_terms": ["Pune Pumps"], "hashtags": ["#PunePumps"]})


def make(answers, **retries):
    settings = Settings()
    for k, v in retries.items():
        setattr(settings.retries, k, v)
    client = ScriptedClient(answers)
    return Summarizer(settings, client), client


def advanced(fmt="brief", body=BODY):
    return Article(title="", body=body, format=fmt, advanced=True)


# -- the checks ---------------------------------------------------------------------------

def test_facts_with_an_invented_figure_are_dropped_and_use_is_marked():
    facts = check(["lead time rose from 9 to 14 days", "lead time fell to 7 days",
                   "Maharashtra suppliers", "quantum blockchain synergy"],
                  BODY, "Lead time rose from 9 to 14 days.")
    assert [(f.text, f.used) for f in facts] == [("lead time rose from 9 to 14 days", True),
                                                 ("Maharashtra suppliers", False)]


def test_figures_match_across_grouping_and_devanagari_digits():
    facts = check(["३,४०० impellers"], "It covers 3400 impellers.", "३४०० impellers")
    assert facts[0].used


# -- the request --------------------------------------------------------------------------

def test_advanced_asks_for_facts_first_with_more_input_and_output():
    s, client = make([answer(FACTUAL)])
    events = []
    r = s.summarize(advanced(), on_event=lambda k, d: events.append((k, d)))
    schema = client.schemas[0]
    assert list(schema["properties"])[:2] == ["facts", "headline"]
    user = client.calls[0][1]["content"]
    assert "Format: one paragraph." in user and "ADVANCED Bite" in user
    assert user.index("Format: one paragraph.") < user.index("ADVANCED Bite")
    assert client.max_tokens[0] == s.settings.llm.max_tokens + s.settings.advanced.extra_output_tokens
    # More of the article than a normal Bite gets.
    plain, _ = make([json.dumps({"headline": "H", "summary": FACTUAL, "key_terms": ["Pune"],
                                 "hashtags": ["#Pune"]})])
    plain.summarize(Article(title="Pune Pumps pilot", body=BODY, format="brief"))
    assert len(user) > len(plain.client.calls[0][1]["content"]) + 500
    assert plain.client.schemas[0]["properties"].keys().isdisjoint({"facts"})
    # The facts stream as events before the headline starts.
    kinds = [k for k, _ in events]
    assert [d["Text"] for k, d in events if k == "fact"] == FACTS
    assert kinds.index("headline") > max(i for i, k in enumerate(kinds) if k == "fact")
    assert r.Advanced and r.Attempts == 1
    assert [f["Used"] for f in r.Facts] == [True, True, True, True]
    assert not any(w["Code"] == "facts_left_out" for w in r.Warnings)


def test_a_theoretical_bite_is_retried_with_the_facts_it_left_out():
    s, client = make([answer(THEORY), answer(FACTUAL)])
    events = []
    r = s.summarize(advanced(), on_event=lambda k, d: events.append((k, d)))
    assert ("reset", {"Attempt": 2, "Reason": "missing_facts"}) in events
    fix = client.calls[1][-1]["content"]
    assert "3,400 stainless steel impellers" in fix and "lead time rose from 9 to 14 days" in fix
    assert client.calls[1][-2] == {"role": "assistant", "content": answer(THEORY)}
    assert r.Summary == FACTUAL and r.Attempts == 2


def test_a_retry_that_is_no_better_keeps_the_first_answer():
    first = "Pune Pumps saw lead time rise from 9 to 14 days, and works with suppliers on it."
    s, _ = make([answer(first), answer(THEORY)])
    r = s.summarize(advanced())
    assert r.Summary == first and r.Attempts == 2
    left_out = next(w for w in r.Warnings if w["Code"] == "facts_left_out")["Values"]
    assert "3,400 stainless steel impellers" in left_out


def test_a_retry_that_is_no_better_still_lets_the_first_answer_be_expanded():
    first = "Pune Pumps saw lead time rise from 9 to 14 days."
    longer = FACTUAL + " " + FACTUAL.replace("Pune Pumps started", "The company began")
    s, client = make([answer(first), answer(THEORY), answer(longer)], lengthen=1)
    events = []
    r = s.summarize(advanced(), on_event=lambda k, d: events.append((k, d)))
    assert [d["Reason"] for k, d in events if k == "reset"] == ["missing_facts", "too_short"]
    # The "expand it" turn follows the FIRST answer, not the failed fact retry.
    assert client.calls[2][-2] == {"role": "assistant", "content": answer(first)}
    assert len(client.calls[2]) == 4
    assert r.Summary == longer and r.Attempts == 3


def test_a_plain_fact_that_is_a_whole_sentence_is_dropped():
    facts = check(["Over the past year our procurement lead time has been a constant problem for the team",
                   "Maharashtra suppliers"], BODY + " procurement lead time problem", "")
    assert [f.text for f in facts] == ["Maharashtra suppliers"]


def test_facts_the_author_asks_for_are_required_and_checked():
    asked = ["3,400 stainless steel impellers", "a 99% cost cut"]   # the second is not in the article
    with_it = FACTUAL
    without = FACTUAL.replace(" across 3,400 impellers", "")
    s, client = make([answer(without), answer(with_it)])
    a = Article(title="Pune Pumps pilot", body=BODY, include_facts=tuple(asked), format="brief")   # implies Advanced
    events = []
    r = s.summarize(a, on_event=lambda k, d: events.append((k, d)))
    user = client.calls[0][1]["content"]
    assert "ADVANCED Bite" in user and "- 3,400 stainless steel impellers" in user
    assert "99%" not in user                      # not in the article: never sent to the model
    # The first answer left the asked fact out: retried, naming it.
    assert ("reset", {"Attempt": 2, "Reason": "missing_facts"}) in events
    assert "3,400 stainless steel impellers" in client.calls[1][-1]["content"]
    assert r.Summary == with_it and r.Advanced
    assert r.Facts[0] == {"Text": "3,400 stainless steel impellers", "Used": True, "Asked": True}
    assert not any(f["Asked"] for f in r.Facts[1:])


def test_a_bulleted_bite_gets_a_still_missing_asked_fact_as_its_own_point():
    points = ["Six-month pilot with two Maharashtra suppliers from April 2026.",
              "Lead time rose from 9 to 14 days; the target is 10 days."]
    reply = json.dumps({"facts": FACTS, "headline": "Pilot", "points": points,
                        "takeaway": "A trial worth watching.",
                        "key_terms": ["Pune"], "hashtags": ["#Pune"]})
    s, _ = make([reply, reply])           # the retry leaves it out too
    a = Article(title="Pune Pumps pilot", body=BODY, format="highlights_takeaway",
                include_facts=("3,400 stainless steel impellers",))
    r = s.summarize(a)
    assert r.Summary.split("\n")[-2:] == ["• 3,400 stainless steel impellers.", "A trial worth watching."]
    assert r.Facts[0] == {"Text": "3,400 stainless steel impellers", "Used": True, "Asked": True}


def test_api_takes_include_facts_as_its_own_job():
    app, c = make_app([answer(FACTUAL), answer(FACTUAL)])
    try:
        bad = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "IncludeFacts": "14 days"})
        assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "IncludeFacts"
        a = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "ContentId": "8", "Advanced": True}).get_json()["Data"]
        b = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "ContentId": "8",
                                          "IncludeFacts": ["target of 10 days"]}).get_json()["Data"]
        assert a["JobId"] != b["JobId"] and b["Advanced"] is True
        assert b["IncludeFacts"] == ["target of 10 days"]
    finally:
        app.extensions["bite"].queue.stop()


def test_a_number_not_in_the_article_is_sent_back_to_fix():
    wrong = FACTUAL.replace("14 days", "15 days")
    s, client = make([answer(wrong), answer(FACTUAL)])
    r = s.summarize(advanced())
    assert "These numbers are not in the article: 15" in client.calls[1][-1]["content"]
    assert r.Summary == FACTUAL
    assert not any(w["Code"] == "number_not_in_source" for w in r.Warnings)


def test_advanced_works_with_bullet_formats():
    points = ["Six-month pilot with two Maharashtra suppliers from April 2026.",
              "Lead time rose from 9 to 14 days.", "Target is 10 days for 3,400 impellers."]
    s, client = make([json.dumps({"facts": FACTS, "headline": "Pilot", "points": points,
                                  "key_terms": ["Pune"], "hashtags": ["#Pune"]})])
    r = s.summarize(advanced("highlights"))
    assert list(client.schemas[0]["properties"])[:3] == ["facts", "headline", "points"]
    assert r.Summary.count("•") == 3 and r.Format == "highlights" and r.Advanced


def test_no_facts_retry_when_turned_off():
    s, client = make([answer(THEORY)], facts=0)
    r = s.summarize(advanced())
    assert r.Attempts == 1 and len(client.calls) == 1
    assert any(w["Code"] == "facts_left_out" for w in r.Warnings)


def test_a_short_article_is_still_its_own_bite():
    short = "Pune Pumps cut lead time from 14 to 10 days with two suppliers."
    s, client = make([json.dumps({"key_terms": ["Pune Pumps"], "hashtags": ["#PunePumps"]})])
    r = s.summarize(advanced(body=short))
    assert r.Source == "original" and r.Summary == short and r.Advanced


def test_schema_without_advanced_is_unchanged():
    assert "facts" not in FORMATS["brief"].schema()["properties"]
    assert list(FORMATS["brief"].schema(advanced=True)["properties"])[0] == "facts"


# -- the API ------------------------------------------------------------------------------

def make_app(answers):
    settings = Settings()
    settings.demo_page = True     # /v1/bite/settings is the demo's admin endpoint
    app = create_app(settings, ScriptedClient(list(answers)))
    return app, app.test_client()


def test_api_takes_advanced_and_keeps_it_a_separate_job():
    app, c = make_app([answer(FACTUAL)])
    try:
        bad = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "Advanced": "yes"})
        assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "Advanced"
        a = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "ContentId": "7", "Advanced": True}).get_json()["Data"]
        b = c.post("/v1/bite/summary", json={"Format": "brief", "Body": BODY, "ContentId": "7"}).get_json()["Data"]
        assert a["JobId"] != b["JobId"] and a["Advanced"] is True and b["Advanced"] is False
        s = c.get("/v1/bite/settings").get_json()["Data"]
        assert s["advanced"]["label"] == "Advanced Bite" and s["advanced"]["min_figures"] == 5
    finally:
        app.extensions["bite"].queue.stop()
