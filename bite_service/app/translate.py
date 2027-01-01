"""A finished Bite, translated on request into a language the user picks.

A Bite is written in its article's own language (app/summarizer.py). Translating it is a
separate request: the author who wants the Bite in another language, or a reader who wants to
read it in theirs (POST /v1/bite/translate). It runs in the same one-at-a-time queue as Bites
(app/jobs.py): there is one model.

    1. The Bite's text is split back into the pieces of a Bite format (app/formats.py): a
       paragraph, bullet points, an intro and points, or points and a takeaway. The model gets
       those pieces as JSON and returns the same keys, with exactly as many points, so the
       translation keeps the Bite's structure and streams like a Bite.
    2. Not in the target language? (another script, or English for Hinglish: see
       app/language.wrong_language) Asked once more, with a reminder (`retries.language`).
    3. The text is held to the Bite limits like a Bite (limits.max_chars, headline_max_chars).
    4. Warnings: a figure that is not in the original (`number_not_in_source`), a figure of the
       original that is missing (`number_left_out`), still the wrong language, a cut, words
       that are not words of the language (`untranslated_words`, see odd_words).

THE CARD'S PIECES (31 Dec 2026). With the Bite's `Layout`, its tag, callout text, comparison and
steps are translated in the SAME call, as more keys of the JSON (`card_fields`), each list with
exactly as many items; the answer's Layout is the same layout with those words translated and
held to the card's lengths. The positions, the style and the callout's Label stay as they are:
the five labels the apps know ("Key metric", "Highlight", "Takeaway", "Key shift", "Protocol")
are keys - a "Takeaway" callout goes with the key points - and the app shows them in its own
words. An author's own label is translated.

THE TRANSLATION MODEL (31 Dec 2026). Translations are made by a model made only to translate
(Tencent Hy-MT3 1.8B, `translator` in config/settings.yaml), not by the Bite model: better words and
2-4x faster on the server's CPU. It does not write JSON, so the pieces above go to it as numbered
lines (`_pieces`), and its lines are put back into the same JSON answer the Bite model would give
(`_translator_answer`): every check after that is the same. There is no fallback: if it fails, or
its answer still has lines missing after the `invalid_output` retry, the translation fails.

HINGLISH. Hy-MT3 writes Hindi only in Devanagari. Into Hinglish, it writes everyday business Hindi
that keeps English words (prompt `translator_hinglish`), and app/hinglish.py writes that in Latin
letters, the English words with their English spelling; a Bite in Hindi needs no model at all, only
app/hinglish.py. Out of Hinglish (`translator.bite_model_sources`) the Bite model translates, with
the JSON prompt: Hy-MT3 misread Hinglish ("packaging banati hai", makes, as "has banned").

Only languages in app/language.LANGUAGES can be asked for: those are the ones the checks know.
"""
from __future__ import annotations

import copy
import json
import re
import threading
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING

from app.bite_card import (CALLOUT_LABEL_MAX, CALLOUT_LABELS, CALLOUT_MAX, ITEM_MAX, SIDE_LABEL_MAX,
                            STEP_TEXT_MAX, STEP_TITLE_MAX, TAG_MAX, clip)
from app.facts import numbers as _numbers
from app.formats import BULLET, get_format
from app.hinglish import Vocabulary, to_hinglish
from app.hashtags import MAX_HASHTAGS
from app.hashtags import normalize as normalize_hashtags
from app.language import LANGUAGES, Detected, lacks_hindi, resolve, wrong_language
from app.llm import Completion
from app.output import OutputError, StreamReader, clean, parse
from app.textlen import COUNT_RULE, _script_of_char, read_time_sec, script_counts, script_of

if TYPE_CHECKING:
    from app.summarizer import OnEvent, Summarizer


@dataclass
class TranslateRequest:
    headline: str
    summary: str
    target: str                    # a code of app/language.LANGUAGES, checked by the API
    hashtags: tuple = ()
    source: str | None = None      # the Bite's language, when the caller knows it
    source_type: str = "article"
    content_id: str | None = None
    layout: dict | None = None     # the Bite's Layout (app/bite_layout.parse): its words go too
    # Read by app/jobs.py for every job: a translation is not a format or an Advanced Bite.
    format: str | None = None
    advanced: bool = False
    include_facts: tuple = ()


@dataclass
class TranslationResult:
    Headline: str
    Summary: str
    Hashtags: list[str]
    Language: str                  # the target language's code
    LanguageName: str
    SourceLanguage: str | None     # the Bite's own language, when known
    SourceLanguageName: str | None
    CharCount: int
    HeadlineCharCount: int
    CountRule: str
    MaxChars: int
    HeadlineMaxChars: int
    ReadTimeSec: int
    Script: str
    Attempts: int
    Cut: str
    Format: str                    # the structure kept: brief | highlights | ...
    Warnings: list[dict] = field(default_factory=list)
    Model: str | None = None
    PromptVersion: str | None = None
    Timing: dict = field(default_factory=dict)
    Layout: dict | None = None     # the request's Layout, its words translated; None when not sent

    def as_dict(self) -> dict:
        return asdict(self)


# The labels the apps know: kept, never translated (see the module's docstring).
KEPT_LABELS = {x.casefold() for x in (*CALLOUT_LABELS, "Protocol")}


def card_fields(layout: dict | None) -> dict:
    """The words of a layout to translate, as flat JSON keys the model fills: {"tag": "...",
    "callout": "...", "left": [...], "steps": [{"title": ..., "text": ...}], ...}. Only what the
    card has. A step is one object, its title and text together: as two lists, the 2B model put
    a Tamil step's text under another step's title and wrote one step twice (31 Dec)."""
    if not layout:
        return {}
    out: dict = {}
    if layout.get("Tag"):
        out["tag"] = layout["Tag"]
    callout = layout.get("Callout") or {}
    if callout.get("Text"):
        if callout.get("Label") and callout["Label"].casefold() not in KEPT_LABELS:
            out["callout_label"] = callout["Label"]
        out["callout"] = callout["Text"]
    cmp = layout.get("Comparison") if layout.get("Style") == "comparison" else None
    if cmp:
        out["left_label"], out["left"] = cmp["Left"]["Label"], list(cmp["Left"]["Items"])
        out["right_label"], out["right"] = cmp["Right"]["Label"], list(cmp["Right"]["Items"])
    steps = layout.get("Steps") if layout.get("Style") == "steps" else None
    if steps:
        out["steps"] = [{"title": s["Title"], "text": s.get("Text") or ""} for s in steps]
    return out


def _words(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_words(v) for v in value)
    if isinstance(value, dict):
        return " ".join(_words(v) for v in value.values())
    return ""


def card_texts(fields: dict) -> str:
    """Every word of card_fields (or of the model's answer to them), for the checks."""
    return " ".join(_words(v) for v in fields.values())


def translated_layout(layout: dict, asked: dict, answer: dict) -> dict:
    """`layout` with the words the model translated (`answer`, keyed as `asked`). A piece it left
    out or emptied keeps the original's words; each is held to the card's length."""
    def text(key: str, limit: int) -> str:
        value = answer.get(key)
        value = clip(value, limit) if isinstance(value, str) else ""
        return value or asked[key]

    def items(key: str, limit: int) -> list[str]:
        value = answer.get(key)
        value = value if isinstance(value, list) and len(value) == len(asked[key]) else asked[key]
        # an empty one stays empty (a step with no text); a dropped one keeps the original
        return [(clip(v, limit) if isinstance(v, str) else "") or a if a else "" for v, a in zip(value, asked[key])]

    out = dict(layout)
    if "tag" in asked:
        out["Tag"] = text("tag", TAG_MAX)
    if "callout" in asked:
        out["Callout"] = {"Label": text("callout_label", CALLOUT_LABEL_MAX) if "callout_label" in asked
                          else layout["Callout"]["Label"], "Text": text("callout", CALLOUT_MAX)}
    if "left" in asked:
        out["Comparison"] = {"Left": {"Label": text("left_label", SIDE_LABEL_MAX), "Items": items("left", ITEM_MAX)},
                             "Right": {"Label": text("right_label", SIDE_LABEL_MAX), "Items": items("right", ITEM_MAX)}}
    if "steps" in asked:
        got = answer.get("steps")
        got = got if isinstance(got, list) and len(got) == len(asked["steps"]) else [{}] * len(asked["steps"])
        out["Steps"] = []
        for new, old in zip(got, asked["steps"]):
            new = new if isinstance(new, dict) else {}
            title = clip(new.get("title"), STEP_TITLE_MAX) if isinstance(new.get("title"), str) else ""
            text = clip(new.get("text"), STEP_TEXT_MAX) if isinstance(new.get("text"), str) else ""
            out["Steps"].append({"Title": title or old["title"], "Text": (text or old["text"]) if old["text"] else ""})
    return out


def structure(summary: str) -> tuple[str, dict]:
    """The Bite format `summary` was written in, and its pieces: ("highlights", {"points": [...]})
    for "• a\\n• b". Anything that is not one of the four shapes is treated as one paragraph."""
    lines = [line.strip() for line in summary.strip().split("\n") if line.strip()]
    marks = [line.startswith(BULLET) for line in lines]
    text = [line[len(BULLET):].strip() if m else line for line, m in zip(lines, marks)]
    if not any(marks):
        return "brief", {"summary": "\n".join(lines)}
    first = marks.index(True)
    last = len(marks) - 1 - marks[::-1].index(True)
    if all(marks[first:last + 1]):
        before, points, after = text[:first], text[first:last + 1], text[last + 1:]
        if not before and not after:
            return "highlights", {"points": points}
        if before and not after:
            return "brief_highlights", {"intro": " ".join(before), "points": points}
        if after and not before:
            return "highlights_takeaway", {"points": points, "takeaway": " ".join(after)}
        return "brief_highlights_takeaway", {"intro": " ".join(before), "points": points,
                                             "takeaway": " ".join(after)}
    return "brief", {"summary": "\n".join(lines)}


def _schema(fmt, fields: dict, hashtags: list[str], card: dict | None = None) -> dict:
    """The answer's JSON schema: the same keys as the request, exactly as many points."""
    props: dict = {"headline": {"type": "string"}}
    for p in fmt.parts:
        if p.kind == "points":
            n = len(fields[p.name])
            props[p.name] = {"type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n}
        else:
            props[p.name] = {"type": "string"}
    for key, value in (card or {}).items():
        if key == "steps":
            step = {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["title", "text"], "additionalProperties": False}
            props[key] = {"type": "array", "items": step, "minItems": len(value), "maxItems": len(value)}
        else:
            props[key] = ({"type": "array", "items": {"type": "string"}, "minItems": len(value), "maxItems": len(value)}
                          if isinstance(value, list) else {"type": "string"})
    if hashtags:
        props["hashtags"] = {"type": "array", "items": {"type": "string"},
                             "minItems": len(hashtags), "maxItems": len(hashtags)}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _keys(payload: dict) -> str:
    """The keys the answer must have, as the prompt shows them: {"headline": "...", ...}."""
    shape = {k: (["..."] * len(v) if isinstance(v, list) else "...") for k, v in payload.items()}
    return json.dumps(shape, ensure_ascii=False)


# Latin letters with accents (Latin Extended-A/B and Additional): Vietnamese, not a brand name.
_ACCENTED = re.compile("[\u0100-\u024f\u1e00-\u1eff]")


# A link, an e-mail address or a figure such as 2.5 is not a word to check.
_NOT_WORDS = re.compile(r"\S+[.@/]\S+")
_WORDS = re.compile(r"[^\s.,;:!?()\[\]{}\"'\u201c\u201d\u2018\u2019|\u2022\u2026\u2013\u2014-]+")


def odd_words(text: str, script: str) -> list[str]:
    """The words of a translation into a non-Latin script that are not words of it, each once:

    - a word that starts in the script and goes on in Latin letters: the 2B model began the word
      and fell back to English ("मार्केट पULSE", "अisle", 31 Dec). A Latin name with the
      language's own ending ("LEDला") is fine.
    - an everyday English word in small letters ("हेलाइन bulbs", 31 Dec). A name ("GreenPack")
      or an abbreviation ("LED") has capitals and stays as written.
    - the same sign twice in a row ("फ़ज़़़ीय"): not a word of any language.

    Nothing for a target written in Latin letters: English and Hinglish are checked by language.
    """
    if script == "latin":
        return []
    found: list[str] = []
    for word in _WORDS.findall(_NOT_WORDS.sub(" ", text)):
        if "#" in word or any(ch.isdigit() for ch in word):
            continue
        kinds = [_script_of_char(ord(ch)) for ch in word if unicodedata.category(ch)[0] in "LM"]
        if not kinds:
            continue
        latin_after = any(a != "latin" and b == "latin" for a, b in zip(kinds, kinds[1:]))
        english = len(kinds) >= 3 and set(kinds) == {"latin"} and word.islower()
        doubled = any(a == b and unicodedata.category(a) == "Mn" for a, b in zip(word, word[1:]))
        if (latin_after or english or doubled) and word not in found:
            found.append(word)
    return found


# Words that start with a capital in English without being a name of the Bite.
_NOT_NAMES = set("""january february march april may june july august september october november
december monday tuesday wednesday thursday friday saturday sunday""".split())
_NAME_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_SENTENCE_END = ".!?:"


def left_out_names(source: str, translated: str) -> list[str]:
    """The names of a Bite in Latin letters that its translation left out, each once: a word with
    a capital that does not start a sentence or a line (Chakan, GreenPack, Sahyadri), but not a
    month or a day, nor an abbreviation in capitals. BONC B&G AI once translated "... Chakan,
    Pune mein" into "... in Pune" (1 Jan 2027)."""
    found: list[str] = []
    have = translated.casefold()
    for line in source.split("\n"):
        for m in _NAME_WORD.finditer(line):
            word, before = m.group(0).strip("'-"), line[: m.start()]
            starts = not before.strip(" \t•*–—-\"'(") or before.rstrip()[-1:] in _SENTENCE_END
            if starts or before.endswith("#") or len(word) < 3 or not word[0].isupper() or word.isupper():
                continue
            if word.casefold() in _NOT_NAMES or word in found or word.casefold() in have:
                continue
            found.append(word)
    return found


# -- the translation model -------------------------------------------------------------------

_NUMBERED = re.compile(r"^\s*(\d+)\s*[.)]\s?(.*?)\s*$", re.M)
_END = ".!?।॥。！？؟"


def _hashtag_words(tag: str) -> str:
    """#CarLighting -> "Car Lighting": words to translate, not one made-up word."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])", " ", tag.lstrip("#"))
    return words.replace("_", " ").strip()


def _pieces(payload: dict) -> list[tuple[tuple, str]]:
    """Every text of the request as (where it goes, its text), a line of a text on its own: what
    goes to the translation model as numbered lines. An empty text is not sent and stays empty."""
    out: list[tuple[tuple, str]] = []
    # A hashtag that is a name in the Bite (#GreenPack, "GreenPack opened...") goes as that name,
    # not as words to translate ("Green Pack" would come back as "green pack" in Hindi).
    names = " ".join(_words(v) for k, v in payload.items() if k != "hashtags")

    def add(path: tuple, value) -> None:
        if isinstance(value, str):
            for j, line in enumerate(value.split("\n")):
                if line.strip():
                    out.append(((*path, j), line.strip()))

    for key, value in payload.items():
        if key == "hashtags":
            for i, tag in enumerate(value):
                word = tag.lstrip("#")
                if word.isascii() and word.upper() == word:
                    continue          # an abbreviation (#LED, #FY26) is kept as written: "#एलईडी"
                add((key, i), word if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", names) else _hashtag_words(tag))
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict):
                    for sub in ("title", "text"):
                        add((key, i, sub), item.get(sub) or "")
                else:
                    add((key, i), item)
        else:
            add((key,), value)
    return out


def _line(source: str, translated: str) -> str:
    """A translated line as the source has it: no quotes or full stop it did not have (the model
    ends a label such as "Market pulse" with "।")."""
    t = translated.strip()
    if len(t) > 1 and t[0] in "\"'\u201c\u2018«" and t[-1] in "\"'\u201d\u2019»" and source[:1] not in "\"'\u201c\u2018«":
        t = t[1:-1].strip()
    if source and source[-1] not in _END:
        t = t.rstrip(_END).rstrip()
    return t


def _rebuild(payload: dict, pieces: list[tuple[tuple, str]], lines: list[str]) -> dict:
    """The JSON answer the Bite model would give: `payload` with each piece's translated line."""
    answer = copy.deepcopy(payload)
    texts: dict[tuple, list[str]] = {}
    for (path, source), line in zip(pieces, lines):
        where, j = path[:-1], path[-1]
        if where not in texts:
            holder = answer
            for k in where[:-1]:
                holder = holder[k]
            texts[where] = [""] * len((holder[where[-1]] or "").split("\n"))
        texts[where][j] = _line(source, line)
    for where, value in texts.items():
        holder = answer
        for k in where[:-1]:
            holder = holder[k]
        text = "\n".join(v for v in value if v)
        if where[0] == "hashtags":
            # #CarRoshni, not #carroshni: each word starts with a capital where letters have them
            text = "".join(w[:1].upper() + w[1:] for w in text.split())
            text = "#" + "".join(ch for ch in text if unicodedata.category(ch)[0] not in "PZS")
        holder[where[-1]] = text
    return answer


def _translator_answer(s: "Summarizer", payload: dict, target, cancel, source: str | None = None) -> Completion:
    """The translation model's translation of `payload`, as a Completion whose text is the JSON
    answer (`_rebuild`). OutputError when a line is missing; LlmError from the model server.
    Into Hinglish its everyday Hindi is written in Latin letters (app/hinglish.py); a Bite in
    Hindi (`source` "hi") is only written in Latin letters, with no model."""
    t = s.settings.translator
    pieces = _pieces(payload)
    hinglish = target.code == "hi-Latn"
    if hinglish and source == "hi":
        vocab = Vocabulary("\n".join(line for _, line in pieces))
        answer = _rebuild(payload, pieces, [to_hinglish(line, vocab) for _, line in pieces])
        return Completion(text=json.dumps(answer, ensure_ascii=False), finish_reason="stop", ttft_ms=0, total_ms=0)
    text = "\n".join(f"{i}. {line}" for i, (_, line) in enumerate(pieces, 1))
    prompt = (s.prompts.translator_hinglish.format(text=text) if hinglish
              else s.prompts.translator.format(language=target.name, text=text))
    c = s.client.complete([{"role": "user", "content": prompt}], schema=None, cancel=cancel,
                          max_tokens=t.max_tokens, model=t.model, temperature=t.temperature, extra_body={})
    got: dict[int, str] = {}
    for m in _NUMBERED.finditer(c.text or ""):
        got.setdefault(int(m.group(1)), m.group(2))
    missing = [i for i in range(1, len(pieces) + 1) if not got.get(i, "").strip()]
    if missing:
        raise OutputError("missing_field", f"the translation model left out line(s) {missing}")
    lines = [got[i] for i in range(1, len(pieces) + 1)]
    if hinglish:
        vocab = Vocabulary("\n".join(line for _, line in pieces))
        lines = [to_hinglish(line, vocab) for line in lines]
    answer = _rebuild(payload, pieces, lines)
    return replace(c, text=json.dumps(answer, ensure_ascii=False))


def _answer(raw: str) -> dict:
    """The model's whole JSON object (the card's keys are not part of the Bite format)."""
    from app.output import parse_json_object

    return parse_json_object(raw)


# A thousands space as French and German write it ("2 500", often a no-break space): one figure.
_GROUP_SPACE = re.compile(r"(?<=\d)[ \u00a0\u202f\u2009](?=\d{3}(?!\d))")
# Languages that write 2,500.5 as 2.500,5: the dot groups thousands, the comma is the decimal point.
DECIMAL_COMMA = {"es", "fr", "de", "nl", "da", "it", "af"}
_GROUP_DOT = re.compile(r"(?<=\d)\.(?=\d{3}(?!\d))")
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d{1,2}(?!\d)|\d{4,})")


def _number_warnings(original: str, translated: str, target: str = "") -> list[dict]:
    """Figures the translation added, and figures of the original it does not have. `target`: the
    translation's language, whose way of writing figures is read (Danish "2.500" is 2,500)."""
    from app.summarizer import numbers_not_in_source

    original, translated = _GROUP_SPACE.sub("", original), _GROUP_SPACE.sub("", translated)
    if target in DECIMAL_COMMA:
        translated = _DECIMAL_COMMA.sub(".", _GROUP_DOT.sub("", translated))
    warnings = []
    added = numbers_not_in_source(translated, original)
    if added:
        warnings.append({"Code": "number_not_in_source", "Values": added})
    dropped = sorted(_numbers(original) - _numbers(translated))
    if dropped:
        warnings.append({"Code": "number_left_out", "Values": dropped})
    return warnings


def translate(s: "Summarizer", req: TranslateRequest, on_event: "OnEvent | None" = None,
              cancel: threading.Event | None = None) -> TranslationResult:
    from app.summarizer import SummaryFailed, numbers_not_in_source

    emit = on_event or (lambda kind, data: None)
    lim, retries = s.settings.limits, s.settings.retries
    target = LANGUAGES[req.target]
    original = f"{req.headline}\n{req.summary}"
    source = (Detected(LANGUAGES[req.source].code, LANGUAGES[req.source].name)
              if req.source in LANGUAGES else resolve(None, req.summary))
    if source.code == target.code:
        raise SummaryFailed("same_language", f"the Bite is already in {target.name}")

    fmt_id, fields = structure(req.summary)
    fmt = get_format(fmt_id)
    tags_in = list(req.hashtags)[:MAX_HASHTAGS]
    card = card_fields(req.layout)
    payload = {"headline": req.headline, **fields, **card, **({"hashtags": tags_in} if tags_in else {})}
    schema = _schema(fmt, fields, tags_in, card)
    original = f"{original} {card_texts(card)}" if card else original
    names = {**s._placeholders(), "language": target.prompt_name}
    request = s.prompts.translate.format(bite=json.dumps(payload, ensure_ascii=False, indent=1),
                                         keys=_keys(payload), **names)
    system = {"role": "system", "content": s.prompts.translate_system.format(**names)}
    messages = [system, {"role": "user", "content": request}]

    def wrong(text: str) -> str | None:
        why = wrong_language(target, target.script, text)
        if why is None and target.code == "hi-Latn" and lacks_hindi(text):
            # Latin letters but no Hindi in them: not Hinglish (qwen3.5:2b once wrote Vietnamese).
            return "english"
        return why

    # Letters of a third script in the answer: the 2B model once wrote Korean syllables inside
    # a Hindi step ("सबसे 어둡े अयल", 31 Dec). The target's script, Latin (names) and the
    # Bite's own script (a name left as written) are fine.
    allowed = {target.script, "latin", "other", script_of(req.summary)}

    def stray(*texts: str) -> list[str]:
        found = {k for t in texts for k in script_counts(t) if k not in allowed}
        if target.script != "latin" and any(_ACCENTED.search(t) for t in texts):
            # Latin letters are fine in a Hindi or Tamil Bite for names ("GreenPack"), but not
            # Vietnamese ones: "सबसे tối अयाल" (31 Dec).
            found.add("latin")
        return sorted(found)

    def card_words(answer: dict) -> str:
        return " ".join(_words(answer.get(k)) for k in card)

    def odd(headline: str, summary: str, answer: dict) -> list[str]:
        return odd_words(f"{headline}\n{summary}\n{card_words(answer)}", target.script)

    # Names are checked from Hinglish into English: both in Latin letters, so a name stays as it
    # is. (Into another language a company's English words may be translated: Milk Producers.)
    check_names = source.code == "hi-Latn" and target.code == "en"

    def missing(headline: str, summary: str) -> list[str]:
        """Names the translation left out. A name of the summary must be in the summary (a name kept
        in the headline alone still lost it from the points); one of the headline anywhere."""
        if not check_names:
            return []
        lost = left_out_names(req.headline, f"{headline}\n{summary}")
        return lost + [w for w in left_out_names(req.summary, summary) if w not in lost]

    def problems(headline: str, summary: str, answer: dict) -> int:
        """0 for a good answer; the wrong language outweighs a few odd words or a lost name."""
        return (10 if wrong(summary) or wrong(headline) else 0) + len(missing(headline, summary)) \
            + len(stray(headline, summary, card_words(answer))) + len(odd(headline, summary, answer))

    tr = s.settings.translator
    translator = bool(tr.model) and source.code not in tr.bite_model_sources

    def ask(on_delta) -> tuple[Completion, bool]:
        """An answer, and whether the translation model made it. Its errors are the translation's:
        an LlmError as it is, lines still missing after the retry as `invalid_output`."""
        if not translator:
            return s.client.complete(messages, schema=schema, on_delta=on_delta, cancel=cancel), False
        for left in range(retries.invalid_output, -1, -1):
            try:
                return _translator_answer(s, payload, target, cancel, source.code), True
            except OutputError as e:
                if left == 0:
                    raise SummaryFailed("invalid_output", e.message) from None
        raise AssertionError("unreachable")

    completions: list[Completion] = []
    attempts, reason = 0, None
    invalid_left, language_left = retries.invalid_output, retries.language
    best = None            # (headline, summary, hashtags, answer) of an answer in the wrong language
    by_translator = False  # the answer kept was the translation model's
    while True:
        attempts += 1
        if attempts > 1:
            emit("reset", {"Attempt": attempts, "Reason": reason})
        reader = StreamReader(fmt)

        def on_delta(chunk: str, reader=reader):
            for name, delta in reader.feed(chunk):
                if name in ("headline", "summary"):
                    emit(name, {"Delta": delta})

        completion, made = ask(on_delta)
        completions.append(completion)
        try:
            out = parse(completion.text, fmt)
            headline = clean(out.headline, max_emoji=lim.max_emoji)
            summary = s._compose(out.parts, fmt)
            if not summary:
                raise OutputError("empty_field", "the model returned an empty translation")
            if made:
                # not streamed as it was written (numbered lines): sent whole once it is read
                emit("headline", {"Delta": headline})
                emit("summary", {"Delta": summary})
        except OutputError as e:
            if invalid_left > 0:
                invalid_left -= 1
                reason = "invalid_output"
                continue
            if best is not None:
                headline, summary, hashtags, answer, by_translator = best
                break
            code = "empty_summary" if e.code == "empty_field" else "invalid_output"
            raise SummaryFailed(code, e.message) from None
        hashtags = normalize_hashtags(out.hashtags or [], limit=MAX_HASHTAGS) if tags_in else []
        answer = _answer(completion.text) if card else {}
        if problems(headline, summary, answer) and language_left > 0:
            # Start again from the request with a reminder, not as a follow-up: the model
            # tends to repeat a wrong answer it can see (see the Hinglish retry in summarizer).
            # The reminder names the words that were not words of the language, and the names
            # that were left out.
            language_left -= 1
            best = best or (headline, summary, hashtags, answer, made)
            words, lost = odd(headline, summary, answer), missing(headline, summary)
            language = bool(wrong(summary) or wrong(headline) or stray(headline, summary, card_words(answer)) or words)
            reason = "wrong_language" if language or not lost else "name_left_out"
            fix = s.prompts.translate_fix.format(**names) if reason == "wrong_language" else ""
            if words and s.prompts.translate_words:
                fix += "\n" + s.prompts.translate_words.format(
                    words=", ".join(f'"{w}"' for w in words[:8]), **names)
            if lost and s.prompts.translate_names:
                fix = (fix + "\n" if fix else "") + s.prompts.translate_names.format(
                    names=", ".join(lost[:8]), **names)
            messages = [system, {"role": "user", "content": request + "\n\n" + fix}]
            continue
        by_translator = made
        if best is not None and problems(headline, summary, answer) > problems(*best[:2], best[3]):
            headline, summary, hashtags, answer, by_translator = best
        break

    layout = translated_layout(req.layout, card, answer) if card else req.layout
    cut = s._fit(summary, fmt)
    summary = cut.text
    headline = s._cut(headline or req.headline, lim.headline_max_chars).text

    warnings: list[dict] = _number_warnings(original, f"{headline} {summary} {card_texts(card_fields(layout))}"
                                            if card else f"{headline} {summary}", target.code)
    for text in (summary, headline):
        why = wrong(text)
        if why == "script":
            warnings.append({"Code": "script_mismatch", "Values": [target.script, script_of(text)]})
            break
        if why == "english":
            warnings.append({"Code": "language_mismatch", "Values": [target.code, "en"]})
            break
    else:
        others = stray(headline, summary, card_texts(card_fields(layout)) if card else "")
        if others:
            warnings.append({"Code": "script_mismatch", "Values": [target.script, others[0]]})
    words = odd_words(f"{headline}\n{summary}\n{card_texts(card_fields(layout)) if card else ''}", target.script)
    if words:
        warnings.append({"Code": "untranslated_words", "Values": words})
    lost = missing(headline, summary)
    if lost:
        warnings.append({"Code": "name_left_out", "Values": lost})
    if cut.how != "none":
        warnings.append({"Code": "summary_cut", "Values": [cut.how]})

    rt = s.settings.read_time
    return TranslationResult(
        Headline=headline, Summary=summary, Hashtags=hashtags,
        Language=target.code, LanguageName=target.name,
        SourceLanguage=source.code, SourceLanguageName=source.name,
        CharCount=s._len(summary), HeadlineCharCount=s._len(headline), CountRule=COUNT_RULE,
        MaxChars=lim.max_chars, HeadlineMaxChars=lim.headline_max_chars,
        ReadTimeSec=read_time_sec(summary, words_per_minute=rt.words_per_minute,
                                  step_sec=rt.step_sec, minimum_sec=rt.minimum_sec),
        Script=script_of(summary), Attempts=attempts, Cut=cut.how, Format=fmt.id, Warnings=warnings,
        Model=tr.name if by_translator else s.settings.llm.name, PromptVersion=s.prompts.version, Layout=layout,
        Timing={"TtftMs": completions[0].ttft_ms, "TotalMs": sum(c.total_ms or 0 for c in completions),
                "PromptTokens": completions[0].prompt_tokens,
                "CompletionTokens": sum(c.completion_tokens or 0 for c in completions) or None},
    )
