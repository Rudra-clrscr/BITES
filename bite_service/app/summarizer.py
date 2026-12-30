"""Article in, Bite out.

    1. Prepare the input (app/prepare.py). An empty article is refused.
    2. Already short enough, and the default `brief` format? Offer the author's own text as the
       Bite, no model involved. (A bulleted format always goes to the model: the author asked
       for the text to be restructured.)
    3. Ask the model for the article's format (app/formats.py), streaming each headline/summary
       delta to `on_event` for the preview. Bullet points arrive as lines starting with "• ".
    4. Parse and clean the JSON. Output that does not parse is retried `retries.invalid_output`
       times, then the job fails (the author can still write the Bite by hand).
    5. Over `limits.max_chars`? Ask once more to shorten (`retries.shorten`), showing the model
       its own answer and the real count - LLMs cannot count characters.
    6. Still over? Drop trailing bullet points while that is enough, else cut at the last
       sentence that fits, else at a word, never mid-word.
    7. Flag what the author should check before publishing (numbers that are not in the
       article, a different script from the one asked for, a cut).

THE HEADLINE: an article that has a Title gets that title as its Bite's headline, as the
author wrote it (cut at a word, with a `headline_cut` warning, only if it is over
limits.headline_max_chars). The model is not asked for a headline then - it is left out of the
schema and the prompt. Without a title, the model writes the headline.

LANGUAGE (app/language.py): a Bite is always in its article's own language, any language - it
is a summary, never a translation. A Bite that comes back in a different SCRIPT from its
article (a Tamil article's Bite in English letters) is asked for once more in the article's
language (`retries.language`), and flagged if it still is not.

ADVANCED BITE (`Article.advanced`, any format): more of the article goes in, the model lists
its facts first and writes the Bite from them, and one more retry (`retries.facts`) is spent
when the Bite carries fewer than `advanced.min_figures` of the figures or a number that is not
in the article. See app/facts.py.

Whatever comes back is a DRAFT. The .NET server shows it to the author, who edits and
publishes; nothing here publishes anything.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from typing import Callable

from app.config import Prompts, Settings
from app.facts import check as check_facts
from app.facts import figure_facts, left_out
from app.facts import numbers as _numbers
from app.formats import (BULLET, DEFAULT_FORMAT, MAX_KEY_TERMS, PARAGRAPH_FORMAT, TAGS_ONLY_SCHEMA, Format,
                         get_format)
from app.hashtags import from_text as hashtags_in_text
from app.hashtags import KEY_TERM_HASHTAGS, MAX_HASHTAGS
from app.hashtags import normalize as normalize_hashtags
from app.hashtags import relevant as hashtag_relevant
from app.language import LANGUAGES, Detected, Language, describe, detect, resolve, wrong_language
from app.llm import Completion, LlmClient, LlmError
from app.output import (OutputError, StreamReader, clean, parse, parse_json_object, partial_fields,
                        string_list)
from app.prepare import prepare
from app.textlen import (COUNT_RULE, SENTENCE_END, Cut, keep_first_emoji, length,
                         read_time_sec, script_of, truncate, written_in)

OnEvent = Callable[[str, dict], None]

# Spaces are not counted, so an English word plus its punctuation is about 6 characters. Only
# used to tell the model the length in words too, which it judges far better than characters.
CHARS_PER_WORD = 6

# The headline key as every "Return JSON" line of the prompt file writes it. Taken out of the
# prompt when the author wrote the title (Summarizer.format_prompt).
HEADLINE_KEY = '"headline": "...", '
# A Bite left with fewer hashtags than this (the model translated the others, so they are not
# in the article) gets more from its key terms, which are.
MIN_HASHTAGS = 3


class SummaryFailed(Exception):
    """The job cannot produce a Bite. `code`: `empty_article`, `invalid_output`,
    `empty_summary`, or an LlmError code (`unavailable`, `timeout`, `bad_response`, `cancelled`)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Article:
    title: str
    body: str
    body_format: str = "auto"     # html | text | auto
    source_type: str = "article"
    content_id: str | None = None
    format: str = DEFAULT_FORMAT  # an id from app/formats.py, checked by the API
    advanced: bool = False        # Advanced Bite: built on the article's facts and figures
    include_facts: tuple = ()     # facts the author wants in the Bite (from Result.Facts left out)
    # Format comparison / steps only (app/card_formats.py): an intro first, a takeaway last.
    add_brief: bool = False
    add_takeaway: bool = False


@dataclass
class BiteResult:
    Headline: str
    Summary: str
    Source: str                    # "model" | "original"
    CharCount: int
    HeadlineCharCount: int
    CountRule: str                 # "word_chars": spaces not counted, see app/textlen.py
    MaxChars: int
    HeadlineMaxChars: int
    ReadTimeSec: int
    Script: str
    Attempts: int
    Cut: str                       # how the summary was shortened: none | point | sentence | word | hard
    InputTruncated: bool
    Warnings: list[dict] = field(default_factory=list)
    Model: str | None = None       # "BONC B&G AI" (llm.name); None when no model was called
    PromptVersion: str | None = None
    Timing: dict = field(default_factory=dict)
    Format: str = DEFAULT_FORMAT   # brief | highlights | brief_highlights | highlights_takeaway
    Hashtags: list[str] = field(default_factory=list)  # "#Tag" each, max 5; see app/hashtags.py
    KeyTerms: list[str] = field(default_factory=list)  # the important terms the hashtags came from
    Advanced: bool = False
    # Advanced Bite only: the article's facts the model found, checked against the article,
    # each {"Text": "...", "Used": true|false} - whether the Bite carries it. See app/facts.py.
    Facts: list[dict] = field(default_factory=list)
    # The Bite's language - its article's - as a code ("hi", "hi-Latn", "ta"; "pt" for a language
    # outside app/language.LANGUAGES) and a name in English for display ("Hindi"). Detected by the
    # service and named by the model, see app/language.resolve. None: it could not be told.
    Language: str | None = None
    LanguageName: str | None = None
    # Where the headline came from: "author" (the article's Title, used as it is - the model is
    # not asked for one), "model", or "text" (no title and no model: the start of the text).
    HeadlineSource: str = "model"
    # Hashtags to offer the author besides Hashtags, in more than one language: the key terms
    # as hashtags in the Bite's own language, then translated into settings suggest.languages
    # (English and Hindi). Each {"Hashtag": "#AutonomousAgents", "Language": "en"}.
    SuggestedHashtags: list[dict] = field(default_factory=list)
    # Format comparison / steps: the card, with its block (app/card_formats.py). None otherwise:
    # BitePost.Layout is then suggested from the text.
    Layout: dict | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def numbers_not_in_source(generated: str, source: str) -> list[str]:
    """Figures in the Bite that do not appear in the article, after normalising Indian digit
    grouping (2,50,000 == 250000) and Devanagari digits. A reformatted figure ("2.5 lakh" for
    "2,50,000") is flagged too - deliberately: the author should look at every figure the
    model wrote differently."""
    have = _numbers(source)
    return sorted(n for n in _numbers(generated) if n not in have)


class Summarizer:
    def __init__(self, settings: Settings, client: LlmClient, prompts: Prompts | None = None):
        self.settings = settings
        self.client = client
        self.prompts = prompts or settings.prompts()

    # -- helpers ---------------------------------------------------------------------------

    def _len(self, text: str) -> int:
        return length(text)

    def _cut(self, text: str, limit: int):
        lim = self.settings.limits
        return truncate(text, limit, min_sentence_ratio=lim.min_sentence_ratio)

    def _placeholders(self) -> dict:
        lim = self.settings.limits
        return {"min_chars": lim.min_chars, "target_chars": lim.target_chars,
                "min_words": round(lim.min_chars / CHARS_PER_WORD / 5) * 5,
                "max_words": round(lim.target_chars / CHARS_PER_WORD / 5) * 5,
                "headline_chars": lim.headline_max_chars, "max_emoji": lim.max_emoji,
                "min_figures": self.settings.advanced.min_figures}

    def system_prompt(self) -> str:
        return self.prompts.system.format(**self._placeholders())

    def format_prompt(self, fmt: Format, advanced: bool = False, include: list[str] | None = None,
                      headline: bool = True, short_takeaway: bool = False) -> str:
        """The instruction that follows the article. It goes AFTER the article so system +
        article stay a shared, cached prefix across formats (see the prompt file).
        `headline=False`: the author wrote the title, so the JSON asked for has no headline.
        `short_takeaway`: Format comparison / steps, whose takeaway goes in a 120-character callout."""
        text = self.prompts.formats[fmt.id].format(**self._placeholders())
        if short_takeaway and self.prompts.card_takeaway:
            text += "\n\n" + self.prompts.card_takeaway.format(**self._placeholders())
        if advanced:
            text += "\n\n" + self.prompts.advanced.format(**self._placeholders())
        if include:
            text += "\n\n" + self.prompts.include_facts.format(
                facts="".join(f"- {f}\n" for f in include), **self._placeholders())
        if not headline:
            text = text.replace(HEADLINE_KEY, "")
            text += "\n\n" + self.prompts.own_headline.format(**self._placeholders())
        return text

    def _fact_score(self, tags: dict, headline: str, summary: str, source: str, include=()):
        """(checked facts, facts left out, numbers not in the article, score) of an Advanced
        Bite. Lower score is better: fewer wrong numbers, then fewer of the author's facts
        missing, then more figures."""
        bite = f"{headline} {summary}"
        facts = check_facts(tags.get("facts"), source, bite, asked=include)
        unused = left_out(facts)
        wrong = numbers_not_in_source(bite, source)
        figures_used = sum(1 for f in figure_facts(facts) if f.used)
        asked_missing = sum(1 for f in unused if f.asked)
        return facts, unused, wrong, (len(wrong), asked_missing, -figures_used)

    def _add_asked_points(self, summary: str, headline: str, include: list[str], source: str) -> str:
        """A bulleted Bite that still leaves out a fact the author asked for gets it as a
        bullet point of its own, at the end, while the Bite stays within limits.max_chars.
        (A paragraph is left as it is: the author gets "Insert into text" for those.)"""
        missing = [f for f in check_facts([], source, f"{headline} {summary}", asked=include)
                   if f.asked and not f.used]
        lines = summary.rstrip().split("\n")
        # Before a closing takeaway, which is the last line when it is not a bullet point.
        at = len(lines) - 1 if lines and not lines[-1].startswith(BULLET) else len(lines)
        for fact in missing:
            point = f"{BULLET} {fact.text[:1].upper()}{fact.text[1:]}"
            point += "" if point[-1] in SENTENCE_END else "."
            candidate = lines[:at] + [point] + lines[at:]
            if self._len("\n".join(candidate)) <= self.settings.limits.max_chars:
                lines, at = candidate, at + 1
        return "\n".join(lines)

    def _facts_wanted(self, facts) -> int:
        return min(len(figure_facts(facts)), self.settings.advanced.min_figures)

    def _compose(self, fields: dict, fmt: Format) -> str:
        """The final Bite text: each piece cleaned, joined in the format's order, and the
        emoji limit applied to the whole text (not per bullet)."""
        lim = self.settings.limits
        text = fmt.compose(fields, lambda piece: clean(piece, max_emoji=lim.max_emoji))
        return keep_first_emoji(text, lim.max_emoji)

    def _fit(self, text: str, fmt: Format) -> Cut:
        """`text` within limits.max_chars. A bulleted Bite loses whole points first, the last
        point first (`how="point"`), keeping its intro or takeaway and at least two lines: a
        Highlights + Takeaway Bite ends with its takeaway, which must not be the line that goes.
        Anything else, or a Bite still too long after that, is cut by textlen.truncate."""
        limit = self.settings.limits.max_chars
        if self._len(text) <= limit:
            return Cut(text.strip(), "none")
        if fmt.has_points:
            lines = text.strip().split("\n")
            while len(lines) > 2 and self._len("\n".join(lines)) > limit:
                points = [i for i, line in enumerate(lines) if line.startswith(BULLET)]
                if not points:
                    break
                lines.pop(points[-1])
            joined = "\n".join(lines)
            if self._len(joined) <= limit:
                return Cut(joined, "point")
        return self._cut(text, limit)

    def _result(self, *, headline: str, summary: str, source: str, attempts: int, cut: str,
                input_truncated: bool, warnings: list[dict], completions: list[Completion],
                model: str | None, prompt_version: str | None,
                fmt: str = DEFAULT_FORMAT, hashtags: list[str] | None = None,
                key_terms: list[str] | None = None, advanced: bool = False,
                facts: list[dict] | None = None, language: Detected | None = None,
                headline_source: str = "model", suggested: list[dict] | None = None) -> BiteResult:
        lim, rt = self.settings.limits, self.settings.read_time
        timing = {}
        if completions:
            timing = {
                "TtftMs": completions[0].ttft_ms,
                "TotalMs": sum(c.total_ms or 0 for c in completions),
                "PromptTokens": completions[0].prompt_tokens,
                "CompletionTokens": sum(c.completion_tokens or 0 for c in completions) or None,
            }
        return BiteResult(
            Headline=headline, Summary=summary, Source=source,
            CharCount=self._len(summary), HeadlineCharCount=self._len(headline),
            CountRule=COUNT_RULE, MaxChars=lim.max_chars, HeadlineMaxChars=lim.headline_max_chars,
            ReadTimeSec=read_time_sec(summary, words_per_minute=rt.words_per_minute,
                                      step_sec=rt.step_sec, minimum_sec=rt.minimum_sec),
            Script=script_of(summary), Attempts=attempts, Cut=cut, InputTruncated=input_truncated,
            Warnings=warnings, Model=self.settings.llm.name if model else None,
            PromptVersion=prompt_version, Timing=timing,
            Format=fmt, Hashtags=list(hashtags or []), KeyTerms=list(key_terms or []),
            Advanced=advanced, Facts=list(facts or []),
            Language=language.code if language else None, LanguageName=language.name if language else None,
            HeadlineSource=headline_source, SuggestedHashtags=list(suggested or []),
        )

    def _salvage(self, completion: Completion, fmt: Format):
        """(headline, summary, tags, state) from an answer cut off by the token cap, or
        None when it holds no usable summary yet.

        Whatever the model was writing when it stopped is unfinished. `state` says what that
        was: "complete" (it was already on the key terms or hashtags, which come last: the text
        is whole and only the last term or tag, maybe unfinished, is dropped), "dropped_point" (an unfinished bullet point, dropped
        whole when it is not the only one), or "unfinished" (a paragraph, left for
        _finish_sentence)."""
        fields = partial_fields(completion.text)
        lim = self.settings.limits
        tags: dict = {"facts": string_list(fields.get("facts")),
                      "language": fields.get("language") if isinstance(fields.get("language"), str) else ""}
        if "key_terms" in fields or "hashtags" in fields:
            terms, hashtags = string_list(fields.get("key_terms")), string_list(fields.get("hashtags"))
            if "language" in fields:
                pass                      # cut in the language, last: both lists are whole
            elif "hashtags" in fields:
                hashtags = hashtags[:-1]
            else:
                terms = terms[:-1]
            tags.update(key_terms=terms, hashtags=hashtags)
            state = "complete"
        else:
            state = "unfinished"
            started = [p for p in fmt.parts if p.name in fields]
            if started and started[-1].kind == "points":
                items = fields[started[-1].name]
                if isinstance(items, list) and len(items) > 1:
                    fields = {**fields, started[-1].name: items[:-1]}
                    state = "dropped_point"
        summary = self._compose(fields, fmt)
        if self._len(summary) < 40:
            return None
        headline = fields.get("headline", "")
        headline = clean(headline if isinstance(headline, str) else "", max_emoji=lim.max_emoji)
        return headline, summary, tags, state

    def _into_own_language(self, own, script: str, headline: str, summary: str, tags: dict,
                           ask_headline: bool, emit, cancel, completions: list):
        """(headline, summary, hashtags) translated into the article's language when the model still
        wrote them in another one after its retry, else None. The Bite is always in its
        article's language: the author never asked for this one, so it is not handed back in
        it (a Hindi article on "Agentic AI" summarized in English, seen live). Only the
        headline is translated when only the headline is wrong. Off with
        retries.translate_fallback: 0, and for a language outside LANGUAGES."""
        from app.translate import TranslateRequest, translate

        if not self.settings.retries.translate_fallback or own is None or own.code not in LANGUAGES:
            return None
        wrong_summary = wrong_language(own, script, summary) is not None
        wrong_headline = ask_headline and wrong_language(own, script, headline) is not None
        if not (wrong_summary or wrong_headline):
            return None
        # Only the headline: it goes as a one-line Bite of its own, so the summary is kept.
        text = summary if wrong_summary else headline
        from_lang = detect(text)
        hashtags = tuple(normalize_hashtags(string_list(tags.get("hashtags")))) if wrong_summary else ()
        try:
            emit("reset", {"Attempt": len(completions) + 1, "Reason": "translating"})
            done = translate(self, TranslateRequest(
                headline=headline, summary=text, target=own.code, hashtags=hashtags,
                source=from_lang.code if from_lang and from_lang.code != own.code else "en"),
                on_event=(lambda kind, data: emit(kind, data)) if wrong_summary else None, cancel=cancel)
        except SummaryFailed:
            return None
        if not wrong_summary:
            emit("headline", {"Delta": done.Headline or done.Summary})
            emit("summary", {"Delta": summary})
            return done.Headline or self._cut(done.Summary, self.settings.limits.headline_max_chars).text, summary, []
        return done.Headline, done.Summary, list(done.Hashtags)

    def _tags(self, tags: dict, source: str) -> tuple[list[str], list[str]]:
        """(hashtags, key terms) from what the model wrote, cleaned, and only what is about this
        article. Hashtags the author wrote in the article come first."""
        terms: list[str] = []
        seen: set[str] = set()
        for term in string_list(tags.get("key_terms")):
            term = " ".join(term.split()).strip(" #.,;:")
            if term and term.casefold() not in seen and hashtag_relevant(term, source):
                seen.add(term.casefold())
                terms.append(term)
        offered = hashtags_in_text(source) + string_list(tags.get("hashtags"))
        hashtags = [t for t in normalize_hashtags(offered, limit=99) if hashtag_relevant(t, source)]
        seen_tags = {t.casefold() for t in hashtags}
        for t in normalize_hashtags(string_list(tags.get("translated_hashtags")), limit=99):
            if t.casefold() not in seen_tags:
                seen_tags.add(t.casefold())
                hashtags.append(t)
        if len(hashtags) < MIN_HASHTAGS:
            # The model translated or transliterated hashtags (#DargilingChai for a Bengali
            # article, #Spices for a Hindi one, seen with qwen3.5:2b), so they are not in the
            # article and were dropped. The key terms are checked to be in the article, in its
            # own language and script: make the missing hashtags from them.
            have = {t.casefold() for t in hashtags}
            extra = [t for t in normalize_hashtags(terms, limit=99) if t.casefold() not in have]
            hashtags += extra[:max(0, KEY_TERM_HASHTAGS - len(hashtags))]
        return hashtags[:MAX_HASHTAGS], terms[:MAX_KEY_TERMS]

    def _suggest(self, terms: list[str], own_code: str | None, cancel,
                 completions: list | None = None) -> list[dict]:
        """Result.SuggestedHashtags: the key terms as hashtags in the Bite's own language, then
        translated into each language of settings suggest.languages that is not the Bite's, by
        one short model call. A key term in Latin letters in a Bite in another script is labelled
        English, and the Bite's own language is then asked for too. A failed call leaves only the
        first part: suggestions are extras."""
        out: list[dict] = []
        seen: set[str] = set()

        def add(tags: list[str], code: str | None):
            for tag in tags:
                if tag.casefold() not in seen:
                    seen.add(tag.casefold())
                    out.append({"Hashtag": tag, "Language": code})

        own = LANGUAGES.get(own_code or "")
        foreign = False     # a key term not in the Bite's script: English terms in a Hindi Bite
        for term in terms:
            if own is not None and own.script != "latin" and written_in(term) == "latin":
                # "Sovereign Compute Infrastructure" in a Hindi Bite is an English tag, not a
                # Hindi one, and the Hindi tags are still to be asked for.
                add(normalize_hashtags([term]), "en")
                # Words, not an abbreviation or a name in capitals (FSSAI, ISO 22000): those
                # stay as written in every language, so there is nothing to translate.
                foreign = foreign or any(ch.islower() for ch in term)
            else:
                add(normalize_hashtags([term]), own_code)
        targets = [LANGUAGES[c] for c in self.settings.suggest.languages
                   if c in LANGUAGES and (c != own_code or foreign)]
        if not terms or not targets:
            return out
        keys = {lang.code: lang.name.casefold().replace(" ", "_") for lang in targets}
        schema = {"type": "object", "additionalProperties": False, "required": list(keys.values()),
                  "properties": {k: {"type": "array", "items": {"type": "string"},
                                     "minItems": len(terms), "maxItems": len(terms)} for k in keys.values()}}
        names = [lang.prompt_name for lang in targets]
        prompt = self.prompts.terms_translate.format(
            terms=json.dumps(terms, ensure_ascii=False),
            languages=", and into ".join(names),
            keys=json.dumps({k: ["..."] * len(terms) for k in keys.values()}, ensure_ascii=False),
            **self._placeholders())
        try:
            completion = self.client.complete([{"role": "user", "content": prompt}], schema=schema, cancel=cancel)
        except LlmError as e:
            if e.code == "cancelled":
                raise
            return out
        if completions is not None:
            completions.append(completion)
        data = parse_json_object(completion.text)
        for lang in targets:
            # A term the model left in another script (Hindi asked, Latin given) is not offered
            # as that language's; a name kept as written is the same tag and is skipped above.
            words = [w for w in string_list(data.get(keys[lang.code]))
                     if wrong_language(lang, lang.script, w) != "script"]
            add(normalize_hashtags(words, limit=99), lang.code)
        return out

    def _tags_only(self, prep, cancel) -> tuple[dict, Completion | None]:
        """Key terms and hashtags for an article used as its own Bite. A failure here is not the
        Bite's failure: it returns ({}, None) and the Bite goes out with the author's own tags."""
        messages = [{"role": "system", "content": self.system_prompt()},
                    {"role": "user", "content": f"{prep.prompt_text}\n\n"
                                                f"{self.prompts.tags_only.format(**self._placeholders())}"}]
        try:
            completion = self.client.complete(messages, schema=TAGS_ONLY_SCHEMA, cancel=cancel)
        except LlmError as e:
            if e.code == "cancelled":
                raise
            return {}, None
        data = parse_json_object(completion.text)
        return {"key_terms": data.get("key_terms"), "hashtags": data.get("hashtags"),
                "language": data.get("language")}, completion

    def _finish_sentence(self, text: str):
        """Drop an unfinished last sentence (at a word with an ellipsis if no sentence end is
        close enough)."""
        text = text.strip()
        if not text or text[-1] in SENTENCE_END:
            return truncate(text, max(1, self._len(text)))
        return self._cut(text, max(1, self._len(text) - 1))

    # -- the short path --------------------------------------------------------------------

    def original_if_short(self, article: Article):
        """The author's own text as the Bite when it already fits and the request asked for the
        one-paragraph format (`brief`) by name, else None: the default (Brief + Highlights) has
        a shape the original text does not, so the model writes it. Raises
        SummaryFailed("empty_article") for an article with no text, whatever the format."""
        prep = prepare(article.title, article.body, self.settings.input, article.body_format)
        if not prep.plain_body.strip():
            raise SummaryFailed("empty_article", "the article has no text to summarize")
        if (article.format or DEFAULT_FORMAT) != PARAGRAPH_FORMAT:
            return None
        body = " ".join(prep.plain_body.split())
        if self._len(body) > self.settings.limits.max_chars:
            return None
        headline_src = prep.title or body
        hcut = self._cut(headline_src, self.settings.limits.headline_max_chars)
        warnings = [{"Code": "headline_cut", "Values": []}] if prep.title and hcut.how != "none" else []
        return self._result(headline=hcut.text, summary=body, source="original", attempts=0,
                            fmt=PARAGRAPH_FORMAT,
                            hashtags=hashtags_in_text(prep.plain_body),
                            cut="none", input_truncated=False, warnings=warnings, completions=[],
                            model=None, prompt_version=None, language=resolve(None, prep.plain_body),
                            headline_source="author" if prep.title else "text")

    # -- the model path --------------------------------------------------------------------

    def summarize(self, article: Article, on_event: OnEvent | None = None,
                  cancel: threading.Event | None = None) -> BiteResult:
        emit = on_event or (lambda kind, data: None)
        short = self.original_if_short(article)
        if short is not None:
            # An Advanced Bite of a short article is its text too: it already has every fact.
            short = replace(short, Advanced=bool(article.advanced or article.include_facts))
            # The author's own text is the Bite; the model only finds its key terms and hashtags.
            emit("headline", {"Delta": short.Headline})
            emit("summary", {"Delta": short.Summary})
            prep = prepare(article.title, article.body, self.settings.input, article.body_format)
            tags, completion = self._tags_only(prep, cancel)
            if completion is None:
                return short
            hashtags, terms = self._tags(tags, f"{prep.title}\n{prep.plain_body}")
            lang = resolve(tags.get("language") if isinstance(tags.get("language"), str) else None,
                           prep.plain_body)
            suggested = self._suggest(terms, lang.code, cancel)
            return replace(short, Hashtags=hashtags, KeyTerms=terms, Attempts=1,
                           Language=lang.code, LanguageName=lang.name, SuggestedHashtags=suggested,
                           Model=self.settings.llm.name,
                           PromptVersion=self.prompts.version,
                           Timing={"TtftMs": completion.ttft_ms, "TotalMs": completion.total_ms,
                                   "PromptTokens": completion.prompt_tokens,
                                   "CompletionTokens": completion.completion_tokens})

        lim, retries = self.settings.limits, self.settings.retries
        fmt = get_format(article.format)
        advanced = bool(article.advanced or article.include_facts)   # asking for facts is Advanced
        budget = self.settings.input
        if advanced:
            budget = replace(budget, body_tokens=max(budget.body_tokens, self.settings.advanced.body_tokens))
        prep = prepare(article.title, article.body, budget, article.body_format)
        source_text = f"{prep.title}\n{prep.plain_body}"
        # The author's facts, only those that really are in the article (same check as the model's).
        include = [f.text for f in check_facts([], source_text, "", asked=article.include_facts)]
        # The Bite is in the article's own language: its script is what the Bite is checked against.
        expected_script = written_in(prep.plain_body)
        own = detect(prep.plain_body)
        # The author's title is the headline: the model is not asked for one.
        title = clean(prep.title, max_emoji=lim.max_emoji) if prep.title else ""
        ask_headline = not title
        messages = [{"role": "system", "content": self.system_prompt()},
                    {"role": "user", "content": f"{prep.prompt_text}\n\n"
                                                f"{self.format_prompt(fmt, advanced, include, headline=ask_headline, short_takeaway=article.add_takeaway)}"}]
        schema = fmt.schema(advanced=advanced, headline=ask_headline)
        extra = ({"max_tokens": self.settings.llm.max_tokens + self.settings.advanced.extra_output_tokens}
                 if advanced else {})
        completions: list[Completion] = []
        invalid_left, shorten_left = retries.invalid_output, retries.shorten
        lengthen_left, facts_left = retries.lengthen, (retries.facts if advanced else 0)
        language_left, repeats_left = retries.language, retries.repeats
        first_messages = messages
        penalty = None        # presence_penalty for the next call only (a looping answer's retry)
        repeated = 0
        article_len = self._len(prep.plain_body)

        def wrong_script(text: str) -> bool:
            """The Bite is clearly not in its article's language: another script (a Hindi or
            Tamil article summarized in English letters, or the reverse), or a Hinglish article
            summarized in English. A mixed or unknown script on either side is not judged."""
            return wrong_language(own, expected_script, text) is not None

        attempts, reason = 0, None
        # An answer that was fine but is being retried for something better (kind "short":
        # expand it; "facts": carry more of the article's figures). The retry is kept only if
        # it is better on that `measure`; else the answer (and the conversation) before it.
        fallback: dict | None = None
        tags: dict = {}       # what the model wrote for "facts", "key_terms" and "hashtags"
        while True:
            attempts += 1
            if attempts > 1:
                emit("reset", {"Attempt": attempts, "Reason": reason})
            if title:
                # The author's title, shown in the preview at once (again after a reset).
                emit("headline", {"Delta": self._cut(title, lim.headline_max_chars).text})
            reader = StreamReader(fmt)

            def on_delta(chunk: str, reader=reader):
                for name, delta in reader.feed(chunk):
                    emit(name, {"Text": delta} if name == "fact" else {"Delta": delta})

            # LlmError propagates: the job layer turns it into a failed job.
            completion = self.client.complete(messages, schema=schema, on_delta=on_delta,
                                              cancel=cancel, **extra,
                                              **({"presence_penalty": penalty} if penalty is not None else {}))
            penalty = None
            completions.append(completion)
            stopped_early = dropped_point = False
            answer_text = completion.text
            try:
                out = parse(completion.text, fmt, headline=ask_headline)
                tags = {"key_terms": out.key_terms or [], "hashtags": out.hashtags or [],
                        "facts": out.facts or [], "language": out.language}
                headline = clean(out.headline, max_emoji=lim.max_emoji)
                summary = self._compose(out.parts, fmt)
                repeated = fmt.repeated_points(out.parts, lambda piece: clean(piece, max_emoji=lim.max_emoji))
                if not summary:
                    raise OutputError("empty_field", "the model returned an empty summary")
            except OutputError as e:
                if fallback is None:
                    salvaged = self._salvage(completion, fmt) if completion.finish_reason == "length" else None
                    if salvaged:
                        # The model ran into llm.max_tokens mid-answer. Asking again would hit the
                        # same cap, so keep what it wrote, minus the unfinished sentence or point.
                        headline, summary, tags, state = salvaged
                        dropped_point = state == "dropped_point"
                        stopped_early = state != "complete"
                        break
                    if invalid_left > 0:
                        invalid_left -= 1
                        reason = "invalid_output"
                        continue
                    code = "empty_summary" if e.code == "empty_field" else "invalid_output"
                    raise SummaryFailed(code, e.message) from None
                # The retry failed: go on with the answer before it (checks below still apply).
                headline, summary, tags, answer_text, messages = fallback["answer"]
                fallback = None

            def measure():
                count = self._len(summary)
                if not advanced:
                    return count, [], [], [], None
                return (count, *self._fact_score(tags, headline, summary, source_text, include))

            count, facts, unused, wrong, score = measure()
            if fallback is not None:
                kind, first = fallback["kind"], fallback["measure"]
                better = (count > first if kind in ("short", "loop") else score < first if kind == "facts"
                          else not wrong_script(summary) and not wrong_script(headline))
                if not better:
                    # "expanded" but no longer, or "more facts" but no better: back to the
                    # answer before, which may still be retried for something else below.
                    headline, summary, tags, answer_text, messages = fallback["answer"]
                    count, facts, unused, wrong, score = measure()
                fallback = None

            def retry(why: str, prompt: str, kind: str | None = None, keep=None):
                nonlocal messages, reason, fallback
                reason = why
                if kind:
                    fallback = {"kind": kind, "measure": keep,
                                "answer": (headline, summary, tags, answer_text, messages)}
                messages = messages + [{"role": "assistant", "content": answer_text},
                                       {"role": "user", "content": prompt}]

            # The wrong language first: every other check would be about a text that is thrown away.
            drift = (wrong_language(own, expected_script, summary)
                     or (ask_headline and wrong_language(own, expected_script, headline)))
            if language_left > 0 and drift:
                # In another language than the article (a Hindi article full of English terms
                # summarized in English; a Hinglish one in English). Asked to fix it as a
                # follow-up, the model mostly repeats what it can see (seen live with both), so
                # start again from the article, with a reminder of its language added to the
                # original request. Kept only if it is no longer in the wrong language; if it
                # still is, the Bite is translated after the loop (_into_own_language).
                language_left -= 1
                language = describe(own, expected_script)
                reason = "wrong_language"
                fallback = {"kind": "language", "measure": True,
                            "answer": (headline, summary, tags, answer_text, messages)}
                request = first_messages[-1]
                messages = first_messages[:-1] + [{**request, "content": request["content"] + "\n\n"
                                                   + self.prompts.language_restart.format(
                                                       language=language, **self._placeholders())}]
                continue
            if repeats_left > 0 and repeated >= 2:
                # The model looped (the same point written again and again, seen with qwen3.5:2b
                # on Tamil and Bengali); the repeats were dropped, leaving a thin Bite. Start
                # again from the article - not as a follow-up to the looping answer - with a
                # presence penalty for this one call, and keep it only if it is longer.
                repeats_left -= 1
                reason = "repeated_points"
                fallback = {"kind": "loop", "measure": count,
                            "answer": (headline, summary, tags, answer_text, messages)}
                messages, penalty = first_messages, self.settings.llm.loop_presence_penalty
                continue
            if count > lim.max_chars and shorten_left > 0:
                shorten_left -= 1
                retry("too_long", self.prompts.shorten.format(char_count=count, **self._placeholders()))
                continue
            used = sum(1 for f in figure_facts(facts) if f.used)
            asked_missing = any(f.asked for f in unused)
            if advanced and facts_left > 0 and (wrong or asked_missing or used < self._facts_wanted(facts)):
                facts_left -= 1
                retry("missing_facts", self.prompts.facts_fix.format(
                    wrong_numbers=(f"These numbers are not in the article: {', '.join(wrong)}. "
                                   "Remove them or use the article's own figures.\n") if wrong else "",
                    missing_facts=("It leaves out these facts from the article:\n"
                                   + "".join(f"- {f.text}\n" for f in unused[:6])) if unused else "",
                    **self._placeholders()), "facts", score)
                continue
            # Expand only while the Bite is under half the article: past that, a short article
            # has little more to say and "more detail" would push the model to pad or invent.
            if count < lim.lengthen_below and 2 * count < article_len and lengthen_left > 0:
                lengthen_left -= 1
                retry("too_short", self.prompts.lengthen.format(char_count=count, **self._placeholders()),
                      "short", count)
                continue
            break

        unfinished = "none"
        if dropped_point:
            unfinished = "point"
        elif stopped_early:
            ended = self._finish_sentence(summary)
            summary, unfinished = ended.text, ended.how
        cut = self._fit(summary, fmt)
        summary = cut.text
        headline = title or headline or summary.replace(BULLET, " ")
        hcut = self._cut(headline, lim.headline_max_chars)
        headline = hcut.text
        if include and fmt.has_points:
            summary = self._add_asked_points(summary, headline, include, source_text)
        translated = self._into_own_language(own, expected_script, headline, summary, tags,
                                             ask_headline, emit, cancel, completions)
        if translated:
            headline, summary, translated_tags = translated
            if translated_tags:
                # The model's hashtags were in the Bite's wrong language too, so _tags drops
                # them (not in the article). Their translation is kept instead: worded as a
                # translation, it is often not in the article word for word either.
                tags = {**tags, "translated_hashtags": translated_tags}
            attempts += 1

        warnings: list[dict] = []
        hashtags, key_terms = self._tags(tags, source_text)
        language = resolve(tags.get("language"), prep.plain_body)
        suggested = self._suggest(key_terms, language.code, cancel, completions)
        facts = []
        if advanced:
            facts, unused, _, _ = self._fact_score(tags, headline, summary, source_text, include)
            if unused:
                warnings.append({"Code": "facts_left_out", "Values": [f.text for f in unused]})
        missing = numbers_not_in_source(f"{headline} {summary}", source_text)
        if missing:
            warnings.append({"Code": "number_not_in_source", "Values": missing})
        if title and hcut.how != "none":
            warnings.append({"Code": "headline_cut", "Values": []})
        for text in ((summary, headline) if ask_headline else (summary,)):
            why = wrong_language(own, expected_script, text)
            if why == "script":
                warnings.append({"Code": "script_mismatch", "Values": [expected_script, script_of(text)]})
                break
            if why == "english":
                warnings.append({"Code": "language_mismatch", "Values": [own.code, "en"]})
                break
        if cut.how != "none" or unfinished != "none":
            warnings.append({"Code": "summary_cut", "Values": [cut.how if cut.how != "none" else unfinished]})
        if stopped_early:
            warnings.append({"Code": "model_stopped_early", "Values": []})
        if prep.truncated:
            warnings.append({"Code": "input_truncated", "Values": []})

        return self._result(headline=headline, summary=summary, source="model", attempts=attempts,
                            cut=cut.how if cut.how != "none" else unfinished, input_truncated=prep.truncated, warnings=warnings,
                            completions=completions, model=self.settings.llm.model,
                            prompt_version=self.prompts.version, fmt=fmt.id,
                            hashtags=hashtags, key_terms=key_terms, advanced=advanced,
                            facts=[f.as_dict() for f in facts],
                            language=language, suggested=suggested,
                            headline_source="author" if title else "model")
