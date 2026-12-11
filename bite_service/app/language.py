"""Which language an article - and so its Bite - is in.

A Bite is always written in its article's own language, whatever that language is: it is a
summary, never a translation.

The service checks a Bite's SCRIPT (app/textlen.script_of), not its language: a 2B model that
drifts into the wrong language nearly always drifts into the wrong script (Hindi article ->
English Bite), and a script is certain where a language guess is not. `detect` adds a light
guess inside a script, for the two pairs BONC sees - Hindi/Marathi (both Devanagari) and
English/Hinglish (both Latin) - so a prompt can name the language and a result can report it.
The one drift inside a script that is checked is Hinglish -> English (`wrong_language`).
"""
from __future__ import annotations

from dataclasses import dataclass

import regex

from app.textlen import SCRIPT_NAMES, SCRIPTS, script_of


@dataclass(frozen=True)
class Language:
    code: str       # what a result reports (Result.Language)
    name: str       # in English, for prompts
    native: str     # in its own script
    script: str     # a textlen.script_of id: what a Bite in this language must be written in

    @property
    def prompt_name(self) -> str:
        """How a prompt names it: "Tamil, written in Tamil script"."""
        if self.code == "hi-Latn":
            return "Hinglish (Hindi written in Latin letters, the way the article does)"
        if self.script == "latin":
            return self.name
        return f"{self.name}, written in {SCRIPT_NAMES[self.script]} script"


LANGUAGES: dict[str, Language] = {lang.code: lang for lang in [
    Language("en", "English", "English", "latin"),
    Language("hi", "Hindi", "हिन्दी", "devanagari"),
    Language("hi-Latn", "Hinglish", "Hinglish", "latin"),
    Language("mr", "Marathi", "मराठी", "devanagari"),
    Language("bn", "Bengali", "বাংলা", "bengali"),
    Language("gu", "Gujarati", "ગુજરાતી", "gujarati"),
    Language("pa", "Punjabi", "ਪੰਜਾਬੀ", "gurmukhi"),
    Language("or", "Odia", "ଓଡ଼ିଆ", "oriya"),
    Language("ta", "Tamil", "தமிழ்", "tamil"),
    Language("te", "Telugu", "తెలుగు", "telugu"),
    Language("kn", "Kannada", "ಕನ್ನಡ", "kannada"),
    Language("ml", "Malayalam", "മലയാളം", "malayalam"),
    Language("ur", "Urdu", "اردو", "arabic"),
]}

# Scripts only one language in LANGUAGES is written in.
_BY_SCRIPT = {"bengali": "bn", "gujarati": "gu", "gurmukhi": "pa", "oriya": "or", "tamil": "ta",
              "telugu": "te", "kannada": "kn", "malayalam": "ml"}

# Frequent function words, for the guesses inside a script. Whole words only.
_HINDI = frozenset("है हैं और का की के में से को ने था थे थी भी नहीं यह वह लिए पर".split())
_MARATHI = frozenset("आहे आहेत आणि च्या मध्ये नाही होते केले त्यांनी आम्ही हे ते साठी व".split())
_ENGLISH = frozenset("the and of to in is are was were for with on that this from by at our we".split())
_HINGLISH = frozenset("hai hain ka ki ke mein ne aur se ko kar tha thi nahi bhi hum humne "
                      "apne liye raha rahe gaya diya kiya".split())
_URDU_LETTERS = frozenset("ٹڈڑںےھہ")
_WORDS = regex.compile(r"[\p{L}\p{M}]+")


def detect(text: str) -> Language | None:
    """The language of `text`, when it is one of LANGUAGES and the guess is safe; else None
    (another language, mixed scripts, or too little text to tell)."""
    script = script_of(text)
    if script in _BY_SCRIPT:
        return LANGUAGES[_BY_SCRIPT[script]]
    if script == "arabic":
        return LANGUAGES["ur"] if any(ch in _URDU_LETTERS for ch in text) else None
    if script not in ("devanagari", "latin"):
        return None
    words = [w.casefold() for w in _WORDS.findall(text)]
    if script == "devanagari":
        hi, mr = sum(w in _HINDI for w in words), sum(w in _MARATHI for w in words)
        return LANGUAGES["mr" if mr > hi else "hi"]
    en, hing = sum(w in _ENGLISH for w in words), sum(w in _HINGLISH for w in words)
    if hing >= 2 and hing >= 0.6 * en:
        return LANGUAGES["hi-Latn"]
    return LANGUAGES["en"] if en else None


def reads_as_english(text: str) -> bool:
    """`text` is plainly English rather than Hinglish: several English function words and hardly
    any Hindi ones. The one language drift the script check cannot see (both are Latin letters):
    qwen3.5:2b sometimes summarizes a Hinglish post in English. Strict on purpose - a Hinglish
    Bite full of English business words ("turnover", "clients") must not count."""
    words = [w.casefold() for w in _WORDS.findall(text)]
    en, hing = sum(w in _ENGLISH for w in words), sum(w in _HINGLISH for w in words)
    return en >= 3 and 4 * hing <= en


def wrong_language(lang: Language | None, script: str, text: str) -> str | None:
    """Why `text` is not in the language of an article in `script` that `detect` gave `lang`
    for: "script" (another script than the article's), "english" (a Hinglish article's Bite in
    English), or None. A mixed or unknown script on either side is not judged."""
    own = script_of(text)
    if script in SCRIPTS and own in SCRIPTS and own != script:
        return "script"
    if lang is not None and lang.code == "hi-Latn" and reads_as_english(text):
        return "english"
    return None


def describe(lang: Language | None, script: str) -> str:
    """How a prompt names the language of a text in `script` that `detect` gave `lang` for."""
    if lang is not None:
        return lang.prompt_name
    if script in SCRIPT_NAMES:
        return f"the article's own language, written in {SCRIPT_NAMES[script]} script"
    return "the article's own language"
