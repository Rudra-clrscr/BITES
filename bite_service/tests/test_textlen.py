import json
import random
import unicodedata

import pytest
import regex

from app.textlen import (LINKERS, chars, emoji_count, join_conjuncts, keep_first_emoji, length,
                         read_time_sec, script_of, truncate)
from tests.conftest import CONTRACTS

VECTORS = json.loads((CONTRACTS / "bite_length_vectors.json").read_text(encoding="utf-8"))["vectors"]
IDS = [v["note"] for v in VECTORS]


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_shared_length_vectors(v):
    assert length(v["text"]) == v["length"]


def test_spaces_are_free_and_everything_else_counts():
    assert length("Hello world") == 10
    assert length("Hello   world\n\n") == 10
    assert length("Hi, there!") == 9
    assert length("नमस्ते दुनिया") == 6


def test_conjunct_is_one_character():
    assert length("क्ष") == 1                          # ksha
    assert length("स्त्री") == 1        # stri


def _legacy_clusters(text: str) -> list[str]:
    """Grapheme clusters as a pre-Unicode-15.1 library (.NET 8's StringInfo) produces them:
    the library's clusters, split again wherever GB9c glued a conjunct together."""
    out = []
    for cluster in regex.findall(r"\X", text):
        start = 0
        for i in range(1, len(cluster)):
            if not unicodedata.category(cluster[i]).startswith("L"):
                continue
            prev = cluster[start:i]
            linker_at = max((j for j, ch in enumerate(prev) if ch in LINKERS), default=-1)
            if linker_at < 0:
                continue
            if all(ch == "‍" or unicodedata.category(ch) in ("Mn", "Me") for ch in prev[linker_at + 1:]):
                out.append(prev)
                start = i
        out.append(cluster[start:])
    return out


@pytest.mark.parametrize("v", VECTORS, ids=IDS)
def test_same_answer_with_pre_15_1_segmentation(v):
    legacy = _legacy_clusters(v["text"])
    assert "".join(legacy) == v["text"]
    assert join_conjuncts(legacy) == chars(v["text"])


def test_legacy_simulation_really_splits_conjuncts():
    assert _legacy_clusters("क्ष") == ["क्", "ष"]


def test_chars_round_trip():
    for v in VECTORS:
        assert "".join(chars(v["text"])) == v["text"]


# --- truncate -----------------------------------------------------------------------------

ENGLISH = ("We opened our second plant in Pune in March. It employs 120 people. "
           "Output doubled to 4.5 tonnes a day! Next we plan to export to Kenya.")


def test_short_text_is_left_alone():
    cut = truncate("  Hello world.  ", 50)
    assert cut.text == "Hello world." and cut.how == "none"


def test_cuts_at_last_sentence_that_fits():
    assert length(ENGLISH) == 110 and len(ENGLISH) == 136  # 26 spaces
    cut = truncate(ENGLISH, 70, min_sentence_ratio=0.3)
    assert cut.how == "sentence"
    assert cut.text == "We opened our second plant in Pune in March. It employs 120 people."
    assert length(cut.text) <= 70


def test_exclamation_is_a_sentence_end():
    cut = truncate(ENGLISH, 100, min_sentence_ratio=0.3)
    assert cut.how == "sentence"
    assert cut.text.endswith("Output doubled to 4.5 tonnes a day!")


def test_decimal_point_is_not_a_sentence_end():
    text = "Revenue grew 4.5 times over the year and margins improved a lot for everyone involved"
    cut = truncate(text, 16, min_sentence_ratio=0.0)
    assert cut.how == "word"
    assert "4." not in cut.text or "4.5" in cut.text


def test_danda_is_a_sentence_end():
    text = ("हमने नया प्लांट "
            "शुरू किया। "
            "इसमें 120 लोग काम "
            "करते हैं।")
    first = text.split("।")[0] + "।"
    cut = truncate(text, length(first) + 3, min_sentence_ratio=0.1)
    assert cut.how == "sentence" and cut.text == first


def test_closing_quote_stays_with_its_sentence():
    text = 'She said "we did it." Then a much longer second sentence follows here.'
    cut = truncate(text, 25, min_sentence_ratio=0.1)
    assert cut.text == 'She said "we did it."'


def test_falls_back_to_word_boundary_with_ellipsis():
    text = "one two three four five six seven eight nine ten eleven twelve"
    cut = truncate(text, 20)
    assert cut.how == "word"
    assert cut.text.endswith("…")
    assert length(cut.text) <= 20
    for w in cut.text.rstrip("…").split():
        assert w in text.split()


def test_sentence_floor_prefers_word_cut_over_tiny_sentence():
    text = "Hi. " + "word " * 60
    cut = truncate(text, 100, min_sentence_ratio=0.5)
    assert cut.how == "word"
    assert length(cut.text) <= 100


def test_trailing_comma_is_not_left_before_ellipsis():
    cut = truncate("alpha, beta, gamma, delta, epsilon, zeta", 14)
    assert not cut.text.rstrip("…").endswith(",")


def test_single_unbroken_run_is_hard_cut_between_characters():
    cut = truncate("x" * 50, 10)
    assert cut.how == "hard" and length(cut.text) <= 10


def test_never_splits_an_emoji_or_a_conjunct():
    family = "\U0001F468‍\U0001F469‍\U0001F467"
    text = (family + "क्ष") * 30  # no spaces, forces a hard cut
    cut = truncate(text, 15)
    assert length(cut.text) <= 15
    body = cut.text.rstrip("…")
    assert all(p in (family, "क्ष") for p in chars(body))


def test_result_never_exceeds_limit_fuzz():
    rng = random.Random(7)
    alphabet = ["a", "b", " ", ".", "!", "।", "क्ष", "\U0001F44D\U0001F3FD",
                "1", ",", "नम", "\n", "”", "é", "क्", "ष", "  "]
    for _ in range(500):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 400)))
        limit = rng.randint(1, 300)
        cut = truncate(text, limit)
        assert length(cut.text) <= limit, (text, limit, cut)


def test_limit_must_be_positive():
    with pytest.raises(ValueError):
        truncate("abc", 0)


# --- emoji, read time, script -------------------------------------------------------------

def test_emoji_count_ignores_text_symbols():
    assert emoji_count("GreenPack™ © 2026") == 0
    assert emoji_count("\U0001F680 launch ❤️ and \U0001F1EE\U0001F1F3") == 3


def test_keep_first_emoji_drops_the_rest():
    out = keep_first_emoji("\U0001F680 We launched \U0001F389 today \U0001F44D", 1)
    assert out == "\U0001F680 We launched today"
    assert emoji_count(out) == 1


def test_read_time_matches_the_design_sample():
    sample = " ".join(["word"] * 65)  # the ~410-character sample is about 65 words
    assert read_time_sec(sample) == 20


def test_read_time_has_a_floor():
    assert read_time_sec("Hi") == 5


def test_script_detection():
    assert script_of("हमने नया प्लांट") == "devanagari"
    assert script_of("Humne naya plant start kiya") == "latin"
    assert script_of("Humne नया plant शुरू kiya") == "mixed"
    assert script_of("120 / 45%") == "unknown"
