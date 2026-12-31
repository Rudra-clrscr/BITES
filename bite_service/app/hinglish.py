"""Hindi in Devanagari, written again in Latin letters the way Hinglish is typed.

The translation model (app/translate.py) writes Hindi only in Devanagari: asked for Hinglish or
"Latin letters" it wrote Devanagari or Latin, the language (31 Dec 2026). So a translation into
Hinglish is the translation model's Hindi, in the everyday style that keeps English words
("जल्दी से टेस्टिंग शुरू करें"), and this module writes it in Latin letters:

    1. Everyday words are written the way people type them: है -> hai, में -> mein (WORDS).
    2. Any other word letter by letter, dropping the "a" Hindi does not say: घटने -> ghatne,
       बदलकर -> badalkar (the schwa rule, `_drop_schwa`).
    3. A word that is an English word written as it sounds goes back to its English spelling:
       लाइटिंग -> lighting, सप्लायर्स -> suppliers, फिटिंगों -> fittings. Its consonants are
       compared with those of the English words of the Bite being translated and of a list of
       business words (LOANWORDS); a name of the Bite keeps its own spelling (शर्मा -> Sharma).

Words already in Latin letters (GreenPack, LED, FY26) and figures are kept as they are.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Written as people type them in Hinglish, not letter by letter.
WORDS = {
    "है": "hai", "हैं": "hain", "हूँ": "hoon", "हूं": "hoon", "में": "mein", "मैं": "main", "नहीं": "nahi",
    "और": "aur", "कि": "ki", "की": "ki", "के": "ke", "को": "ko", "से": "se", "का": "ka", "ने": "ne",
    "यह": "yeh", "ये": "ye", "वह": "woh", "वे": "woh", "वो": "woh", "भी": "bhi", "तक": "tak", "पर": "par",
    "एक": "ek", "हो": "ho", "कर": "kar", "करें": "karein", "करे": "kare", "करना": "karna", "करते": "karte",
    "करती": "karti", "करता": "karta", "किया": "kiya", "रहे": "rahe", "रही": "rahi", "रहा": "raha",
    "गया": "gaya", "गई": "gayi", "गयी": "gayi", "गए": "gaye", "गये": "gaye", "जाएंगे": "jayenge",
    "जाएँगे": "jayenge", "जाएगा": "jayega", "जाएगी": "jayegi", "जाता": "jata", "जाती": "jati", "जाते": "jate",
    "लिए": "liye", "साथ": "saath", "बाद": "baad", "अब": "ab", "कैसे": "kaise", "क्या": "kya", "क्यों": "kyon",
    "जो": "jo", "था": "tha", "थी": "thi", "थीं": "thi", "थे": "the", "टन": "ton", "हम": "hum", "आप": "aap", "उनके": "unke",
    "उनकी": "unki", "उनका": "unka", "उसके": "uske", "उसकी": "uski", "इसके": "iske", "इसकी": "iski",
    "इसमें": "isme", "अपने": "apne", "अपना": "apna", "अपनी": "apni", "साल": "saal", "सालों": "saalon",
    "लोग": "log", "लोगों": "logon", "बहुत": "bahut", "ज़्यादा": "zyada", "ज्यादा": "zyada", "कम": "kam",
    "सबसे": "sabse", "हर": "har", "दो": "do", "तीन": "teen", "चार": "chaar", "पाँच": "paanch",
    "पांच": "paanch", "ताकि": "taaki", "जब": "jab", "तब": "tab", "लेकिन": "lekin", "या": "ya",
    "वाला": "wala", "वाली": "wali", "वाले": "wale", "रुपये": "rupaye", "रुपए": "rupaye", "करोड़": "crore",
    "लाख": "lakh", "प्रति": "prati", "अभी": "abhi", "सिर्फ": "sirf", "सिर्फ़": "sirf", "यहाँ": "yahan",
    "वहाँ": "wahan", "कभी": "kabhi", "सभी": "sabhi", "कोई": "koi", "कुछ": "kuch", "बड़ा": "bada",
    "बड़ी": "badi", "बड़े": "bade", "नया": "naya", "नई": "nayi", "नए": "naye", "पहले": "pehle",
    "दूसरा": "doosra", "दूसरी": "doosri", "शुरू": "shuru", "हफ्ते": "hafte", "हफ़्ते": "hafte", "रात": "raat",
    "दिन": "din", "आज": "aaj", "कल": "kal", "हाँ": "haan", "जी": "ji", "तो": "to", "ही": "hi",
    "बाजार": "bazaar", "बाज़ार": "bazaar", "भारतीय": "Bhartiya", "भारत": "Bharat",
    # short English words, too short to match by their sounds (कार is car, कर is "do")
    "कार": "car", "कारों": "cars", "टीम": "team", "फोन": "phone", "फ़ोन": "phone", "ऐप": "app",
    "डेटा": "data", "डाटा": "data", "सेट": "set", "प्लान": "plan", "ऑर्डर": "order", "ऑर्डरों": "orders",
    "बजट": "budget", "कंपनी": "company", "कंपनियों": "companies", "कंपनियां": "companies",
    "कंपनियाँ": "companies", "जॉब": "job", "बॉस": "boss", "शॉप": "shop", "बिल": "bill", "फंड": "fund", "लोन": "loan",
    # months and places: no English text to take their spelling from when the Bite is in Hindi
    "जनवरी": "January", "फरवरी": "February", "फ़रवरी": "February", "मार्च": "March", "अप्रैल": "April",
    "मई": "May", "जून": "June", "जुलाई": "July", "अगस्त": "August", "सितंबर": "September",
    "सितम्बर": "September", "अक्टूबर": "October", "नवंबर": "November", "नवम्बर": "November",
    "दिसंबर": "December", "दिसम्बर": "December", "पुणे": "Pune", "मुंबई": "Mumbai", "दिल्ली": "Delhi",
    "बेंगलुरु": "Bengaluru", "बेंगलुरू": "Bengaluru", "चेन्नई": "Chennai", "कोलकाता": "Kolkata",
    "हैदराबाद": "Hyderabad", "अहमदाबाद": "Ahmedabad", "जयपुर": "Jaipur", "सूरत": "Surat",
    "लखनऊ": "Lucknow", "नागपुर": "Nagpur", "इंदौर": "Indore", "इंडिया": "India",
    "केन्या": "Kenya", "अमेरिका": "America", "चीन": "China", "जापान": "Japan", "दुबई": "Dubai",
    "सिंगापुर": "Singapore", "यूके": "UK", "जर्मनी": "Germany", "नेपाल": "Nepal", "बांग्लादेश": "Bangladesh",
    "श्रीलंका": "Sri Lanka", "अफ्रीका": "Africa", "यूरोप": "Europe", "सऊदी": "Saudi", "रूस": "Russia",
    # abbreviations written letter by letter
    "एलईडी": "LED", "एआई": "AI", "आईटी": "IT", "सीईओ": "CEO", "जीएसटी": "GST", "एमएसएमई": "MSME",
    "यूएई": "UAE", "यूएस": "US", "ईवी": "EV", "पीएम": "PM", "जीडीपी": "GDP", "आईपीओ": "IPO",
}

# English words that business Hindi writes as they sound. The English words of the Bite being
# translated are added to these for each translation.
LOANWORDS = """
account accounts app apps bank banks industries battery brand budget business car cars card cash centre chain
city client clients company companies container cost customer customers data deal deals delivery
demand design digital director discount dealer dealers engineer equipment event export exports factory
fitting fittings fund funding growth headlamp headlamps import imports industry internet investor
investors labour launch lighting loan logistics machine machines manager market marketing meeting
model models network office online order orders packaging partner payment phone plan plant plants
platform playbook policy price product products profit project quality quote quotation report
retail sales sample samples scheme sector service services share shop site software staff standard
startup startups stock store supplier suppliers supply system team technology testing training
truck trucks update user users warehouse zone zones bulb bulbs lamp lamps solar motor sensor
sensors picking setup online offline target video brand marketplace
""".split()

_NUKTA = "\u093c"
_VIRAMA = "\u094d"
_PRECOMPOSED = {"\u0958": "क\u093c", "\u0959": "ख\u093c", "\u095a": "ग\u093c", "\u095b": "ज\u093c",
                "\u095c": "ड\u093c", "\u095d": "ढ\u093c", "\u095e": "फ\u093c", "\u095f": "य\u093c"}
# consonant -> (as typed, its sound class for matching English words; "" = left out of it)
_CONS = {
    "क": ("k", "k"), "ख": ("kh", "k"), "ग": ("g", "g"), "घ": ("gh", "g"), "ङ": ("n", "n"),
    "च": ("ch", "C"), "छ": ("chh", "C"), "ज": ("j", "j"), "झ": ("jh", "j"), "ञ": ("n", "n"),
    # ट ड (said with the tongue back) are how Hindi writes an English t and d: मार्केट, मॉडल.
    # त द are Hindi's own t and d (स्त्री, ख़रीद), kept apart so they never match English.
    "ट": ("t", "T"), "ठ": ("th", "T"), "ड": ("d", "D"), "ढ": ("dh", "D"), "ण": ("n", "n"),
    "त": ("t", "t"), "थ": ("th", "t"), "द": ("d", "d"), "ध": ("dh", "d"), "न": ("n", "n"),
    "प": ("p", "p"), "फ": ("ph", "f"), "ब": ("b", "b"), "भ": ("bh", "b"), "म": ("m", "m"),
    "य": ("y", ""), "र": ("r", "r"), "ल": ("l", "l"), "व": ("v", "v"), "श": ("sh", "S"),
    "ष": ("sh", "S"), "स": ("s", "s"), "ह": ("h", ""), "ळ": ("l", "l"),
    "क\u093c": ("q", "k"), "ख\u093c": ("kh", "k"), "ग\u093c": ("gh", "g"), "ज\u093c": ("z", "j"),
    "ड\u093c": ("r", "r"), "ढ\u093c": ("rh", "r"), "फ\u093c": ("f", "f"), "य\u093c": ("y", ""),
}
_VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e",
           "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
_SIGNS = {"\u093e": "aa", "\u093f": "i", "\u0940": "ee", "\u0941": "u", "\u0942": "oo", "\u0943": "ri",
          "\u0947": "e", "\u0948": "ai", "\u094b": "o", "\u094c": "au", "\u0949": "o", "\u0945": "e"}
_NASAL = {"\u0902", "\u0901"}          # anusvara, chandrabindu
_VISARGA = "\u0903"
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_SENTENCE = re.compile(r"(^|[.!?]\s+|\n\W*)([a-z])", re.M)
_DEVANAGARI_WORD = re.compile(r"[\u0900-\u0963\u0966-\u097f]+")


class _Unit:
    __slots__ = ("typed", "sound", "vowel", "nasal", "cluster")

    def __init__(self, typed: str, sound: str, vowel: str | None):
        self.typed, self.sound, self.vowel = typed, sound, vowel   # vowel None: the inherent "a"
        self.nasal = False
        self.cluster = False      # followed by a virama: the first consonant of a cluster


def _units(word: str) -> list[_Unit]:
    for k, v in _PRECOMPOSED.items():
        word = word.replace(k, v)
    word = word.replace("ज्ञ", "\ue000")     # ज्ञ is said "gy"
    units: list[_Unit] = []
    i = 0
    while i < len(word):
        ch = word[i]
        if i + 1 < len(word) and word[i + 1] == _NUKTA and ch + _NUKTA in _CONS:
            ch = ch + _NUKTA
            i += 1
        if ch == "\ue000":
            units.append(_Unit("gy", "g", None))
        elif ch in _CONS:
            units.append(_Unit(*_CONS[ch], None))
        elif ch in _VOWELS:
            units.append(_Unit("", "", _VOWELS[ch]))
        elif ch in _SIGNS and units:
            units[-1].vowel = _SIGNS[ch]
        elif ch == _VIRAMA and units:
            units[-1].vowel, units[-1].cluster = "", True
        elif ch in _NASAL and units:
            units[-1].nasal = True
        elif ch == _VISARGA and units:
            units.append(_Unit("h", "", ""))
        i += 1
    return units


def _drop_schwa(units: list[_Unit]) -> None:
    """The inherent "a" Hindi does not say: at the end of a word (but not after a cluster:
    मित्र is mitra) and between a vowel-consonant and a consonant-vowel, from the right (कहते
    kahte, बदलकर badalkar)."""
    def says_vowel(u: _Unit) -> bool:
        return u.vowel != ""

    n = len(units)
    # the last "a" is said after a cluster ending in r, y or v (मित्र mitra, वाक्य vaakya), and
    # in -iya (भारतीय); not after other clusters (प्रोडक्ट prodakt, बल्ब balb)
    keep = n > 1 and units[-2].cluster and units[-1].typed in ("r", "y", "v")
    keep = keep or (n > 1 and units[-1].typed == "y" and units[-2].vowel in ("i", "ee"))
    if n > 1 and units[-1].vowel is None and units[-1].typed and not keep:
        units[-1].vowel = ""
    for k in range(n - 2, 0, -1):
        u = units[k]
        if u.vowel is None and u.typed and not u.nasal and says_vowel(units[k - 1]) \
                and says_vowel(units[k + 1]) and units[k + 1].typed:
            u.vowel = ""


def _typed(units: list[_Unit]) -> str:
    """The word as typed: a long vowel doubled only in the first syllable (kaam, laagat, but
    nirmata, raha), the way Hinglish is usually written."""
    out, syllable = [], 0
    for i, u in enumerate(units):
        v = "a" if u.vowel is None else u.vowel
        if v:
            syllable += 1
            if syllable > 1 and v in ("aa", "ee", "oo"):
                v = {"aa": "a", "ee": "i", "oo": "u"}[v]
            if v == "ee" and i == len(units) - 1:
                v = "i"
        if not u.typed and v == "e" and i > 0 and units[i - 1].vowel != "":
            v = "ye"                  # ए after a vowel: कमाए kamaye, आए aaye
        if u.nasal:
            nxt = units[i + 1].typed[:1] if i + 1 < len(units) else ""
            v = (v or "a") + ("m" if nxt in ("p", "b", "m") else "n")    # कंपनी kampni
        out.append(u.typed + v)
    return "".join(out)


def _sound(units: list[_Unit]) -> str:
    """The word's consonants as sound classes, for matching it with an English word."""
    out = []
    for i, u in enumerate(units):
        sound = "s" if u.typed == "z" and i == len(units) - 1 else u.sound   # इंडस्ट्रीज़: a plural's -s
        if sound and (not out or out[-1] != sound):
            out.append(sound)
        if u.nasal and (not out or out[-1] != "n"):
            out.append("n")
    return "".join(out)


_EN_RULES = [(r"tion|sion", "Sn"), (r"ture", "Cr"), (r"igh", "i"), (r"ph", "f"), (r"ck", "k"), (r"qu", "k"),
             (r"q", "k"), (r"x", "ks"), (r"c(?=[eiy])", "s"), (r"c", "k"), (r"dg(?=[eiy])", "j"),
             (r"(?<!n)g(?=[eiy])", "j"), (r"th", "\u03b8"), (r"sh", "S"),
             (r"ch", "C"), (r"w", "v"), (r"z", "j"), (r"m(?=[pb])", "n"), (r"([bcdfgjklmnprstvS])\1", r"\1")]


def english_sound(word: str) -> str:
    """An English word's consonants as the same sound classes (`_sound`): lighting -> ltng."""
    w = word.casefold()
    for pattern, sub in _EN_RULES:
        w = re.sub(pattern, sub, w)
    # an English t and d are Hindi's ट ड (T D); its th is Hindi's थ (t)
    w = w.replace("t", "T").replace("d", "D").replace("\u03b8", "t")
    w = re.sub(r"[^bdfgjklmnprstvSCTD]", "", w)
    return re.sub(r"(.)\1+", r"\1", w)


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class Vocabulary:
    """The English words a Hindi word written as it sounds can go back to: LOANWORDS, and the
    words of the text being translated, which keep their own spelling (names: Sharma, Pune)."""

    def __init__(self, source_text: str = ""):
        self.by_sound: dict[str, list[str]] = {}
        self.names: set[str] = set()      # names of the Bite: Sharma, Pune, Tata, Logistics
        self.source: set[str] = set()
        loan = set(LOANWORDS)
        small = {w for w in re.findall(r"[A-Za-z]+", source_text or "") if w.islower()}
        for line in (source_text or "").split("\n"):
            for i, m in enumerate(re.finditer(r"[A-Za-z][A-Za-z'-]*[A-Za-z]", line)):
                w = m.group(0)
                if len(w) < 3:
                    continue              # "at", "to": they match Hindi words (हट)
                self.source.add(w)
                self._add(w)
                # capitalised, and never written small: a name. At the start of a sentence
                # only if it is not an everyday word ("Suppliers say", "Walk the site").
                if w[0].isupper() and not w.isupper() and w.casefold() not in small \
                        and (i > 0 or (w.casefold() not in loan and w.casefold() not in _EVERYDAY)):
                    self.names.add(w)
        for w in LOANWORDS:
            self._add(w)

    def _add(self, word: str) -> None:
        key = english_sound(word)
        if key and word not in self.by_sound.setdefault(key, []):
            self.by_sound[key].append(word)

    def match(self, typed: str, sound: str) -> str | None:
        """The English word `typed` (as it sounds, its consonants `sound`) is, or None."""
        # A name of the Bite first: an Indian name is written with Hindi's own t and d as
        # often as not (मारुति Maruti), so either t matches.
        soft = sound.replace("T", "t").replace("D", "d")
        for name in self.names:
            key = english_sound(name).replace("T", "t").replace("D", "d")
            if key == soft and SequenceMatcher(None, typed, name.casefold()).ratio() >= (0.6 if len(key) >= 3 else 0.75):
                return name
        best, best_score, best_exact = None, 0.0, False
        for key, words in sorted(self.by_sound.items(), key=lambda kv: kv[0] != sound):
            if key == sound:
                close = True
            elif len(sound) >= 4 and _distance(key, sound) <= 1:
                close = None          # one sound apart: only if the letters are alike too
            else:
                continue
            if close is None and best is not None and best_exact:
                continue              # a word with exactly its sounds wins (पैकेजिंग packaging)
            # ट or ड: how Hindi writes an English t or d, so very likely an English word
            loan = close and ("T" in sound or "D" in sound)
            for w in words:
                score = SequenceMatcher(None, typed, w.casefold()).ratio()
                if len(sound) < 3 and score < (0.6 if loan else 0.75 if w in self.names else 0.8):
                    continue          # two consonants match too many Hindi words (कर, मांग)
                if len(sound) < 2 and w not in self.names:
                    continue          # one: only a name of the Bite (टाटा, Tata)
                if close is None and score < 0.7:
                    continue
                if score < (0.3 if loan and len(sound) >= 3 else 0.45):
                    continue          # भीतर is not battery, though both are b-t-r (वॉटेज is wattage)
                if w in self.source:
                    score += 0.01     # the Bite's own spelling first: Logistics, not logistics
                if score > best_score:
                    best, best_score, best_exact = w, score, bool(close)
        if best is None:
            best = self._start(sound)
        if best is None:
            return None
        # a name keeps its capitals (Sharma, Logistics); any other word is written small,
        # though the Bite had it at the start of a sentence ("Suppliers say...")
        return best if best in self.names or best.isupper() else best.casefold()

    def _start(self, sound: str) -> str | None:
        """A word of the Bite this one starts with, with at most two sounds more: the model's own
        plural of an English word (बलबूंदें for bulbs). The Bite's plural is kept if it has one."""
        found, found_key = None, ""
        for w in self.source:
            for key in {english_sound(w), english_sound(w[:-1]) if w.endswith("s") else ""}:
                if len(key) >= 3 and sound.startswith(key) and 0 < len(sound) - len(key) <= 2 \
                        and len(key) > len(found_key):
                    found, found_key = w, key
        if found is None:
            return None
        if found.casefold().endswith("s"):
            return found
        plural = next((w for w in self.source if w.casefold() == found.casefold() + "s"), None)
        return plural or found


# Words that start a sentence in English without being a name.
_EVERYDAY = set("""
the a an and but or so how what why when where who which this that these those it its they their
we our you your he she his her walk ask replace start try install count check use make get take
keep find buy sell plan build open close add cut set run test see new now next first last more
most best all every each some many few one two three four five six seven eight nine ten indian
""".split())

_PLURAL = ("ों", "ें")   # फिटिंगों, मशीनें: a Hindi plural ending on an English word


def word(devanagari: str, vocab: Vocabulary | None = None) -> str:
    """One Devanagari word in Hinglish letters."""
    if devanagari in WORDS:
        return WORDS[devanagari]
    vocab = vocab or Vocabulary()
    for ending in _PLURAL:            # an English word with a Hindi plural ending: मॉडलों models
        if devanagari.endswith(ending) and len(devanagari) > len(ending) + 1:
            stem = devanagari[: -len(ending)]
            if stem in WORDS and WORDS[stem].isascii() and stem not in ("कार",):
                return WORDS[stem] + "s"
            units = _units(stem)
            _drop_schwa(units)
            english = vocab.match(_typed(units), _sound(units)) if units else None
            if english:
                return english if english.endswith("s") else english + "s"
    units = _units(devanagari)
    if not units:
        return devanagari
    _drop_schwa(units)
    typed = _typed(units)
    return vocab.match(typed, _sound(units)) or typed


def to_hinglish(text: str, vocab: Vocabulary | None = None) -> str:
    """`text` with every Devanagari word in Hinglish letters; the rest as it is. A sentence starts
    with a capital (Hindi has none to copy)."""
    vocab = vocab or Vocabulary()
    text = unicodedata.normalize("NFC", text).translate(_DIGITS).replace("।", ".").replace("॥", ".")
    out = _DEVANAGARI_WORD.sub(lambda m: word(m.group(0), vocab), text)
    return _SENTENCE.sub(lambda m: m.group(1) + m.group(2).upper(), out)
