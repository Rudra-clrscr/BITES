# BONC Bite: AI/ML side

This service turns an approved, published BONC article into a draft **BONC Bite**: a headline
plus a summary of at most 750 characters, streamed into the author's preview. The product spec
is `context.md`, which several comments refer to. Put a copy in the repo root, because it isn't
here yet. This repo is only the AI/ML part. The .NET backend and the mobile app are
owned by other teams.

```
.NET server ──POST /v1/bite/summary──► bite_service (Flask) ──► Ollama (BONC B&G AI, CPU)
     ▲                                   │  queue · prompt · JSON schema · 750 check
     └────────── SSE: queue/headline/summary/done ◄┘     (both in Docker on the model VPS)
```

| Path | What |
|---|---|
| `bite_service/app/textlen.py` | What "750 characters" means (visible characters inside the words; spaces free; a Hindi conjunct is one), sentence and word truncation, read time |
| `bite_service/app/static/` | The demo page, and `bite-length.js` (the same length rule in JavaScript) |
| `bite_service/app/output.py` | JSON schema, parsing and cleaning model output, the partial-JSON reader for streaming |
| `bite_service/app/prepare.py` | HTML to text, input budget (head + headings + tail), prompt-injection delimiters |
| `bite_service/app/language.py` | Languages: every Bite is in its article's own language (any script); language detection (the service's own, plus the language the model names) |
| `bite_service/app/translate.py` | Translating a finished Bite on request (`POST /v1/bite/translate`): same structure, names and figures, checked like a Bite |
| `bite_service/app/llm.py` | The model behind one interface (`LlamaServerClient`, any OpenAI-compatible host) |
| `bite_service/app/summarizer.py` | The pipeline: short-article bypass, retry to shorten, cut, fact warnings |
| `bite_service/app/jobs.py` | One-at-a-time queue with place-in-line, cancel and dedupe |
| `bite_service/app/api.py` | HTTP + SSE for the .NET server |
| `bite_service/config/settings.yaml` | Every limit, budget and timeout |
| `bite_service/config/prompts/bite_summary.yaml` | The prompt, versioned |
| `bite_service/scripts/bakeoff.py` | Model bake-off: scores and timings per model |
| `contracts/bite_summary_api.md` | **The contract for the .NET team** |
| `contracts/bite_length_vectors.json` | Length test vectors that both the Python and .NET suites must pass |
| `deploy/` | Docker Compose (Ollama + API), `setup.sh` / `update.sh`, the Bite Modelfile, nginx site, thread benchmark |

## Run it locally

```powershell
python -m venv .venv
.venv\Scripts\pip install -r bite_service\requirements-dev.txt
cd bite_service
..\.venv\Scripts\python -m pytest -q
```

## Demo pages

These follow the moderation project, which has a developer `/demo` and a BONC-styled
`/articles`. Both pages are served by the service itself and call the real API. They're off
unless `DEMO_PAGE=1`, and must never be on in production.

| URL | What it is |
|---|---|
| `/bonc` | **BONC Bite inside the BONC Network web look** (the blue rail, the BONC logo, search with AI, the "What are you BONCed about today?" composer, feed tabs, post cards and the right rail, as on www.boncnetwork.com). It walks the whole product flow: write an article or a Quick BONC, see "Your article is live" with **⚡ Publish as BONC Bite**, watch the preview stream in, edit, regenerate, and publish. The Bite then appears in the **BONC Bites** strip on Home, which opens the dark story viewer (progress bars, "2 / 4", swipe or arrow keys, audio text-to-speech narration, play/pause controls, Like, Save, Share, views, Read full post). Also features a dedicated **⚡ BONC Bites** feed tab and a comprehensive **🛡️ Admin Tab** with **Bite Creation Logs & Management** (inspect all creation logs, view full telemetry, delete bites) and **Bite Settings & Limits** (live character limits, WPM reading speed, queue capacity, temperature, and feature toggles). |
| `/demo` | Developer console: raw SSE events, timings, the run table, and the server's length check. |

On `/bonc`, only the summarizer and the length check are real. Posts and stored Bites live in
the browser (**Reset demo** clears them), and **article moderation is simulated**. "Login as",
likes and views go to mock routes in this service (`app/engagement.py`), which keeps them in
`app/data/engagement_state.json` (gitignored). Delete that file to start over. In BONC all of
these belong to the .NET server and the moderation service. The sample members and their seed
Bites are fictional.

The mock routes and the Admin tab's routes (runtime settings, job logs) exist only with
`DEMO_PAGE=1` and return 404 otherwise. The admin routes need the token when `SERVICE_TOKEN` is
set. A settings change lasts until the service restarts.

```powershell
cd bite_service
..\.venv\Scripts\python wsgi.py
# open http://127.0.0.1:8090/bonc   (or /demo for the developer console, /docs for the API docs)
```

The settings come from `bite_service/.env` (gitignored, local only): `DEMO_PAGE=1`,
`LLM_BASE_URL=http://127.0.0.1:11434` and `LLM_MODEL=bonc-bg-ai`. Edit that file to point
at another model. A variable set in the shell overrides the file.

**BONC B&G AI** (`bonc-bg-ai` in Ollama) is the model the VPS runs: Qwen3.5 2B in its Q8_0 build, with the project
Modelfile (`deploy/bite.Modelfile`) setting the sampling for Bites. Build it once:

```powershell
ollama pull qwen3.5:2b
ollama create bonc-bg-ai -f deploy\bite.Modelfile
```

Its thinking mode must be off, or it spends its whole token budget thinking:
`llm.extra_body.reasoning_effort: none` in `config/settings.yaml` does that (Ollama's own
`think: false` is ignored on the OpenAI-compatible endpoint the service uses). `qwen3.5:2b-q4_K_M`,
the model BONC_Legal's resume autofill runs, is about 1.8x faster on a CPU but less accurate
(see `deploy/.env.example`). On this laptop Ollama uses the GPU; a laptop is not the Contabo
CPU, so real numbers come from `deploy/bench.sh` on the box.

What you can test on `/demo`:
- **Samples**: English (HTML), Hindi, Hinglish, a short post (offered as-is, no model) and a
  prompt-injection attempt. You can also paste any article.
- **Live preview**: queue position, then the headline and the summary streaming into the
  dark BONC Bite card from the design.
- **Queue**: open a second tab and start both. The second one shows "You're #1 in line".
- **Author review**: edit the headline or summary with live counters. **Publish (demo)** asks
  the server whether it would accept the save. Nothing is stored.
- **Failures**: stop the model server and the page offers "Write it myself".
- **Details**: attempts, cut, script, time to first token, total time, tokens, the raw SSE
  events, the raw JSON, and a table of runs.

## Against a local model

Any OpenAI-compatible server works. With Ollama:

```powershell
$env:LLM_BASE_URL = "http://127.0.0.1:11434"; $env:LLM_MODEL = "qwen3.5:2b-q4_K_M"
..\.venv\Scripts\python wsgi.py          # http://127.0.0.1:8090/ready
..\.venv\Scripts\python scripts\bakeoff.py --articles scripts\samples\sample_articles.jsonl `
    --model local=http://127.0.0.1:11434@qwen3.5:2b-q4_K_M --out ..\data\smoke
```

`scripts/samples/sample_articles.jsonl` holds nine **synthetic** articles (English, Hindi,
Hinglish, Marathi, Bengali, Tamil, Urdu, one short, and one prompt-injection attempt). The
Marathi, Bengali, Tamil and Urdu ones are under 750 counted characters, so a `brief` Bite of
them is the author's own text; use a bulleted format to send them to the model. They exercise the plumbing only. The real bake-off needs about 50 real
BONC articles.
