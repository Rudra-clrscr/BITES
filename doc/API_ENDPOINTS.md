# BONC Bite API: endpoints and what they are for

The BONC Bite service turns a published article into a **Bite**: a short summary of at most
750 characters, with a headline of at most 80. It also translates a finished Bite into another
language. It runs the **BONC B&G AI** model.

| | |
|---|---|
| **Staging base URL** | `https://boncaistageapi.boncnetwork.com/svm/bites` |
| **Production base URL** | `https://boncaiprodapi.boncnetwork.com/svm/bites`: same paths and answers; saves to the production database. A job is only found at the address it was created on. See [PRODUCTION_API.md](PRODUCTION_API.md). |
| **Swagger UI** | `<base URL>/docs` ("Try it out" calls the live API) |
| **OpenAPI spec** | `<base URL>/openapi.yaml` |
| **Full contract** | [contracts/bite_summary_api.md](../contracts/bite_summary_api.md) |
| **Create Bite: draft, save, delete** | [BITE_DRAFT_AND_SAVE.md](BITE_DRAFT_AND_SAVE.md): the endpoints, where they go in the frontend, and what it means for the summary endpoints |
| **Auth** | None by default. If the server sets `SERVICE_TOKEN`, send `Authorization: Bearer <token>` on every `/v1/bite/*` call. |

Every path below is relative to the base URL. For example, `POST /v1/bite/summary` is
`POST https://boncaistageapi.boncnetwork.com/svm/bites/v1/bite/summary`.

### Response envelope (every endpoint)

Every JSON response uses the company `ApiResponse<T>` shape:

```json
{ "Success": true, "Message": "Job queued.", "Data": { ... } }
```

When a request is refused, `Success` is `false`, `Data.code` holds a stable code to branch on,
and `Data.message` explains it. Validation errors also carry `Data.field`.

---

## ⭐ The three main APIs

These three cover the whole Bite flow in the app: **create** a Bite, **watch it being written**,
and **translate** it.

```
 App ──► .NET server ──► POST /v1/bite/summary ──────────► JobId
                         GET  /v1/bite/summary/{id}/stream ► headline / summary text, live ... done
                         (author edits, saves)
                         POST /v1/bite/translate ───────► the Bite in another language
```

### ⭐ 1. `POST /v1/bite/summary`: create a Bite

**Use:** generate a Bite from an article. This is the only endpoint that creates one.
(It used to be `POST /v1/bite/jobs`, followed at `/v1/bite/jobs/{id}`. Those old paths still
work, but they are deprecated.)

**Who calls it:** the .NET server, when the author taps "Create Bite" on their published
article. The .NET server loads the article text from its own database; it never passes on text
sent by the app.

**Request:**

```json
{
  "Title": "We opened our second plant in Pune",
  "Body": "<h2>Why we built a second plant</h2><p>When we started GreenPack ...</p>",
  "BodyFormat": "html",
  "SourceType": "article",
  "ContentId": "1042",
  "Format": "brief",
  "Advanced": false,
  "Wait": false
}
```

| Field | Required | What it does |
|---|---|---|
| `Body` | **yes** | The article, as HTML or plain text, up to 100,000 characters. `ArticleContent` or `Content` are accepted as the same field. |
| `Title` | no | If given, **it becomes the Bite's headline exactly as the author wrote it** (`HeadlineSource: "author"`). If empty, the model writes the headline. |
| `Format` | no | The Bite's shape: `brief` (one paragraph), `highlights` (bullet points), `brief_highlights` (a paragraph, then bullet points: **the default** since 15 Dec), `highlights_takeaway` (bullet points, then a closing line), `brief_highlights_takeaway` (all three), or since 30 Dec `comparison` / `steps` (the Bite, then its block, with the `AddBrief` / `AddTakeaway` ticks; see `doc/BITE_LAYOUT_FOR_APPS.md` section 5). |
| `Advanced` | no | `true` builds the Bite from the article's exact facts and figures. It is slower. |
| `IncludeFacts` | no | Facts the author wants added, usually ones a previous Advanced Bite left out. Sending them makes the request an Advanced Bite. |
| `ContentId` | no, but send it | The article id. If a job for the same article is already running, a second tap returns that job instead of starting a new one. |
| `SourceType` | no | `article` (default), `network_article`, `post` or `group_post`. |
| `BodyFormat` | no | `html`, `text` or `auto` (default). |
| `Wait` | no | `false` (default): the answer is **202** at once with a `JobId`, and you follow it with the stream (API 2). `true`: the answer comes only when the Bite is finished, **200** with `Data.Result`. |

**Response:** **202** with `Data.JobId`, `Data.Position` (place in line), `Data.EstimatedWaitSec`
and `Data.StreamUrl`. With `"Wait": true` it is **200**, and `Data.Result` holds the finished Bite.

**The finished Bite (`Result`)** contains:
- `Headline`, `HeadlineSource` and `Summary`.
- `CharCount`, `HeadlineCharCount` and `ReadTimeSec`.
- `Language` and `LanguageName`: the article's language, detected (for example `hi` / "Hindi"). The Bite is always written in the article's own language.
- `Hashtags`: up to 5, in the article's language.
- `SuggestedHashtags`: one-tap suggestions in the Bite's language, English and Hindi.
- `KeyTerms`, `Format`, `Advanced` and `Facts`.
- `Warnings`: things to point the author at, such as `number_not_in_source`.
- `Model` and `PromptVersion`.

**Errors:**

| Status | Code | Meaning |
|---|---|---|
| 400 | `invalid_json` / `invalid_field` | The body is not a JSON object, or a field is invalid. |
| 413 | `body_too_large` | The article is over 100,000 characters. |
| 422 | `empty_article` | No text is left after the HTML is removed. |
| 503 | `queue_full` | Too many jobs are waiting. Retry after the `Retry-After` header, or let the author write the Bite by hand. |

With `"Wait": true`, a failed job comes back as an error with the same code as the stream's
`failed` event: `503 unavailable`, `504 timeout`, `502 bad_response`, `422 invalid_output`,
`422 empty_summary` or `500 internal_error`.

### ⭐ 2. `GET /v1/bite/summary/{id}/stream`: watch the Bite being written (live)

**Use:** follow a job as Server-Sent Events (SSE), so the author sees the headline and summary
appear word by word instead of a spinner. A translation job has the same stream at
`GET /v1/bite/translate/{id}/stream`. Each job's `Data.StreamUrl` gives the right one.

**Who calls it:** the .NET server, straight after `POST /v1/bite/summary`. It
relays the events to the app without buffering. Set the relay's read timeout to at least
5 minutes, because a job can wait in the queue.

**Events:**

| `event` | `data` | What the app does |
|---|---|---|
| `queue` | `{"Position": 3, "EstimatedWaitSec": 150}` | Shows "You're #3 in line". |
| `started` | `{"Position": 0}` | Shows the empty card, typing. |
| `fact` | `{"Text": "..."}` | Advanced Bite only: shows a fact found in the article (optional). |
| `headline` | `{"Delta": "Green"}` | Appends the text to the headline. |
| `summary` | `{"Delta": "Pack opened"}` | Appends the text to the summary. |
| `reset` | `{"Attempt": 2, "Reason": "too_long"}` | Clears both fields: the model is writing again. The reason can be `too_long`, `too_short`, `missing_facts`, `wrong_language`, `translating`, `repeated_points` or `invalid_output`; for a translation also `name_left_out`. |
| `done` | `{"Result": {...}}` | **Replaces** the streamed text with `Result`. This is the text to show and store. |
| `failed` | `{"code": "timeout", "message": "..."}` | Offers manual writing. |
| `cancelled` | `{"code": "cancelled"}` | Nothing. |

**Reconnecting:** every event has an `id`. After a dropped connection, send
`Last-Event-ID: <last id>` (or `?after=<id>`), and nothing is missed or repeated. While a job is
waiting, a `: keep-alive` line arrives every 15 seconds.

**Important:** the streamed text is a rough draft. Only `done.Result` has passed cleaning and the
750/80 length check.

### ⭐ 3. `POST /v1/bite/translate`: translate a Bite

**Use:** translate a finished Bite (after the author's edits) into a language the user picks.
The author can use it to publish in another language, and a reader to read in theirs. Names and
figures are kept as written. Bullet points stay bullet points.

**Who calls it:** the .NET server, when the user picks a language. Get the list of languages
from `GET /v1/bite/languages`.

**Request:**

```json
{
  "Headline": "GreenPack opens second Pune plant with 120 jobs",
  "Summary": "• GreenPack opened its second plant in Chakan, Pune.\n• It employs 120 people.",
  "Hashtags": ["#GreenPack", "#Pune"],
  "TargetLanguage": "hi",
  "ContentId": "1042",
  "Wait": true
}
```

| Field | Required | What it does |
|---|---|---|
| `Summary` | **yes** | The Bite as it is now, at most 750 characters. |
| `TargetLanguage` | **yes** | A `Code` from `/v1/bite/languages`, such as `hi` or `ta`. `hi-Latn` is Hinglish. |
| `Headline`, `Hashtags` | no | Translated too. Up to 5 hashtags. |
| `Layout` | no | The Bite's `Layout`. Its words (tag, callout, comparison, steps) are translated in the same call and come back in `Result.Layout`. Positions, `Style` and the callout's `Label` stay as sent. |
| `SourceLanguage` | no | The Bite's `Language`, if it is stored. Detected otherwise. |
| `ContentId`, `SourceType` | no | A repeated request for the same Bite and language returns the running job. |
| `Wait` | no | Works the same as for Bites: `true` returns **200** with the result; `false` returns **202** and the job, followed with `GET /v1/bite/translate/{id}/stream` (its `StreamUrl`). |

**Response:** the result has:
- `Headline`, `Summary` and `Hashtags`, in the target language.
- `Language` and `LanguageName`: the target.
- `SourceLanguage` and `SourceLanguageName`.
- `Warnings`, for example `number_left_out` or `number_not_in_source`. The card's figures are checked too.
  `untranslated_words` lists words that are not words of the language ("मार्केट पULSE", "bulbs").
  `name_left_out` (from Hinglish into English) lists names of the Bite the translation lost ("Chakan"); a name of the points must be in the translated points, not only in the headline.
  Either is asked for once more before the answer comes back with the warning.
- `Model`: "BONC B&G AI Translate" (Tencent Hy-MT3 1.8B, a model made only to translate), into
  every language. Into Hinglish it writes everyday Hindi, which the service writes in Latin letters
  with English words spelt in English; a Bite in Hindi becomes Hinglish at once, with no model, its
  Indian places spelt as in English (चाकण Chakan).
  "BONC B&G AI" only for a Bite written in Hinglish. The answer has the same fields either way.
- `Layout`: the `Layout` you sent, with its words translated; `null` if you sent none. Show it with
  the translated Bite, and send it with the save if the author keeps the translation.

The job's `Data.Kind` is `"translate"`. It shares the queue with Bite jobs, because there is
one model. Follow it under its own name:
- `GET /v1/bite/translate/{id}`: a snapshot.
- `GET /v1/bite/translate/{id}/stream`: live events, the same as for a Bite.
- `DELETE /v1/bite/translate/{id}`: cancels it.

**Errors:**
- `400 invalid_field`: for example, an unknown `TargetLanguage`, or a `Summary` over 750 characters.
- `422 same_language`: the Bite is already in that language.
- The same failure codes as Bites.

Show the translation as a draft before it replaces anything.

---

## All other endpoints

### Supporting Bite endpoints (production)

| Method and path | Use | When to call it |
|---|---|---|
| `GET /v1/bite/languages` | The 24 languages a Bite can be translated into: `Code`, `Name`, `Native` and `Script`. Supported: English, Hindi, Hinglish, Marathi, Bengali, Gujarati, Punjabi, Odia, Tamil, Telugu, Kannada, Malayalam, Urdu, Spanish, French, German, Dutch, Danish, Italian, Afrikaans, Japanese, Korean, Chinese, Arabic. | To fill the "Translate to" picker. The list rarely changes, so it can be cached. |
| `GET /v1/bite/summary/{id}` | A snapshot of a Bite job: `Status` (`queued`, `running`, `succeeded`, `failed` or `cancelled`), `Position`, `Partial` text so far, and `Result` when done. | To poll instead of streaming, or to check a job after reconnecting. `404 job_not_found` means it expired (15 minutes after finishing) or the service restarted; treat that as failed. |
| `DELETE /v1/bite/summary/{id}` | Cancels a Bite job. A waiting job leaves the queue at once; a running job stops at its next token. | When the author leaves the preview screen, so the model is not busy for nothing. |
| `GET /v1/bite/translate/{id}`, `GET /v1/bite/translate/{id}/stream`, `DELETE /v1/bite/translate/{id}` | The same three for a translation job. | When following a translation without `Wait`. |
| `POST /v1/bite/jobs`, `GET` / `DELETE /v1/bite/jobs/{id}`, `GET /v1/bite/jobs/{id}/stream` | **Deprecated** old names of `/v1/bite/summary...`. They still work. | Only by callers built before the rename; move to the new paths. |
| `POST /v1/bite/draft`, `GET` / `DELETE /v1/bite/draft/{id}`, `GET /v1/bite/draft/{id}/stream` | A clone of `POST /v1/bite/summary` (same body, queue and answers). Every answer also carries `Data.BitePost`: the finished Bite as the body of the backend's `POST /api/bites` (`Title`, `Summary`, `KeyPoints: []`, `Hashtags` without `#`, `SourcePostId` from a GUID `ContentId`, `SourceType`). Null until the job succeeds; the stream's `done` event has it too. | When the frontend saves the Bite: it adds the card's look (`Background`, `Font`, `Tagline`..., `ImageUrl`, `Location`, mentions) and sends it to `POST /v1/bite/draft/save`. |
| `POST /v1/bite/draft/save` | Writes the author's final Bite straight into the BONC database (`dbo.Bites` + its hashtags), in one transaction, as the member whose BONC sign-in token comes in `X-Bonc-Token` (checked with the backend's `getUserDetail`). Body: the `BitePost` + edits + card look, same rules and messages as the backend's `POST /api/bites`. Returns the saved Bite. Does not save @mentions or send notifications. | When the author presses Post. Off (`503`) until `BITE_DB_*` and `BONC_BACKEND_URL` are set. |
| *(every Bite job)* | Each create answer (`POST /v1/bite/summary`, `POST /v1/bite/draft`), every snapshot of the job and the stream's `done` event carry **`BiteId`**: the id reserved for the Bite. `POST /v1/bite/draft/save` writes it under that id (send it as `BiteId`; `BitePost` has it), and refuses a second save of it with `409 bite_already_saved`. | To know the Bite's id from the first call: once posted, `GET /api/bites/{BiteId}` finds it. |
| `DELETE /v1/bite/draft/save/{biteId}` | Deletes a saved Bite the backend's way: hidden (`IsDeleted = 1`, `DeletedAt`), not removed. Only its author or an `Admin`/`SuperAdmin`, with `X-Bonc-Token`. `403` "Only the author can delete this Bite.", `404` "Bite not found." | When the author deletes their Bite. |
| `POST /v1/bite/measure` | Applies the length rule to a `Headline` and `Summary`, and optionally to `Hashtags`: length, limit, read time and whether they are OK. | For the .NET team to cross-check their own length check while building it. **Not on the save path**: the .NET server must check 750/80 itself, so saving still works when the model server is down. |

### Share and the Bites admin (production)

Details and code for the site and app: [BITE_ADMIN.md](BITE_ADMIN.md). Needs `db/bite_admin.sql`
run once on the database (`503 admin_not_set_up` before that).

| Endpoint | What it does | When to call it |
|---|---|---|
| `POST /v1/bite/{biteId}/share` | Counts a share: `{"Channel": "whatsapp" \| "linkedin" \| "x" \| "facebook" \| "telegram" \| "email" \| "copy_link" \| "other"}`, with `X-Bonc-Token`. Once per member, Bite, channel and day. Answers the Bite's `Shares`. | The Share button, when the member picks where to share. |
| `GET /admin` | The Bites admin page: statistics, every Bite, members, removing Bites. Sign in with a BONC Admin or SuperAdmin account. | BONC's admins, in a browser. |
| `POST /v1/bite/admin/login`, `GET /v1/bite/admin/me` | The page's sign-in (through the backend's login) and its check. | The page. |
| `GET /v1/bite/admin/stats?Days=` | Totals, Bites per day, languages, locations, top contributors, trending, most shared / liked / viewed, removed Bites, repeat offenders. | The page's Overview. |
| `GET /v1/bite/admin/bites`, `GET /v1/bite/admin/bites/{biteId}` | Every Bite (search, filter, sort, page); one Bite in full with its comments and, if removed, who removed it and why. | The page's Bites tab and Bite panel. |
| `POST /v1/bite/admin/bites/{biteId}/remove` | Remove a Bite (hidden like the author's delete; who and why kept in `dbo.BiteRemovals`). | The Bite panel's Remove button. |
| `GET /v1/bite/admin/authors`, `/offenders` | Bites per member; repeat offenders (2+ Bites removed). | The page's Members tab. |

### Health and documentation (production, always open)

| Method and path | Use |
|---|---|
| `GET /health` | Liveness: the service process is up. Returns `{"status": "ok"}`. |
| `GET /ready` | Readiness: whether the model server is reachable (**503** if not). Also reports `model`, `prompt_version`, the limits, the queue length and `service_auth` (`open` or `enforced`). Use it for monitoring and after a deploy. |
| `GET /docs` | Swagger UI. |
| `GET /openapi.yaml` | The OpenAPI 3 spec, for generating clients. |
| `GET /` | Links to the docs and health checks (with the demo on, it redirects to `/bonc`). |

### Demo-only endpoints (local laptops only, `DEMO_PAGE=1`)

These exist only for the local `/bonc` and `/demo` test pages. On the server `DEMO_PAGE` is `0`,
so they return **404** there. **Do not build on them.** Members, likes, views and stats are
owned by the .NET backend; these are mocks that check nothing.

| Method and path | Use |
|---|---|
| `GET /bonc` | A test front end in the BONC look: feed, write an article, Bite preview, translate. |
| `GET /demo`, `/demo/samples.json`, `/demo/bite-length.js` | A developer test page with sample articles. |
| `GET` / `POST /v1/bite/settings` | Reads or changes the limits, queue size and temperature at runtime (the demo's Admin tab). Changes are not saved. |
| `GET /v1/bite/admin/logs` | Recent job history (Admin tab). |
| `DELETE /v1/bite/admin/bites/{id}` | Mock Bite delete (Admin tab). |
| `POST /api/userService/login`, `GET /api/userService/users`, `GET /api/userService/me` (also `/v1/auth/...`) | Mock login and "login as" a test member. |
| `POST /api/Article/like/{id}`, `POST /api/Bite/like/{id}`, `POST /v1/bite/{id}/like`, `POST /api/Post/togglePostLike` | Mock likes. |
| `POST /api/Bite/view/{id}`, `POST /api/Article/view/{id}`, `POST /v1/bite/{id}/view` | Mock view counts. |
| `GET /v1/bite/stats`, `GET /v1/bite/{id}/stats` (also `/api/Bite/stats...`) | Mock engagement stats. |

---

## Web UIs that create a Bite (local test pages)

The service has **three different web UIs** for creating a Bite. All of them came in the first
commit (`4a91eea`). They are test front ends served only with `DEMO_PAGE=1` (on a laptop, at
`http://127.0.0.1:8090`), not the real app. They show the two ways a client can use the API:
streamed, or in one round trip.

| | 1. "Publish as BONC Bite" preview | 2. "Create BONC Bite" 2-step form | 3. Developer demo |
|---|---|---|---|
| **Where** | `/bonc` | `/bonc` | `/demo` |
| **How to open it** | Publish an article, then **⚡ Publish as BONC Bite** in the "Your article is live" dialog; or **⚡ Make Bite** on your own post in the feed. **✎ Edit Bite** opens it on an existing Bite. | The **⚡ Create Bite** button in the top bar, the ⚡ button in the left rail, or the **⚡ Create BONC Bite** tab in the feed. | Open the page and pick a sample article, or paste one. |
| **What the author does** | Gets a Bite of the published article: picks a format, can turn on Advanced Bite and tick facts left out, edits, regenerates, publishes. | Step 1: pastes article text (or picks a post, or writes their own Bite), with an optional title, a format and the Bite's language. Step 2: reviews and edits the result, adds suggested tags, translates, posts. | Tries the API directly and sees the raw stream events. |
| **Text appears** | Live, word by word | All at once when finished | Live, word by word |
| **Create call** | `POST /v1/bite/summary` (no `Wait`) | `POST /v1/bite/summary` with `"Wait": true` | `POST /v1/bite/summary` (no `Wait`) |
| **Follow-up calls** | `GET /v1/bite/summary/{id}/stream`. `DELETE /v1/bite/summary/{id}` when the author closes the preview or switches format. `IncludeFacts` for "Rewrite with it". | `GET /v1/bite/languages` for the language picker. `POST /v1/bite/translate` (`Wait`) when the Bite language differs or the author taps Translate. | `GET /v1/bite/summary/{id}/stream`, `DELETE /v1/bite/summary/{id}`, `GET /demo/samples.json` |
| **On publish / post** | `POST /v1/bite/measure` (length and hashtags) | `POST /v1/bite/measure` (length and hashtags) | `POST /v1/bite/measure` |
| **Closest to** | What the mobile app should do (relayed by the .NET server) | A server-to-server caller that wants one answer | A developer checking the API |

---

## Quick test with curl

```bash
BASE=https://boncaistageapi.boncnetwork.com/svm/bites

# Is it up, and which prompt version is live?
curl -s $BASE/ready

# Create a Bite and wait for the result (one round trip; can take 1-2 minutes)
curl -s -X POST $BASE/v1/bite/summary -H 'Content-Type: application/json' \
  -d '{"Title":"","Body":"<paste a long article here>","Format":"brief","Wait":true}'

# Or start it and watch it being written
JOB=$(curl -s -X POST $BASE/v1/bite/summary -H 'Content-Type: application/json' \
  -d '{"Body":"<paste a long article here>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["Data"]["JobId"])')
curl -N $BASE/v1/bite/summary/$JOB/stream

# Translate a Bite into Hindi
curl -s -X POST $BASE/v1/bite/translate -H 'Content-Type: application/json' \
  -d '{"Headline":"GreenPack opens second Pune plant","Summary":"GreenPack opened its second plant in Chakan, Pune. It employs 120 people.","TargetLanguage":"hi","Wait":true}'

# The languages for the picker
curl -s $BASE/v1/bite/languages
```

## Timing and limits to plan for

- **One job runs at a time.** Bites and translations share one queue, because there is one model.
- A Bite takes **about 1 to 2 minutes** on the server's CPU, plus queue time. A translation is
  shorter.
- With `"Wait": true`, set your HTTP client's timeout above **12 minutes**. After that the
  service answers `504 timeout` with the `JobId`, and the job keeps running.
- Jobs are kept in memory for **15 minutes** after they finish, and are lost on a restart. A
  finished Bite is kept only when it is saved with `POST /v1/bite/draft/save`, the only way
  Bites are written (the backend only reads them).
- **Limits:**
  - Summary: 750 characters, headline: 80. Spaces are not counted; letters, digits,
    punctuation and emoji count 1 each.
  - Hashtags: up to 5, each up to 30 characters. They never count towards the 750.
  - `POST /v1/bite/draft/save` checks the author's edited text on every save: `Summary` 750 by
    this rule, `Title` 150, up to 30 hashtags of up to 100 characters.
