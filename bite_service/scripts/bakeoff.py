"""Model bake-off: run real articles through candidate models and score them (context.md §11).

    python scripts/bakeoff.py --articles data/bakeoff/articles.jsonl \
        --model gemma4-e4b=http://127.0.0.1:8080 \
        --model gemma4-e2b=http://127.0.0.1:8081 \
        --model qwen3.5-4b=http://127.0.0.1:8082 \
        --out data/bakeoff/run-2026-11-21

Each --model is LABEL=BASE_URL, optionally LABEL=BASE_URL@MODEL_NAME for servers that pick the
model from the request (Ollama, hosted APIs). Models run one after another, never at the same
time: on one CPU box concurrent runs would corrupt every timing.

Articles file: one JSON object per line with `id`, `title`, `body`, and optionally `language`
(en | hi | hinglish - what a human says it is), `body_format` (html | text | auto) and
`source_type`. Use about 50 REAL BONC articles, including Hindi and Hinglish.

Writes to --out:
    results.jsonl   every run, with the generated text (for reading side by side)
    results.csv     the same, one row per article x model, numbers only
    review.csv      headline/summary next to blank columns for the human scores
                    (facts_ok, would_publish_unedited) - criterion 4 cannot be automated
    summary.md      per-model table

THE OUTPUT CONTAINS ARTICLE TEXT. Keep --out under data/ (gitignored) and off shared drives.

Automated scores, per the context file:
  1. length - always <= 750 after the server-side check, by construction; what is scored is
     how often the model needed the shorten retry, and how often it still had to be cut
  2. names/numbers - figures not in the source (normalised), and capitalised words not in the
     source (a rough proxy for invented names)
  3. language - the script of the summary against the script of the article
  plus time to first token and total time, and llama-server's own prompt/decode speeds.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import regex  # noqa: E402

from app.config import Settings  # noqa: E402
from app.llm import LlamaServerClient, LlmError  # noqa: E402
from app.summarizer import Article, Summarizer, SummaryFailed, numbers_not_in_source  # noqa: E402
from app.prepare import to_plain_text  # noqa: E402
from app.textlen import script_of  # noqa: E402

_CAPITALISED = regex.compile(r"\b\p{Lu}[\p{L}\p{M}'-]+")
from app.language import LANGUAGES  # noqa: E402

# A sample's "language" -> the scripts a Bite of it may be in ("mixed": names in Latin letters).
EXPECTED_SCRIPT = {"hinglish": {"latin", "mixed"},
                   **{code: {lang.script} | ({"mixed"} if lang.script != "latin" else set())
                      for code, lang in LANGUAGES.items()}}


def unseen_capitalised(generated: str, source: str) -> list[str]:
    seen = source.lower()
    return sorted({w for w in _CAPITALISED.findall(generated) if w.lower() not in seen})


def parse_model(spec: str) -> tuple[str, str, str | None]:
    label, sep, rest = spec.partition("=")
    if not sep or not label or not rest:
        raise argparse.ArgumentTypeError(f"--model must be LABEL=URL[@MODEL], got {spec!r}")
    url, _, name = rest.partition("@")
    return label, url, name or None


def load_articles(path: Path) -> list[dict]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not row.get("body"):
            raise SystemExit(f"{path}:{n}: article has no body")
        row.setdefault("id", str(n))
        out.append(row)
    return out


def run_one(summarizer: Summarizer, row: dict) -> dict:
    article = Article(title=row.get("title") or "", body=row["body"],
                      body_format=row.get("body_format") or "auto",
                      source_type=row.get("source_type") or "article", content_id=str(row["id"]))
    plain, _ = to_plain_text(article.body, article.body_format)
    source = f"{article.title}\n{plain}"
    started = time.monotonic()
    rec = {"article_id": row["id"], "language": row.get("language"), "article_script": script_of(plain)}
    try:
        r = summarizer.summarize(article)
    except (SummaryFailed, LlmError) as e:
        rec.update(status="failed", error=e.code, wall_ms=int((time.monotonic() - started) * 1000))
        return rec
    text = f"{r.Headline} {r.Summary}"
    expected = EXPECTED_SCRIPT.get(row.get("language") or "")
    timings = getattr(summarizer.client, "last_timings", {}) or {}
    rec.update(
        status="ok", source=r.Source, attempts=r.Attempts, needed_shorten=r.Attempts > 1,
        cut=r.Cut, char_count=r.CharCount, headline_chars=r.HeadlineCharCount,
        read_time_sec=r.ReadTimeSec, summary_script=r.Script,
        script_ok=(r.Script in expected) if expected else (r.Script == rec["article_script"]),
        numbers_not_in_source=numbers_not_in_source(text, source),
        unseen_capitalised=unseen_capitalised(text, source),
        ttft_ms=r.Timing.get("TtftMs"), total_ms=r.Timing.get("TotalMs"),
        prompt_tokens=r.Timing.get("PromptTokens"), completion_tokens=r.Timing.get("CompletionTokens"),
        prompt_tok_per_sec=timings.get("prompt_per_second"),
        decode_tok_per_sec=timings.get("predicted_per_second"),
        wall_ms=int((time.monotonic() - started) * 1000),
        headline=r.Headline, summary=r.Summary, warnings=r.Warnings, input_truncated=r.InputTruncated,
    )
    return rec


class TimingClient(LlamaServerClient):
    """Keeps llama-server's own timings from the last request, for the speed columns."""

    last_timings: dict = {}

    def complete(self, *a, **kw):
        c = super().complete(*a, **kw)
        self.last_timings = c.server_timings or {}
        return c


def pct(values, p):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    k = min(len(values) - 1, max(0, round(p / 100 * (len(values) - 1))))
    return values[k]


def rate(rows, pred):
    rows = list(rows)
    return f"{sum(1 for r in rows if pred(r)) / len(rows):.0%}" if rows else "-"


def summarise(label: str, rows: list[dict]) -> list[str]:
    ok = [r for r in rows if r["status"] == "ok"]
    model = [r for r in ok if r.get("source") == "model"]
    def ms(v):
        return "-" if v is None else f"{v / 1000:.1f}s"
    return [label, str(len(rows)), rate(rows, lambda r: r["status"] == "ok"),
            rate(model, lambda r: r["needed_shorten"]), rate(model, lambda r: r["cut"] != "none"),
            rate(model, lambda r: r["numbers_not_in_source"]), rate(model, lambda r: r["unseen_capitalised"]),
            rate(model, lambda r: r["script_ok"]),
            ms(pct([r["ttft_ms"] for r in model], 50)), ms(pct([r["ttft_ms"] for r in model], 90)),
            ms(pct([r["total_ms"] for r in model], 50)), ms(pct([r["total_ms"] for r in model], 90)),
            f"{statistics.median([r['char_count'] for r in model]):.0f}" if model else "-"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--articles", type=Path, required=True)
    ap.add_argument("--model", type=parse_model, action="append", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--settings", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=None, help="only the first N articles")
    args = ap.parse_args(argv)

    articles = load_articles(args.articles)[: args.limit]
    base = Settings.load(args.settings)
    args.out.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []

    for label, url, name in args.model:
        settings = copy.deepcopy(base)
        settings.llm.base_url = url
        settings.llm.model = name or label
        client = TimingClient.from_settings(settings.llm)
        if not name:
            client.model = None  # llama-server serves what it loaded; do not send a name
        healthy, detail = client.health()
        if not healthy:
            print(f"[{label}] {url} is not ready ({detail}); skipping", file=sys.stderr)
            continue
        summarizer = Summarizer(settings, client)
        print(f"[{label}] {len(articles)} articles against {url}", file=sys.stderr)
        for i, row in enumerate(articles, 1):
            rec = {"model": label, "prompt_version": summarizer.prompts.version, **run_one(summarizer, row)}
            all_rows.append(rec)
            print(f"  {i}/{len(articles)} {row['id']}: {rec['status']} "
                  f"{rec.get('char_count', '')} chars, {rec.get('total_ms', rec.get('wall_ms'))} ms",
                  file=sys.stderr)

    with (args.out / "results.jsonl").open("w", encoding="utf-8") as f:
        for r in all_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    numeric = ["model", "prompt_version", "article_id", "language", "status", "error", "source", "attempts",
               "needed_shorten", "cut", "char_count", "headline_chars", "article_script", "summary_script",
               "script_ok", "numbers_not_in_source", "unseen_capitalised", "ttft_ms", "total_ms",
               "prompt_tokens", "completion_tokens", "prompt_tok_per_sec", "decode_tok_per_sec", "wall_ms"]
    with (args.out / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=numeric, extrasaction="ignore")
        w.writeheader()
        for r in all_rows:
            w.writerow({k: (";".join(v) if isinstance(v, list) else v) for k, v in r.items()})

    with (args.out / "review.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "article_id", "language", "headline", "summary", "flags",
                    "facts_ok (y/n)", "would_publish_unedited (y/n)", "notes"])
        for r in all_rows:
            if r["status"] == "ok":
                flags = "; ".join(x["Code"] for x in r["warnings"])
                w.writerow([r["model"], r["article_id"], r["language"], r["headline"], r["summary"], flags, "", "", ""])

    head = ["model", "runs", "ok", "needed shorten", "still cut", "number flag", "name flag", "script ok",
            "TTFT p50", "TTFT p90", "total p50", "total p90", "median chars"]
    lines = ["# Bite bake-off", "", f"Articles: {len(articles)} from `{args.articles.name}`. "
             "Rates are over model-generated Bites (short articles that skip the model are excluded).", "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for label, _, _ in args.model:
        rows = [r for r in all_rows if r["model"] == label]
        if rows:
            lines.append("| " + " | ".join(summarise(label, rows)) + " |")
    lines += ["", "Fill in review.csv (facts_ok, would_publish_unedited) before choosing a model."]
    (args.out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print((args.out / "summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
