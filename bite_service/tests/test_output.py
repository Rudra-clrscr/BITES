import json

import pytest

from app.output import OutputError, StreamReader, clean, parse, partial_fields


def test_parses_plain_json():
    out = parse('{"headline": "We doubled output", "summary": "Our Pune plant now runs two shifts."}')
    assert out.headline == "We doubled output"
    assert out.summary == "Our Pune plant now runs two shifts."


def test_parses_fenced_json():
    out = parse('```json\n{"headline": "H", "summary": "S"}\n```')
    assert (out.headline, out.summary) == ("H", "S")


def test_parses_json_with_prose_around_it():
    out = parse('Sure! Here it is: {"headline": "H", "summary": "S"} Hope that helps.')
    assert out.summary == "S"


def test_keeps_unicode():
    raw = json.dumps({"headline": "\U0001F680 नया प्लांट",
                      "summary": "हमने 120 लोग।"})
    out = parse(raw)
    assert out.headline.startswith("\U0001F680")
    assert "।" in out.summary


@pytest.mark.parametrize("raw,code", [
    ("", "empty_output"),
    ("   ", "empty_output"),
    ("not json at all", "invalid_json"),
    ('{"headline": "H", "summary": "unterminated', "invalid_json"),
    ('["headline", "summary"]', "not_an_object"),
    ('{"headline": "H"}', "missing_field"),
    ('{"summary": "S"}', "missing_field"),
    ('{"headline": "H", "summary": 42}', "wrong_type"),
    ('{"headline": null, "summary": "S"}', "wrong_type"),
])
def test_rejects_bad_output_with_stable_codes(raw, code):
    with pytest.raises(OutputError) as e:
        parse(raw)
    assert e.value.code == code


# --- clean ----------------------------------------------------------------------------------

def test_strips_markdown_and_hashtags_but_not_words():
    raw = "**Big news**: we hit #1 in #Sustainability, see [our report](https://x.y). `code`"
    assert clean(raw, max_emoji=1) == "Big news: we hit #1 in Sustainability, see our report. code"


def test_strips_line_markup_and_collapses_whitespace():
    raw = "## Heading\n- first point\n- second point\n\n> quoted"
    assert clean(raw, max_emoji=1) == "Heading first point second point quoted"


def test_keeps_one_emoji():
    assert clean("\U0001F680 Up \U0001F389 and \U0001F44D", max_emoji=1) == "\U0001F680 Up and"


def test_zero_emoji_allowed():
    assert clean("\U0001F680 Launch", max_emoji=0) == "Launch"


def test_leaves_arithmetic_and_emails_alone():
    raw = "Margins rose 2*3 points; write to sales@greenpack.in or call C# team"
    assert clean(raw, max_emoji=1) == raw


def test_strips_wrapping_quotes():
    assert clean('"A headline"', max_emoji=1) == "A headline"


# --- streaming ------------------------------------------------------------------------------

def test_partial_fields_grow_as_tokens_arrive():
    assert partial_fields("") == {}
    assert partial_fields('{"head') == {}
    assert partial_fields('{"headline": "We d') == {"headline": "We d"}
    assert partial_fields('{"headline": "We did it", "summary": "Our') == \
        {"headline": "We did it", "summary": "Our"}


def test_partial_fields_waits_for_whole_escapes():
    assert partial_fields('{"headline": "a\\') == {"headline": "a"}
    assert partial_fields('{"headline": "a\\u09') == {"headline": "a"}
    assert partial_fields('{"headline": "a\\u0915') == {"headline": "aक"}
    # A surrogate pair is held back until both halves are there.
    assert partial_fields('{"headline": "\\ud83d') == {"headline": ""}
    assert partial_fields('{"headline": "\\ud83d\\ude80"') == {"headline": "\U0001F680"}


def test_partial_fields_is_not_fooled_by_a_key_inside_a_value():
    buf = '{"headline": "say \\"summary\\": \\"x\\"", "summary": "real'
    assert partial_fields(buf) == {"headline": 'say "summary": "x"', "summary": "real"}


def test_stream_reader_emits_each_character_once():
    full = json.dumps({"headline": "\U0001F680 GreenPack नया",
                       "summary": 'Line "one"\nand \\ two.'})
    reader = StreamReader()
    got = {"headline": "", "summary": ""}
    for i in range(0, len(full), 3):
        for name, delta in reader.feed(full[i:i + 3]):
            got[name] += delta
    assert got == json.loads(full)
