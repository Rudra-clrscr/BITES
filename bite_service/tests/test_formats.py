"""The four Bite formats: a paragraph (brief), bullet points (highlights), and the two mixed."""
import json

import pytest

from app.config import Settings
from app.formats import BULLET, DEFAULT_FORMAT, FORMATS, PARAGRAPH_FORMAT, get_format
from app.llm import ScriptedClient
from app.output import OutputError, StreamReader, parse, partial_fields
from app.summarizer import Article, Summarizer
from app.textlen import length

from tests.test_api import LONG, make_app, wait_done
from tests.test_summarizer import LONG_BODY

POINTS = ["We opened our second plant in Pune in March 2026.",
          "The plant employs 120 people.",
          "It makes 4.5 tonnes of compostable packaging a day.",
          "Demand from FMCG brands doubled last year."]


def answers_for(fmt_id):
    head = "GreenPack opens a second plant in Pune"
    return {
        "brief": {"headline": head, "summary": " ".join(POINTS)},
        "highlights": {"headline": head, "points": POINTS},
        "brief_highlights": {"headline": head, "intro": "GreenPack has opened a second plant in Pune.",
                             "points": POINTS[1:]},
        "highlights_takeaway": {"headline": head, "points": POINTS[:3],
                                "takeaway": "Visit our stall at PackExpo Mumbai to see samples."},
        "brief_highlights_takeaway": {"headline": head, "intro": "GreenPack has opened a second plant in Pune.",
                                      "points": POINTS[1:],
                                      "takeaway": "Visit our stall at PackExpo Mumbai to see samples."},
    }[fmt_id]


def summarize(fmt_id, *answers, events=None):
    client = ScriptedClient([json.dumps(a) if isinstance(a, dict) else a for a in answers])
    s = Summarizer(Settings(), client)
    on_event = (lambda k, d: events.append((k, d))) if events is not None else None
    r = s.summarize(Article(title="GreenPack opens second plant", body=LONG_BODY, format=fmt_id),
                    on_event=on_event)
    return r, client


def test_every_format_has_a_prompt_and_the_default_is_brief_highlights():
    prompts = Settings().prompts()
    assert DEFAULT_FORMAT == "brief_highlights" and PARAGRAPH_FORMAT == "brief"   # decided 2026-12-15
    assert set(FORMATS) == {"brief", "highlights", "brief_highlights", "highlights_takeaway",
                            "brief_highlights_takeaway"}
    for fmt in FORMATS.values():
        # Every JSON key the schema needs is named in that format's instruction.
        for key in fmt.schema()["required"]:
            assert f'"{key}"' in prompts.formats[fmt.id], (fmt.id, key)


@pytest.mark.parametrize("fmt_id", list(FORMATS))
def test_each_format_streams_exactly_its_final_text(fmt_id):
    events = []
    r, client = summarize(fmt_id, answers_for(fmt_id), events=events)
    assert r.Format == fmt_id and r.Source == "model" and r.Cut == "none"
    assert r.CharCount == length(r.Summary) <= 750
    streamed = "".join(d["Delta"] for k, d in events if k == "summary")
    assert streamed == r.Summary
    # The format's instruction follows the article in the user message.
    user = client.calls[0][1]["content"]
    assert user.index("</article>") < user.index(Settings().prompts().formats[fmt_id][:20])


def test_highlights_are_bullet_lines():
    r, _ = summarize("highlights", answers_for("highlights"))
    assert r.Summary.split("\n") == [f"{BULLET} {p}" for p in POINTS]
    # Line breaks are free, each bullet symbol counts as one character.
    assert r.CharCount == length(" ".join(POINTS)) + len(POINTS)


def test_mixed_formats_keep_their_order():
    r, _ = summarize("brief_highlights", answers_for("brief_highlights"))
    lines = r.Summary.split("\n")
    assert not lines[0].startswith(BULLET) and all(l.startswith(BULLET) for l in lines[1:])
    r, _ = summarize("highlights_takeaway", answers_for("highlights_takeaway"))
    lines = r.Summary.split("\n")
    assert all(l.startswith(BULLET) for l in lines[:-1]) and lines[-1].startswith("Visit our stall")


def test_points_are_cleaned_and_empty_ones_dropped():
    answer = {"headline": "H", "points": ["- **Bold** point one", "", "• #Packaging point two", "3. three"]}
    r, _ = summarize("highlights", answer)
    assert r.Summary == f"{BULLET} Bold point one\n{BULLET} Packaging point two\n{BULLET} three"


def test_one_emoji_for_the_whole_bite_not_one_per_point():
    answer = {"headline": "H", "points": ["\U0001F331 One", "\U0001F680 Two", "\U0001F4E6 Three"]}
    r, _ = summarize("highlights", answer)
    assert r.Summary.count("\U0001F331") == 1
    assert "\U0001F680" not in r.Summary and "\U0001F4E6" not in r.Summary


def test_too_long_bullets_lose_whole_points_from_the_end():
    # Five different long points (identical ones would be dropped as repeats).
    points = [f"{a} {b} " * 2 for a, b in [
        ("Our Pune plant ships compostable trays to FMCG brands across India every week by road,",
         "and buyers in Mumbai, Delhi and Bengaluru now order twice as much as they did in 2024."),
        ("Bagasse from two Satara sugar mills is bought on a three-year contract at a fixed price,",
         "which protects the margin after raw material costs rose by thirty per cent this year."),
        ("Sixty-four machine operators finished a six-week course with ITI Pune before the launch,",
         "forty per cent of them women, and twenty more start the next batch in January."),
        ("SIDBI lent nine crore rupees for the building and the presses, the rest came from profits,",
         "so the founders kept all of the equity and took no outside investor on board."),
        ("Samples for Kenya and the UAE leave next month after both buyers visited the stall at",
         "PackExpo, where the team also met three hotel chains looking for plastic-free cups."),
    ]]
    answer = {"headline": "H", "points": points}
    r, _ = summarize("highlights", answer, answer)  # the shorten retry is just as long
    assert r.Cut == "point" and r.CharCount <= 750
    assert all(l.startswith(BULLET) for l in r.Summary.split("\n"))
    assert {"Code": "summary_cut", "Values": ["point"]} in r.Warnings


LONG_POINTS = [f"{a} {b}" for a, b in [
    ("Bagasse from two Satara sugar mills is bought on a three-year contract at a fixed price,",
     "which protects the margin after raw material costs rose by thirty per cent this year."),
    ("Sixty-four machine operators finished a six-week course with ITI Pune before the launch,",
     "forty per cent of them women, and twenty more start the next batch in January."),
    ("SIDBI lent nine crore rupees for the building and the presses, the rest came from profits,",
     "so the founders kept all of the equity and took no outside investor on board."),
    ("Samples for Kenya and the UAE leave next month after both buyers visited the stall at",
     "PackExpo, where the team also met three hotel chains looking for plastic-free cups."),
    ("The Chakan plant runs two shifts and makes four and a half tonnes of packaging every day,",
     "most of it plates and bowls for food delivery kitchens across Pune and Mumbai."),
    ("Orders grew from two point one crore rupees in the last financial year to six point eight,",
     "after the ban on single-use plastic pushed caterers and cloud kitchens to switch suppliers."),
]]


def test_too_long_with_a_takeaway_loses_a_point_and_keeps_the_takeaway():
    # Seen on prod, 24 Dec: the takeaway is the last line, so trimming from the end cut it
    # off at a sentence and the author got only points.
    takeaway = "Meet us at PackExpo Mumbai, stall B-14."
    answer = {"headline": "H", "points": LONG_POINTS, "takeaway": takeaway}
    r, _ = summarize("highlights_takeaway", answer, answer)
    lines = r.Summary.split("\n")
    assert r.Cut == "point" and r.CharCount <= 750
    assert lines[-1] == takeaway
    assert lines[:-1] == [f"{BULLET} {p}" for p in LONG_POINTS[:len(lines) - 1]]


def test_too_long_with_an_intro_keeps_the_intro():
    intro = "GreenPack has opened a second plant in Pune."
    answer = {"headline": "H", "intro": intro, "points": LONG_POINTS}
    r, _ = summarize("brief_highlights", answer, answer)
    lines = r.Summary.split("\n")
    assert r.Cut == "point" and r.CharCount <= 750 and lines[0] == intro
    assert lines[1:] == [f"{BULLET} {p}" for p in LONG_POINTS[:len(lines) - 1]]


def test_cut_off_mid_point_drops_that_point():
    raw = json.dumps({"headline": "H", "points": POINTS[:3]})[:-2] + ', "Demand from FMCG br'
    r, _ = summarize("highlights", (raw, "length"))
    # Three finished points and a fourth the model was still writing: the fourth goes.
    assert r.Summary.split("\n") == [f"{BULLET} {p}" for p in POINTS[:3]]
    assert r.Cut == "point"
    assert {"Code": "model_stopped_early", "Values": []} in r.Warnings


def test_the_model_picks_how_many_points_from_3_to_6():
    schema = get_format("highlights").schema()["properties"]["points"]
    assert (schema["minItems"], schema["maxItems"]) == (3, 6)   # at most 6: decided 2026-12-24
    for fmt_id in ("brief_highlights", "highlights_takeaway"):
        assert get_format(fmt_id).schema()["properties"]["points"]["maxItems"] == 6
    for fmt_id in ("highlights", "brief_highlights", "highlights_takeaway"):
        assert "5 or 6 points" in Settings().prompts().formats[fmt_id]
        assert "never more than 6" in Settings().prompts().formats[fmt_id]
    six = [f"Point {i} about the Pune plant." for i in range(1, 7)]
    r, _ = summarize("highlights", {"headline": "H", "points": six})
    assert r.Summary.count(BULLET) == 6


@pytest.mark.parametrize("intro", ["", "   "])
def test_an_empty_intro_is_filled_with_the_first_point(intro):
    r, _ = summarize("brief_highlights", {"headline": "H", "intro": intro, "points": POINTS})
    lines = r.Summary.split("\n")
    assert lines[0] == POINTS[0]                        # a sentence first, never a bullet
    assert lines[1:] == [f"{BULLET} {p}" for p in POINTS[1:]]


def test_an_empty_takeaway_is_filled_with_the_last_point():
    r, _ = summarize("highlights_takeaway", {"headline": "H", "points": POINTS, "takeaway": ""})
    lines = r.Summary.split("\n")
    assert lines[:-1] == [f"{BULLET} {p}" for p in POINTS[:-1]]
    assert lines[-1] == POINTS[-1]


def test_an_empty_intro_keeps_a_lone_point_as_a_bullet():
    fmt = get_format("brief_highlights")
    assert fmt.compose({"intro": "", "points": ["Only point."]}, str.strip) == f"{BULLET} Only point."
    # The live preview (no cleaning) is never rearranged: it only grows.
    assert fmt.compose({"intro": "", "points": POINTS[:2]}) == "\n".join(["", *(f"{BULLET} {p}" for p in POINTS[:2])])


def lengthen_on(*answers):
    settings = Settings()
    settings.retries.lengthen = 1
    client = ScriptedClient([json.dumps(a) for a in answers])
    return Summarizer(settings, client), client


SHORT = {"headline": "H", "summary": "GreenPack opened a second plant in Pune."}
LONGER = {"headline": "H2", "summary": ("GreenPack Industries opened its second plant in Pune in March 2026. "
                                        "It employs 120 people and makes 4.5 tonnes of compostable "
                                        "packaging a day, as FMCG demand doubled last year. ") * 2}


def test_a_short_bite_of_a_long_article_is_expanded_once():
    s, client = lengthen_on(SHORT, LONGER)
    events = []
    r = s.summarize(Article(title="", body=LONG_BODY, format="brief"), on_event=lambda k, d: events.append((k, d)))
    assert r.Attempts == 2 and r.Headline == "H2" and r.CharCount > length(SHORT["summary"])
    assert ("reset", {"Attempt": 2, "Reason": "too_short"}) in events
    retry = client.calls[1]
    assert retry[-2]["role"] == "assistant" and "too short" in retry[-1]["content"]
    assert str(length(SHORT["summary"])) in retry[-1]["content"]


def test_an_expansion_that_is_not_longer_keeps_the_first_answer():
    s, _ = lengthen_on(SHORT, {"headline": "H2", "summary": "Pune plant."})
    r = s.summarize(Article(title="", body=LONG_BODY, format="brief"))
    assert r.Summary == SHORT["summary"] and r.Headline == "H"


def test_an_expansion_that_fails_keeps_the_first_answer():
    s, client = lengthen_on(SHORT)
    client.answers.append("not json at all")
    r = s.summarize(Article(title="", body=LONG_BODY, format="brief"))
    assert r.Summary == SHORT["summary"] and r.Attempts == 2


def test_a_bite_already_half_the_article_is_not_asked_to_expand():
    body = "GreenPack opened its second plant in Pune in March 2026 with 120 people. " * 8  # ~480
    half = {"headline": "H", "points": ["GreenPack opened its second plant in Pune in March 2026.",
                                        "The plant employs 120 people.",
                                        "It makes compostable packaging for FMCG brands in India.",
                                        "Its first plant, in Bhosari, opened in a rented shed.",
                                        "Most of the new staff trained with ITI Pune.",
                                        "Orders from food delivery kitchens keep growing."]}
    s, client = lengthen_on(half)
    r = s.summarize(Article(title="", body=body, format="highlights"))
    assert 2 * r.CharCount >= length(body) - 20 and r.CharCount < 500
    assert r.Attempts == 1 and len(client.calls) == 1


def test_a_short_article_with_a_much_shorter_bite_is_expanded():
    body = "GreenPack opened its second plant in Pune in March 2026 with 120 people. " * 14  # ~850
    s, client = lengthen_on(SHORT, LONGER)
    r = s.summarize(Article(title="", body=body, format="brief"))
    assert len(client.calls) == 2 and r.Headline == "H2"


def test_short_article_skips_the_model_only_for_the_paragraph():
    s = Summarizer(Settings(), ScriptedClient([json.dumps(answers_for("highlights"))]))
    short = "We shipped our first order to Denmark. Thank you, BONC!"
    assert s.original_if_short(Article(title="", body=short, format="brief")).Source == "original"
    assert s.original_if_short(Article(title="", body=short, format="highlights")) is None
    assert s.summarize(Article(title="", body=short, format="highlights")).Format == "highlights"


def test_parse_checks_the_shape_of_the_format():
    fmt = get_format("highlights")
    assert parse('{"headline": "H", "points": ["a", "b"]}', fmt).parts == {"points": ["a", "b"]}
    with pytest.raises(OutputError) as e:
        parse('{"headline": "H", "points": "a, b"}', fmt)
    assert e.value.code == "wrong_type"
    with pytest.raises(OutputError) as e:
        parse('{"headline": "H", "summary": "a"}', fmt)
    assert e.value.code == "missing_field"


def test_partial_fields_reads_lists_as_they_arrive():
    assert partial_fields('{"headline": "H", "points": [') == {"headline": "H", "points": []}
    assert partial_fields('{"headline": "H", "points": ["a", "b') == {"headline": "H", "points": ["a", "b"]}
    assert partial_fields('{"points": ["a"], "takeaway": "t') == {"points": ["a"], "takeaway": "t"}


def test_stream_reader_only_ever_appends_for_a_mixed_format():
    reader = StreamReader(get_format("brief_highlights"))
    raw = json.dumps({"headline": "H", "intro": "Intro.", "points": ["One", "Two"]})
    summary = ""
    for i in range(0, len(raw), 3):
        for name, delta in reader.feed(raw[i:i + 3]):
            if name == "summary":
                summary += delta
    assert summary == f"Intro.\n{BULLET} One\n{BULLET} Two"


def test_api_takes_a_format_and_keeps_formats_apart():
    app, _ = make_app(answers=[json.dumps(answers_for("highlights")), json.dumps(answers_for("brief"))])
    c = app.test_client()
    try:
        r = c.post("/v1/bite/summary", json={"Body": LONG, "ContentId": 5, "Format": "highlights"})
        assert r.status_code == 202 and r.get_json()["Data"]["Format"] == "highlights"
        # The paragraph of the same article is a separate job, not the bullet one.
        r2 = c.post("/v1/bite/summary", json={"Format": "brief", "Body": LONG, "ContentId": 5})
        assert r2.get_json()["Data"]["JobId"] != r.get_json()["Data"]["JobId"]
        assert r2.get_json()["Data"]["Format"] == "brief"
        done = wait_done(c, r.get_json()["Data"]["JobId"])
        assert done["Result"]["Format"] == "highlights"
        assert done["Result"]["Summary"].startswith(BULLET)
        bad = c.post("/v1/bite/summary", json={"Body": LONG, "Format": "table"})
        assert bad.status_code == 400 and bad.get_json()["Data"]["field"] == "Format"
        bad = c.post("/v1/bite/summary", json={"Body": LONG, "Format": ["highlights"]})
        assert bad.status_code == 400
    finally:
        app.extensions["bite"].queue.stop()


# ------------------------------------------------------------------ the default: Brief + Highlights
def test_an_article_without_a_format_becomes_brief_highlights():
    s = Summarizer(Settings(), ScriptedClient([json.dumps(answers_for("brief_highlights"))]))
    r = s.summarize(Article(title="", body=LONG_BODY))
    assert r.Format == "brief_highlights" and r.Source == "model"
    intro, *points = r.Summary.split("\n")
    assert intro == "GreenPack has opened a second plant in Pune." and all(p.startswith(BULLET) for p in points)


def test_a_short_article_without_a_format_is_written_by_the_model_too():
    """Decided 2026-12-15: short articles get Brief + Highlights as well. Only a request that
    asks for "brief" by name has a short article used as it is."""
    short = "We shipped our first order to Denmark. Thank you, BONC!"
    s = Summarizer(Settings(), ScriptedClient([json.dumps(answers_for("brief_highlights"))]))
    assert s.original_if_short(Article(title="", body=short)) is None
    assert s.summarize(Article(title="", body=short)).Format == "brief_highlights"
    used_as_is = s.original_if_short(Article(title="", body=short, format="brief"))
    assert used_as_is.Source == "original" and used_as_is.Format == "brief"


@pytest.mark.parametrize("path", ["/v1/bite/summary", "/v1/bite/draft"])
def test_both_endpoints_default_to_brief_highlights(path):
    app, _ = make_app([json.dumps(answers_for("brief_highlights"))] * 2)
    c = app.test_client()
    try:
        r = c.post(path, json={"Body": LONG, "Wait": True})
        assert r.status_code == 200
        data = r.get_json()["Data"]
        assert data["Format"] == "brief_highlights" and data["Result"]["Format"] == "brief_highlights"
        short = c.post(path, json={"Body": "Short post about 12 hires."})
        assert short.status_code == 202          # queued for the model, not used as it is
    finally:
        app.extensions["bite"].queue.stop()
