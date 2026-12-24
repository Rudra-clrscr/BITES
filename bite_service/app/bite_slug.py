r"""A Bite's slug: a readable address for its page, like an article's, without a database column.

    /bites/greenpack-opens-second-plant-in-pune-00affe31
           <-------- the title's words --------> <id>

The words come from the Bite's Title; the last 8 characters are the first 8 of its BiteId, and
they are what finds the Bite (GET /v1/bite/slug/<slug>). So nothing is stored: the backend's
Bite APIs already send Title and BiteId (but never a slug - dbo.Bites has none, and its Entity
Framework model is not ours), and the site builds the same slug from them with the same rule:

    function biteSlug(title, biteId) {
      let w = String(title || "").toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "");
      if (w.length > 80) {
        const cut = w.slice(0, 81);
        w = (cut.includes("-") ? cut.slice(0, cut.lastIndexOf("-")) : cut.slice(0, 80)).replace(/^-+|-+$/g, "");
      }
      const id = String(biteId).toLowerCase().slice(0, 8);
      return w ? `${w}-${id}` : id;
    }

Words in any script are kept (a Hindi title keeps its Devanagari words: article slugs drop them
and become "-59dd144a"). If the site's words ever differ from these (an edge case of
lowercasing), the page still opens - the 8 characters find it - and the answer's Slug says
which address to send the reader to.
"""
from __future__ import annotations

import uuid

import regex

SLUG_WORDS_MAX = 80
ID_CHARS = 8
_NOT_WORD = regex.compile(r"[^\p{L}\p{M}\p{N}]+")
_ID_END = regex.compile(r"(?:^|-)([0-9a-fA-F]{8})$")


def bite_slug(title: str | None, bite_id) -> str:
    """The slug for a Bite with this Title and BiteId."""
    words = _NOT_WORD.sub("-", (title or "").lower()).strip("-")
    if len(words) > SLUG_WORDS_MAX:
        cut = words[:SLUG_WORDS_MAX + 1]
        words = (cut[:cut.rindex("-")] if "-" in cut else cut[:SLUG_WORDS_MAX]).strip("-")
    short = str(uuid.UUID(str(bite_id)))[:ID_CHARS]
    return f"{words}-{short}" if words else short


def id_start(slug: str) -> str | None:
    """The first 8 characters of the BiteId a slug names (lowercase), or None if it names none."""
    m = _ID_END.search((slug or "").strip())
    return m.group(1).lower() if m else None
