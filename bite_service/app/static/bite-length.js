// The Bite length rule in JavaScript: the same rule as app/textlen.py and the C# in
// contracts/bite_summary_api.md. Visible characters inside the words count 1, spaces count 0,
// and an Indic conjunct (क्ष) is one character. tests/test_demo.py runs this file under Node
// against contracts/bite_length_vectors.json, so it cannot drift from the server.
//
// The demo page uses it for live counters only. The server's check is the one that counts.
(function (root) {
  "use strict";
  const SEG = new Intl.Segmenter(undefined, { granularity: "grapheme" });
  const LINKERS = new Set(["्", "্", "્", "୍", "్", "്"]);
  const isLetter = (c) => /\p{L}/u.test(c);
  const isMark = (c) => c === "‍" || /[\p{Mn}\p{Me}]/u.test(c);
  const isSpace = (s) => /^\p{White_Space}+$/u.test(s);

  function endsWithLinker(s) {
    const cps = [...s];
    for (let i = cps.length - 1; i >= 0; i--) {
      if (LINKERS.has(cps[i])) return true;
      if (isMark(cps[i])) continue;
      return false;
    }
    return false;
  }

  function biteChars(text) {
    const out = [];
    for (const { segment } of SEG.segment(text)) {
      if (out.length && endsWithLinker(out[out.length - 1]) && isLetter([...segment][0])) out[out.length - 1] += segment;
      else out.push(segment);
    }
    return out;
  }

  const biteLength = (text) => biteChars(text).filter((s) => !isSpace(s)).length;

  function readTimeSec(text) {
    const words = text.trim().split(/\s+/).filter(Boolean).length;
    return Math.max(5, Math.ceil(words * 60 / 200 / 5) * 5);
  }

  const api = { biteChars, biteLength, readTimeSec };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.BiteLength = api;
})(this);
