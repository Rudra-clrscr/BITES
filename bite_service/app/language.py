"""Which language an article - and so its Bite - is in.

A Bite is always written in its article's own language, whatever that language is: it is a
summary, never a translation. Translating a finished Bite is a separate request the user makes
(POST /v1/bite/translate, Summarizer.translate), into one of LANGUAGES.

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

from app.textlen import SCRIPT_NAMES, SCRIPTS, written_in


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
        if self.code == "ja":
            return "Japanese, written in kanji and kana"
        if self.code == "zh":
            return "Chinese, written in Han script"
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
    Language("es", "Spanish", "Español", "latin"),
    Language("fr", "French", "Français", "latin"),
    Language("de", "German", "Deutsch", "latin"),
    Language("nl", "Dutch", "Nederlands", "latin"),
    Language("da", "Danish", "Dansk", "latin"),
    Language("it", "Italian", "Italiano", "latin"),
    Language("af", "Afrikaans", "Afrikaans", "latin"),
    Language("ja", "Japanese", "日本語", "cjk"),
    Language("ko", "Korean", "한국어", "hangul"),
    Language("zh", "Chinese", "中文", "cjk"),
    Language("ar", "Arabic", "العربية", "arabic"),
]}

# Scripts only one language in LANGUAGES is written in.
_BY_SCRIPT = {"bengali": "bn", "gujarati": "gu", "gurmukhi": "pa", "oriya": "or", "tamil": "ta",
              "telugu": "te", "kannada": "kn", "malayalam": "ml", "hangul": "ko"}

# Frequent function words, for the guesses inside a script. Whole words only.
_HINDI = frozenset("है हैं और का की के में से को ने था थे थी भी नहीं यह वह लिए पर".split())
_MARATHI = frozenset("आहे आहेत आणि च्या मध्ये नाही होते केले त्यांनी आम्ही हे ते साठी व".split())
_ENGLISH = frozenset("the and of to in is are was were for with on that this from by at our we".split())
_HINGLISH = frozenset("hai hain ka ki ke mein ne aur se ko kar tha thi nahi bhi hum humne "
                      "apne liye raha rahe gaya diya kiya".split())
# Words in other supported Latin languages that are not English/Hinglish, so shared short words
# ("in", "on", "is", "we", "for") do not misclassify German/Dutch/French/etc. as English.
_OTHER_LATIN = frozenset(
    "en un une dans pour avec sont nous vous cette été être avoir mais très "
    "una pero más sobre entre también desde está están tiene tienen "
    "und das ein eine einer einen einem mit für auf von zu sind nicht auch über bei aus nach wird werden haben hatte durch sich wir "
    "het een voor zijn worden ook maar door uit bij naar deze hebben heeft aan werd niet hun "
    "og det på ved fra eller ikke blev "
    "il gli che sono della delle dei nel nella sul anche più hanno stato stata questo questa "
    "vir nie hulle deur hierdie".split()
)
_URDU_LETTERS = frozenset("ٹڈڑںےھہ")
_ARABIC = frozenset("في على إلى أن هذا هذه التي الذي مع عن هو هي كما أو بين قد تم لقد إن".split())
_WORDS = regex.compile(r"[\p{L}\p{M}]+")


def _has_kana(text: str) -> bool:
    return any(0x3040 <= ord(ch) <= 0x30FF for ch in text)


def detect(text: str) -> Language | None:
    """The language of `text`, when it is one of LANGUAGES and the guess is safe; else None
    (another language, mixed scripts, or too little text to tell)."""
    script = written_in(text)
    if script in _BY_SCRIPT:
        return LANGUAGES[_BY_SCRIPT[script]]
    if script == "cjk":
        return LANGUAGES["ja" if _has_kana(text) else "zh"]
    if script == "arabic":
        if any(ch in _URDU_LETTERS for ch in text):
            return LANGUAGES["ur"]
        words = [w.casefold() for w in _WORDS.findall(text)]
        if "ة" in text or any(w in _ARABIC for w in words):
            return LANGUAGES["ar"]
        return None
    if script not in ("devanagari", "latin"):
        return None
    words = [w.casefold() for w in _WORDS.findall(text)]
    if script == "devanagari":
        hi, mr = sum(w in _HINDI for w in words), sum(w in _MARATHI for w in words)
        return LANGUAGES["mr" if mr > hi else "hi"]
    en, hing = sum(w in _ENGLISH for w in words), sum(w in _HINGLISH for w in words)
    if hing >= 2 and hing >= 0.6 * en:
        return LANGUAGES["hi-Latn"]
    other = sum(w in _OTHER_LATIN for w in words)
    return LANGUAGES["en"] if en and en > other else None


def reads_as_english(text: str) -> bool:
    """`text` is plainly English rather than Hinglish: several English function words and hardly
    any Hindi ones. The one language drift the script check cannot see (both are Latin letters):
    qwen3.5:2b sometimes summarizes a Hinglish post in English. Strict on purpose - a Hinglish
    Bite full of English business words ("turnover", "clients") must not count."""
    words = [w.casefold() for w in _WORDS.findall(text)]
    en, hing = sum(w in _ENGLISH for w in words), sum(w in _HINGLISH for w in words)
    return en >= 3 and 4 * hing <= en


def lacks_hindi(text: str) -> bool:
    """A text long enough to tell that has hardly any Hindi function words ("hai", "mein",
    "ke"): it is not Hinglish. For a translation INTO Hinglish, where anything else is wrong."""
    words = [w.casefold() for w in _WORDS.findall(text)]
    return len(words) >= 12 and sum(w in _HINGLISH for w in words) < 2


def wrong_language(lang: Language | None, script: str, text: str) -> str | None:
    """Why `text` is not in the language of an article in `script` that `detect` gave `lang`
    for: "script" (another script than the article's), "english" (a Hinglish article's Bite in
    English), or None. A mixed or unknown script on either side is not judged."""
    own = written_in(text)
    if script in SCRIPTS and own in SCRIPTS and own != script:
        return "script"
    if lang is not None and lang.code == "hi-Latn" and reads_as_english(text):
        return "english"
    return None


# Languages outside LANGUAGES that the MODEL may name for an article (resolve): their code, so a
# result can carry one. Not translation targets.
_OTHER_CODES = {
    "assamese": "as", "indonesian": "id", "kashmiri": "ks", "konkani": "kok", "maithili": "mai",
    "malay": "ms", "nepali": "ne", "persian": "fa", "portuguese": "pt", "russian": "ru",
    "sanskrit": "sa", "sindhi": "sd", "sinhala": "si", "swahili": "sw", "thai": "th",
    "turkish": "tr", "vietnamese": "vi",
}
# The same languages by their own names, as the model sometimes writes them ("portugues").
_OTHER_ALIASES = {"portugues": "portuguese", "português": "portuguese",
                  "bahasa indonesia": "indonesian", "farsi": "persian", "nepali bhasa": "nepali"}
_ALIASES = {"francais": "fr", "espanol": "es"}
_NAME = regex.compile(r"^[\p{L}][\p{L} ()'-]{0,39}$")


@dataclass(frozen=True)
class Detected:
    code: str | None    # LANGUAGES code, an ISO 639 code from _OTHER_CODES, or None
    name: str | None    # in English, for display: "Hindi", "Hinglish", "French"


def find(value: str | None) -> Language | None:
    """A language of LANGUAGES by its code ("ta", "hi-Latn"), English name ("Tamil") or own
    name ("தமிழ்"), any case; else None."""
    key = " ".join((value or "").split()).casefold()
    if not key:
        return None
    if key in _ALIASES:
        return LANGUAGES[_ALIASES[key]]
    for lang in LANGUAGES.values():
        if key in (lang.code.casefold(), lang.name.casefold(), lang.native.casefold()):
            return lang
    return None


def resolve(model_name: str | None, text: str) -> Detected:
    """The language of `text`, from the service's own detection (`detect`) and the language the
    model named for it. Detection wins when it can tell: it is certain where a 2B model's guess
    is not. The model's name fills in what detection cannot tell (French, Spanish, a Latin
    article that is neither English nor Hinglish), but never against the script: a Tamil-script
    article is not "Hindi", whatever the model says."""
    own = detect(text)
    if own is not None:
        return Detected(own.code, own.name)
    name = " ".join((model_name or "").split()).strip(" .")
    if not _NAME.match(name):
        return Detected(None, None)
    script = written_in(text)
    lang = find(name)
    if lang is not None:
        if script == "latin" and lang.code in ("en", "hi", "hi-Latn"):
            # `detect` reports English or Hinglish as soon as it sees their common words; it saw
            # none, so the model's "English" / "Hinglish" is a guess with nothing behind it
            # (qwen3.5:2b called a French article "Hinglish").
            return Detected(None, None)
        if lang.script == script or script not in SCRIPTS:
            return Detected(lang.code, lang.name)
        # Right language, other script: "Hindi" for Latin letters is Hinglish.
        twin = next((l for l in LANGUAGES.values()
                     if l.code.split("-")[0] == lang.code.split("-")[0] and l.script == script), None)
        return Detected(twin.code, twin.name) if twin else Detected(None, None)
    key = _OTHER_ALIASES.get(name.casefold(), name.casefold())
    if key in _OTHER_CODES:
        return Detected(_OTHER_CODES[key], key.title())
    return Detected(None, name.title())


def catalog() -> list[dict]:
    """The languages a Bite can be translated into, for a picker (GET /v1/bite/languages)."""
    return [{"Code": l.code, "Name": l.name, "Native": l.native, "Script": l.script}
            for l in LANGUAGES.values()]


def describe(lang: Language | None, script: str) -> str:
    """How a prompt names the language of a text in `script` that `detect` gave `lang` for."""
    if lang is not None:
        return lang.prompt_name
    if script in SCRIPT_NAMES:
        return f"the article's own language, written in {SCRIPT_NAMES[script]} script"
    return "the article's own language"
