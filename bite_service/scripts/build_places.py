"""Build app/places_hi.tsv: Indian places by their Devanagari name, with their English spelling.

Used by app/hinglish.py to write a place in a Bite written in Hindi (no English text to copy its
spelling from) the way it is spelt in English: चाकण -> Chakan, नासिक -> Nashik.

The names come from Wikidata (CC0): states, union territories, districts, cities, towns and other
settlements of India with a Hindi and an English name. A name that is also a common Hindi word is
left out (मंडी is a market first, गुना "times", वैर enmity): one word of Hindi in a thousand, by
the word frequencies of `wordfreq`, unless it is a city or more; and the words of BLOCK, checked
by hand. Only a one-word Devanagari name is kept.

Needs `pip install wordfreq` (only here, not in the service). Run from bite_service/:
    python scripts/build_places.py
Wikidata's query service allows about one query a minute; this makes one.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

from wordfreq import zipf_frequency

HERE = Path(__file__).resolve().parent.parent
OUT = HERE / "app" / "places_hi.tsv"
UA = "bite-service-placelist/1.0 (data build script)"

# Wikidata classes, most important first: state, union territory, megacity, metropolis, million
# city, big city, city, district, town, (two kinds of) census town, human settlement.
CLASSES = ["Q12443800", "Q467745", "Q174844", "Q200250", "Q1637706", "Q1549591", "Q515", "Q1149652",
           "Q3957", "Q16830604", "Q587144", "Q486972"]
CITY = CLASSES.index("Q515")
SUFFIXES = ("पुर", "पुरा", "गढ़", "गंज", "बाद", "नगर", "पट्टनम", "पल्ली", "खेड़ा", "गाँव", "गांव", "पेट")
KEEP = {"Mathura", "Amethi", "Almora"}
FIX = {"बोकारो": "Bokaro", "जालौर": "Jalore", "सौराष्ट्र": "Saurashtra"}
# Hindi words that are also the name of a place, checked by hand (1 Jan 2027)
BLOCK = set("""
मंडी हथेली पाठशाला राहों धारी कोठी बोरी सेनापति नाचने मोरे रंगत चौपाल कडी सेहरा हमरे गोचर गुना पहाड़ी
छाया पुरी धार लाला पाला बाली पाली पाले बेला चंचल रोहिणी रूपा भाटी महालक्ष्मी दाह भोर दमन केसरिया
समाना बसना सोहना नगीना वालिया आरा उड़ी संभल भवानी गोकुल बीना रहती काटकर लहर लाठी सीधी हटा नगर रानी
माना सागर चिड़िया सूती वैकुण्ठ पदम बाजार बाज़ार दुकान मानवी झांसा खारा कंगन बहरी सिरा बाह आली बारा वैर
चंडी दारी आँवला बावला खार सेलिंग शालीमार आगर कोटला बस्सी
""".split())


def fetch() -> list[tuple[str, str, str, set[str]]]:
    values = " ".join("wd:" + c for c in CLASSES)
    query = f"""SELECT ?item ?hi ?en ?c WHERE {{ VALUES ?c {{ {values} }}
      ?item wdt:P31 ?c ; wdt:P17 wd:Q668 ; rdfs:label ?hi ; rdfs:label ?en .
      FILTER(lang(?hi)="hi") FILTER(lang(?en)="en") }}"""
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
    rows: dict[str, tuple[str, str, set[str]]] = {}
    for b in json.load(urllib.request.urlopen(req, timeout=180))["results"]["bindings"]:
        qid = b["item"]["value"].rsplit("/", 1)[1]
        rows.setdefault(qid, (b["hi"]["value"], b["en"]["value"], set()))[2].add(b["c"]["value"].rsplit("/", 1)[1])
    return [(qid, hi, en, cls) for qid, (hi, en, cls) in rows.items()]


def hinglish_module():
    spec = importlib.util.spec_from_file_location("hinglish", HERE / "app" / "hinglish.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(rows) -> dict[str, str]:
    H = hinglish_module()
    loans = {w.casefold() for w in H.LOANWORDS}
    cands: dict[str, list[tuple[int, str]]] = collections.defaultdict(list)
    for _, hi, en, cls in rows:
        hi, en = hi.strip(), re.sub(r"\s*\(.*?\)|,.*$", "", en).strip()
        if re.fullmatch(r"[\u0900-\u097f]+", hi) and re.fullmatch(r"[A-Z][A-Za-z]+(?:[ -][A-Z][A-Za-z]+)*", en):
            cands[hi].append((min(CLASSES.index(c) for c in cls), en))
    keep: dict[str, str] = {}
    for hi, options in cands.items():
        rank, en = sorted(options)[0]
        if len(hi) < 3 or hi in BLOCK or hi in H.WORDS or hi in H.FORMAL or H.word(hi).casefold() in loans:
            continue
        common = zipf_frequency(hi, "hi") >= 4.2
        if common and rank > CITY and not (len(hi) > 4 and hi.endswith(SUFFIXES)) and en not in KEEP:
            continue
        keep[hi] = FIX.get(hi, en)
    return keep


def main() -> None:
    keep = build(fetch())
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Indian places: Devanagari name <TAB> English spelling. From Wikidata (CC0), built by\n"
                "# scripts/build_places.py; names that are also common Hindi words are left out.\n")
        for hi in sorted(keep):
            f.write(f"{hi}\t{keep[hi]}\n")
    print(f"{len(keep)} places -> {OUT}")


if __name__ == "__main__":
    main()
