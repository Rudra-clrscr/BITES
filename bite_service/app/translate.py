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
       original that is missing (`number_left_out`), still the wrong language, a cut.

Only languages in app/language.LANGUAGES can be asked for: those are the ones the checks know.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING

from app.facts import numbers as _numbers
from app.formats import BULLET, get_format
from app.hashtags import MAX_HASHTAGS
from app.hashtags import normalize as normalize_hashtags
from app.language import LANGUAGES, Detected, lacks_hindi, resolve, wrong_language
from app.llm import Completion
from app.output import OutputError, StreamReader, clean, parse
from app.textlen import COUNT_RULE, read_time_sec, script_of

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

    def as_dict(self) -> dict:
        return asdict(self)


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
    return "brief", {"summary": "\n".join(lines)}


def _schema(fmt, fields: dict, hashtags: list[str]) -> dict:
    """The answer's JSON schema: the same keys as the request, exactly as many points."""
    props: dict = {"headline": {"type": "string"}}
    for p in fmt.parts:
        if p.kind == "points":
            n = len(fields[p.name])
            props[p.name] = {"type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n}
        else:
            props[p.name] = {"type": "string"}
    if hashtags:
        props["hashtags"] = {"type": "array", "items": {"type": "string"},
                             "minItems": len(hashtags), "maxItems": len(hashtags)}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _keys(payload: dict) -> str:
    """The keys the answer must have, as the prompt shows them: {"headline": "...", ...}."""
    shape = {k: (["..."] * len(v) if isinstance(v, list) else "...") for k, v in payload.items()}
    return json.dumps(shape, ensure_ascii=False)


def _number_warnings(original: str, translated: str) -> list[dict]:
    """Figures the translation added, and figures of the original it does not have."""
    from app.summarizer import numbers_not_in_source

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

    if target.code == "hi-Latn" and source.code == "hi":
        # Hindi in Devanagari into Hinglish is the same language in other letters, and the 2B
        # model cannot do that: asked to, it copied the Devanagari or wrote Vietnamese (3 runs
        # of 3). Hindi into English and English into Hinglish it does well: go through English.
        english = translate(s, replace(req, target="en", source="hi"), cancel=cancel)
        result = translate(s, replace(req, headline=english.Headline, summary=english.Summary,
                                      hashtags=tuple(english.Hashtags), source="en"), on_event, cancel)
        # Measured against the Hindi original, not the English in between.
        warnings = [w for w in result.Warnings if w["Code"] not in ("number_not_in_source", "number_left_out")]
        warnings += _number_warnings(f"{req.headline}\n{req.summary}", f"{result.Headline} {result.Summary}")
        return replace(result, SourceLanguage=source.code, SourceLanguageName=source.name,
                       Attempts=english.Attempts + result.Attempts, Warnings=warnings,
                       Timing={**result.Timing, "TotalMs": (english.Timing.get("TotalMs") or 0)
                               + (result.Timing.get("TotalMs") or 0)})

    fmt_id, fields = structure(req.summary)
    fmt = get_format(fmt_id)
    tags_in = list(req.hashtags)[:MAX_HASHTAGS]
    payload = {"headline": req.headline, **fields, **({"hashtags": tags_in} if tags_in else {})}
    schema = _schema(fmt, fields, tags_in)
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

    completions: list[Completion] = []
    attempts, reason = 0, None
    invalid_left, language_left = retries.invalid_output, retries.language
    best = None            # (headline, summary, hashtags) of an answer in the wrong language
    while True:
        attempts += 1
        if attempts > 1:
            emit("reset", {"Attempt": attempts, "Reason": reason})
        reader = StreamReader(fmt)

        def on_delta(chunk: str, reader=reader):
            for name, delta in reader.feed(chunk):
                if name in ("headline", "summary"):
                    emit(name, {"Delta": delta})

        completion = s.client.complete(messages, schema=schema, on_delta=on_delta, cancel=cancel)
        completions.append(completion)
        try:
            out = parse(completion.text, fmt)
            headline = clean(out.headline, max_emoji=lim.max_emoji)
            summary = s._compose(out.parts, fmt)
            if not summary:
                raise OutputError("empty_field", "the model returned an empty translation")
        except OutputError as e:
            if invalid_left > 0:
                invalid_left -= 1
                reason = "invalid_output"
                continue
            if best is not None:
                headline, summary, hashtags = best
                break
            code = "empty_summary" if e.code == "empty_field" else "invalid_output"
            raise SummaryFailed(code, e.message) from None
        hashtags = normalize_hashtags(out.hashtags or [], limit=MAX_HASHTAGS) if tags_in else []
        if (wrong(summary) or wrong(headline)) and language_left > 0:
            # Start again from the request with a reminder, not as a follow-up: the model
            # tends to repeat a wrong answer it can see (see the Hinglish retry in summarizer).
            language_left -= 1
            best = best or (headline, summary, hashtags)
            reason = "wrong_language"
            messages = [system, {"role": "user", "content": request + "\n\n"
                                 + s.prompts.translate_fix.format(**names)}]
            continue
        if best is not None and (wrong(summary) or wrong(headline)) and not (wrong(best[1]) or wrong(best[0])):
            headline, summary, hashtags = best
        break

    cut = s._fit(summary, fmt)
    summary = cut.text
    headline = s._cut(headline or req.headline, lim.headline_max_chars).text

    warnings: list[dict] = _number_warnings(original, f"{headline} {summary}")
    for text in (summary, headline):
        why = wrong(text)
        if why == "script":
            warnings.append({"Code": "script_mismatch", "Values": [target.script, script_of(text)]})
            break
        if why == "english":
            warnings.append({"Code": "language_mismatch", "Values": [target.code, "en"]})
            break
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
        Model=s.settings.llm.name, PromptVersion=s.prompts.version,
        Timing={"TtftMs": completions[0].ttft_ms, "TotalMs": sum(c.total_ms or 0 for c in completions),
                "PromptTokens": completions[0].prompt_tokens,
                "CompletionTokens": sum(c.completion_tokens or 0 for c in completions) or None},
    )
