# Contract: Bite summarizer API (AI/ML team → .NET team)

**Status:** DRAFT. Proposed by the AI/ML team; needs the .NET team's sign-off.
**Producer:** `bite_service/` (Flask, on the Bite model VPS, in front of Ollama running the BONC B&G AI model)
**Consumer:** the BONC ASP.NET Core server. Nothing else calls this service.

## Who does what

| The .NET server | This service |
|---|---|
| Authenticates the member (JWT) | Authenticates the .NET server (`SERVICE_TOKEN`) |
| Checks the member **owns** the article and it is **approved and published** | Trusts that check: it never sees a member |
| Loads the article text from its own database by id. **Never takes text from the app.** | Receives `Title` + `Body` from the .NET server |
| Rate-limits generation per member per day | Runs one job at a time and reports each job's place in line |
| Relays the SSE stream to the app's preview | Streams the headline, then the summary, as they are generated |
| Stores Bites, serves the feed, likes, saves, views | Stores nothing. Jobs live in memory for 15 minutes |
| **Checks 750 / 80 on every save of the author's edits** (see "Length rule") | Guarantees what *it* returns is within 750 / 80 |
| Offers manual writing when a job fails | Fails fast with a stable `code` |

Bites are not moderated. This service doesn't call the moderation service, and nothing in it
assumes that Bite text was moderated.

## Auth

None: the endpoints are open to all. If the server sets `SERVICE_TOKEN`, every `/v1/bite/*` call
needs `Authorization: Bearer <SERVICE_TOKEN>` (the scheme the moderation service uses) and
`GET /ready` reports `service_auth: "enforced"`. `GET /health` and `GET /ready` are always open.

**API docs:** Swagger UI at `GET /docs`, the OpenAPI spec at `GET /openapi.yaml`. Both are
always served, and "Try it out" works against the live service.

## Envelope

Every JSON response is the company `ApiResponse<T>`: `Success`, `Message`, `Data`. Refusals have
`Success: false` and `Data.code` (stable, branch on it) and `Data.message` (prose, may change).

## `POST /v1/bite/jobs`: create a Bite

This is the **only** endpoint that creates a Bite. (`POST /v1/bite/create`, added on 9 Dec, is
gone: it is this endpoint with `"Wait": true`.)

```json
{
  "Title": "We opened our second plant in Pune",
  "Body": "<h2>Why we built a second plant</h2><p>When we started GreenPack ...</p>",
  "BodyFormat": "html",
  "SourceType": "article",
  "ContentId": "3f6c2a1e-...",
  "Format": "brief",
  "Advanced": false
}
```

| Field | Required | Notes |
|---|---|---|
| `Body` | yes | The article body as stored. HTML or plain text. Max 100,000 characters (413 above). `ArticleContent` or `Content` are accepted as the same field when `Body` is absent. |
| `Title` | no | Max 1,000 characters. |
| `BodyFormat` | no | `html`, `text` or `auto` (default, sniffed). |
| `SourceType` | no | `article` (default), `network_article`, `post`, `group_post`. Not used for scoring. Used with `ContentId` to deduplicate. |
| `ContentId` | no, but send it | The article id. String or integer, max 128 characters. A second POST for the same `SourceType` + `ContentId` + `Format` + `Advanced` while a job is queued or running returns **that same job** (202, `Message: "A job for this content is already in progress."`), so a double tap costs nothing. A different `Format`, `Advanced` switched, or different `IncludeFacts`, is a separate job. |
| `Format` | no | The shape of the Bite (see "Formats" below): `brief` (default), `highlights`, `brief_highlights`, `highlights_takeaway`. |
| `Advanced` | no | `true` for an **Advanced Bite** (see below): built on the article's facts and exact figures. Works with every `Format`. Default `false`. Anything but `true`/`false`/`null` is `400 invalid_field`. |
| `Wait` | no | `true`: the response comes when the Bite is finished (see "Waiting for the result" below). Default `false`: 202 at once, then stream or poll. |
| `IncludeFacts` | no | Facts the author wants in the Bite, usually ones a previous Advanced Bite left out (`Result.Facts` with `Used: false`): a list of up to 12 strings, each up to 200 characters. Makes the request an Advanced Bite. See "Adding a fact that was left out". |

**202: queued.** Open the stream next:

```json
{"Success": true, "Message": "Job queued.", "Data": {
  "JobId": "b574b59c0ff94d0fbeb77c3d11d22dad", "Status": "queued",
  "Position": 3, "EstimatedWaitSec": 150,
  "SourceType": "article", "ContentId": "3f6c2a1e-...",
  "Partial": {"Headline": "", "Summary": ""}, "Result": null, "Error": null,
  "CreatedAt": "2026-11-21T16:36:05.076Z", "StartedAt": null, "FinishedAt": null,
  "LastEventId": 1, "StreamUrl": "/v1/bite/jobs/b574b59c0ff94d0fbeb77c3d11d22dad/stream"}}
```

**Short articles are queued too.** If the article is already 750 characters or shorter and
`Format` is `brief`, the author's own text is the Bite (`Data.Result.Source` is `"original"`),
but the job still goes through the queue (202): the model reads the article to find its key
terms and hashtags. That call is short (no summary to write), and the stream sends the
author's text at once as `headline` / `summary` events. If the model is down, the job still
succeeds with the author's text and whatever hashtags the author wrote in the article.
(The `200` "already done" answer is no longer sent; handle it anyway if it is cheap to keep.)

Refusals: `400 invalid_json` / `invalid_field` (with `Data.field`), `413 body_too_large`,
`422 empty_article` (no text after stripping HTML), `401 unauthorized`,
`503 queue_full` with a `Retry-After` header (offer manual writing, or retry).

### Waiting for the result: `"Wait": true`

For a caller that wants one round trip and no stream. The job goes through the same queue,
and the response comes when it is done:

- **200**: `Data` is the job snapshot above with `Status: "succeeded"` and `Result` filled in
  (the same `Result` as the stream's `done` event).
- The job failed: the failure as an error, with the same `code` as the stream's `failed` event:
  `503 unavailable`, `504 timeout`, `502 bad_response`, `422 invalid_output` / `empty_summary`,
  `500 internal_error`.
- Still not done after 3 × `llm.total_timeout_sec` (12 minutes by default, e.g. a long queue):
  `504 timeout` with `Data.JobId` and `Data.StreamUrl`. The job keeps running, so follow it there.

Set the HTTP client's timeout above that. The app should still use the stream: the author sees
the Bite being written instead of a spinner.

## Languages

A Bite is always written in its **article's own language**, whatever it is: Hindi stays Hindi
in Devanagari, Tamil stays Tamil, Urdu stays Urdu, Hinglish stays Hinglish. It is a summary,
never a translation, and there is no field to ask for another language. Checked on the real
model (BONC B&G AI) with English, Hindi, Hinglish, Marathi, Bengali, Tamil and Urdu articles;
the service also recognises Gujarati, Punjabi, Odia, Telugu, Kannada and Malayalam.

If the Bite comes back in a different script from the article (a 2B model sometimes answers a
Hindi article in English), the service asks for it once more in the article's language
(`reset` with `wrong_language`) and flags it with `script_mismatch` if it still is not.
A Hinglish article answered in English is the same script, so it is checked by words instead
(English function words such as "the", "with", "and", with hardly any Hindi ones such as
"hai", "mein", "ne"). That retry starts again from the article, with a reminder to write in
Hinglish (the model tends to repeat English it can see), and `language_mismatch` flags it if it is
still English.
Figures are checked in any digit system: `২৬ কোটি` in a Bengali Bite matches `26 crore`.

`Result.Language` is the article's (and so the Bite's) language code when the service can tell:
`en`, `hi`, `hi-Latn` (Hinglish), `mr`, `bn`, `gu`, `pa`, `or`, `ta`, `te`, `kn`, `ml`, `ur`.
Hindi and Marathi, and English and Hinglish, are told apart by their common words. `null` for
anything else (a French article: the Bite is still French). `Result.Script` is the script the
Bite is written in.

## Formats

The author picks how the Bite reads. Creating a Bite starts with `brief`, the single paragraph.
The app offers the other three as alternatives; each one is a new `POST /v1/bite/jobs` with
that `Format`.

| `Format` | Label to show | Shape |
|---|---|---|
| `brief` | Brief | One paragraph (the default) |
| `highlights` | Highlights | Bullet points only: the model picks how many from the article, usually 3 to 5, at most 7 |
| `brief_highlights` | Brief + Highlights | 1 or 2 sentences, then bullet points (2 to 7) |
| `highlights_takeaway` | Highlights + Takeaway | Bullet points (2 to 7), then 1 or 2 sentences to close |

**Every format comes back as one `Summary` string.** Pieces are separated by a line break
(`
`), and a bullet point is a line that starts with `• ` (U+2022 and a space):

```text
Our Pune pump company started a six-month pilot with two suppliers.
• Forecast shared with suppliers every Monday
• Fortnightly review calls
• On-time delivery, defect rate and documentation tracked monthly
```

- **Store** `Summary` as it is, line breaks included, and store `Result.Format` with the Bite.
- **Render** every line that starts with `•` as a bullet, and every other line as a paragraph.
  Do this whatever the stored `Format` is: authors can add or remove bullets while editing.
- **Length rule:** unchanged. Line breaks are whitespace and count 0, and each `•` counts 1.
- **Read time:** unchanged (words split on whitespace; a lone `•` counts as a word).
- The **stream** still sends `headline` and `summary` deltas; for a bulleted format the summary
  deltas already contain the line breaks and bullets.
- Generating a second format of the same article is much faster than the first one: the
  model server reuses the article part of the prompt from its cache.

## Advanced Bite

An option on top of any format, labelled **Advanced Bite** in the app, for articles where the
standard Bite came out general ("the company is improving supplier coordination") and left out
the numbers. With `"Advanced": true`:

- the model reads more of a long article (about 1,400 tokens of it instead of 700), because the
  figures are often past the opening;
- it first copies the article's concrete facts (figures with their units, dates, names, places)
  into a list, then writes the Bite from them, using at least 5 figures (all of them if the article
  has fewer);
- the service checks every fact against the article (a fact with a figure the article doesn't
  have is dropped), checks which facts the Bite really carries, and asks the model **once more**
  (`reset` with `Reason: "missing_facts"`) when the Bite carries too few figures or contains a
  number that is not in the article. The second answer is kept only if it is better on those two
  counts.

Same length limits (750 / 80), same `Summary` string, same `Format` shapes. It is slower: the
facts are written before the headline (the stream sends a `fact` event for each), and the retry
may run. A short article (`brief`, 750 characters or fewer) is still used as is, since it
already holds every fact. Store `Result.Advanced` with the Bite.

### Adding a fact that was left out

`Result.Facts` marks each fact `Used: false` when the Bite does not carry it. The app offers
two ways to bring one in, and the author ticks which facts:

- **Insert into text** (no call here): the app appends the fact to the author's draft, as a
  `• ` line in a bulleted Bite or as a sentence otherwise, and leaves it selected to reword.
  It is an ordinary edit: the length rule still applies on save.
- **Rewrite with it**: a new `POST /v1/bite/jobs` with the same article, `Format` and
  `"IncludeFacts": ["20 November 2026"]`. The model must work every one of them in, keeping
  within the limits (it drops a weaker point to make room). The service ignores any fact whose
  figures are not in the article, and spends its fact retry if the first answer still leaves one
  out. In the result, those facts come first in `Facts` with `"Asked": true`. If one is still
  `Used: false`, offer "Insert into text" for it.

To keep the marks right while the author edits, the app can re-run the same check
(app/facts.py): a fact with figures is in the Bite when all its figures are (digits compared
after removing grouping commas, Devanagari digits as ASCII); a fact without figures, when at
least half its words of 4+ letters appear, compared on their first 5 letters.

## `GET /v1/bite/jobs/{id}/stream`: live progress (SSE)

`text/event-stream`. Every event has an `id`, which is its sequence number in the job. To resume
after a dropped connection, send `Last-Event-ID: <last id>` (or `?after=<id>`) and nothing is
missed or repeated. The stream ends after `done`, `failed` or `cancelled`. While the job waits,
a `: keep-alive` comment arrives every 15 s.

| `event` | `data` | App should |
|---|---|---|
| `queue` | `{"Position": 3, "EstimatedWaitSec": 150}` | show "You're #3 in line" |
| `started` | `{"Position": 0}` | show the empty card, typing |
| `fact` | `{"Text": "lead time rose from 9 to 14 days"}` | Advanced Bite only, before the headline: one fact found in the article. Optional to show ("Collecting facts: 4 found") |
| `headline` | `{"Delta": "Green"}` | append to the headline |
| `summary` | `{"Delta": "Pack opened"}` | append to the summary |
| `reset` | `{"Attempt": 2, "Reason": "too_long"}` | clear both fields (and any facts shown): the model is writing it again (`too_long`: over 750; `too_short`: under 500 characters and under half the article, so it is asked for more detail once; `missing_facts`: Advanced Bite only, it left out the article's figures or wrote a number that is not there; `wrong_language`: the headline or summary came back in another script than the article (a Hindi or Tamil article's Bite in Latin letters, or the reverse), or a Hinglish article's Bite came back in English, so it is written again in the article's language once; `repeated_points`: the model looped, writing the same bullet point again and again, so it starts once more from the article; `invalid_output`) |
| `done` | `{"Result": {...}}` | **replace** the streamed text with `Result.Headline` / `Result.Summary` |
| `failed` | `{"code": "timeout", "message": "..."}` | offer manual writing |
| `cancelled` | `{"code": "cancelled", ...}` | nothing |

**Streamed text is a draft of the draft.** It's the model's raw output before cleaning
and the length check. Only `done.Result` is the text to show for review and to store.

Relaying: the .NET server should forward these events to the app as they arrive, without
buffering, rather than making the app call this service. A job can sit in the queue for a few
minutes before its first token, so set the relay's read timeout to at least 5 minutes.

## `GET /v1/bite/jobs/{id}`: snapshot

The same `Data` as the POST, for polling instead of streaming. `Partial` holds the text so far.
`404 job_not_found` means the job expired (15 minutes after finishing) or the service restarted.
Either way, treat it as failed and offer manual writing.

## `DELETE /v1/bite/jobs/{id}`: cancel

Call this when the author leaves the preview. A waiting job leaves the queue at once. A running
job stops at its next token. If it's still reading the prompt, it can take up to the first-token
timeout to stop.

## The result

```json
{
  "Headline": "🌱 GreenPack opens its second plant in Pune",
  "Summary": "We opened our second plant in Chakan, Pune last month ...",
  "Source": "model",
  "CharCount": 491, "HeadlineCharCount": 43,
  "CountRule": "word_chars", "MaxChars": 750, "HeadlineMaxChars": 80,
  "ReadTimeSec": 25,
  "Script": "latin",
  "Language": "en",
  "Attempts": 1,
  "Cut": "none",
  "InputTruncated": true,
  "Warnings": [{"Code": "number_not_in_source", "Values": ["150"]}],
  "Model": "BONC B&G AI",
  "PromptVersion": "bite-summary-v13",
  "Timing": {"TtftMs": 31000, "TotalMs": 58000, "PromptTokens": 1012, "CompletionTokens": 162},
  "Format": "brief",
  "Hashtags": ["#CompostablePackaging", "#Pune", "#GreenPack"],
  "KeyTerms": ["GreenPack Industries", "compostable packaging", "Chakan", "Pune", "FMCG brands"],
  "Advanced": false,
  "Facts": []
}
```

| Field | Use |
|---|---|
| `Headline`, `Summary` | The draft for the author's preview. Never publish without the author confirming. |
| `Source` | `model`, or `original` when the article was short enough to use as is. |
| `CharCount`, `HeadlineCharCount`, `CountRule` | Measured with the length rule below (`word_chars`). Always ≤ `MaxChars` / `HeadlineMaxChars`. |
| `ReadTimeSec` | The "20 sec read" label. Recompute after edits (formula below). |
| `Script` | The script the Summary is written in: `latin`, `devanagari`, `bengali`, `gurmukhi`, `gujarati`, `oriya`, `tamil`, `telugu`, `kannada`, `malayalam`, `sinhala`, `arabic` (Urdu too), `cyrillic`, `greek`, `hebrew`, `thai`, `hangul`, `cjk`, `other`; `mixed` when no script has 80% of the letters, `unknown` when there are none. Hinglish in Latin letters reads as `latin`. Treat it as an open string: more values may come. |
| `Language` | The Bite's language code, which is always its article's (see "Languages"), or `null` when the service could not tell. Store it with the Bite. |
| `Cut` | `none`, or how the text was shortened: `point` (whole bullet points dropped from the end), `sentence`, `word` (ends with "…"), or `hard`. |
| `Format` | The format this Bite was written in. Store it with the Bite. |
| `Hashtags` | 0 to 5 suggested topic tags, each `"#Tag"`. Their own field: never inside `Summary` or `Headline`, and **not counted in the 750**. Usually 3 to 5; can be empty (the model gave none it could back up from the article, or it was down). The author may edit them; see "Hashtags" below. |
| `KeyTerms` | 0 to 8 important terms the model found in the article (products, companies, places, industries, programmes, events), as written there. The hashtags are picked from them. Show them to the author as one-tap hashtag suggestions; storing them is optional. |
| `Advanced` | Whether this is an Advanced Bite. Store it with the Bite. |
| `Facts` | Advanced Bite only (else `[]`): up to 12 facts from the article, each `{"Text": "3,400 stainless steel impellers", "Used": true, "Asked": false}`, where `Used` says whether the Bite carries it and `Asked` whether the author asked for it (`IncludeFacts`; those come first). Show them to the author as a checklist so they can add a fact left out; storing them is optional. |
| `Warnings` | Things the preview should point the author at (table below). They are advisory and never block publishing. |
| `Model`, `PromptVersion` | Store with the Bite (`model_name` / `model_version` in the data model). `Model` is always `"BONC B&G AI"` (or `null` for a short article used as it is). |
| `Timing` | For the generation-job record. |

| Warning `Code` | Meaning | Preview hint |
|---|---|---|
| `number_not_in_source` | A figure in the Bite does not appear in the article (`Values` lists them). Reformatted figures ("2.5 lakh" for "2,50,000") are flagged too. | "Check these numbers" |
| `script_mismatch` | The headline or summary is in another script than the article, even after the `wrong_language` retry. `Values`: [the article's script, the script it is in]. | "This summary is in a different language from your article" |
| `language_mismatch` | A Hinglish article's headline or summary is in English, even after the `wrong_language` retry. `Values`: [the article's language, the Bite's language], i.e. `["hi-Latn", "en"]`. | "This summary is in a different language from your article" |
| `summary_cut` | The model ran long and the end was cut. | "We shortened this. Check the ending." |
| `model_stopped_early` | The model hit its output cap mid-sentence. The unfinished sentence was removed and the rest kept. | "Check the ending." |
| `input_truncated` | The article was long, so the model saw its start, its headings and its last paragraph only. | (informational) |
| `facts_left_out` | Advanced Bite only: facts with figures that are not in the Bite (`Values` lists them). | "These facts aren't in the Bite" |

## Length rule: the .NET server must implement this exactly

The author may edit the headline and summary freely, and the edits are not moderated. The only
guardrail is length, and it **must be enforced by the .NET server on every save** (create and
every edit), never only in the app. This service never sees the edits.

**A character is a visible character inside the words. Spaces are not counted.** This was
decided by product on 2026-11-21. Letters, digits, punctuation and emoji count 1 each. Spaces,
tabs and line breaks count 0. A Hindi conjunct counts as one character, as a reader sees it:

| Text | Count |
|---|---|
| `Hello world` | 10 |
| `नमस्ते दुनिया` | 6 (न म स्ते · दु नि या) |
| `क्ष` | 1 |
| `₹5,00,000` | 9 |
| `👨‍👩‍👧` | 1 |

In Unicode terms: split the text into grapheme clusters. Join a cluster that ends in a linking
virama to the next cluster when that one starts with a letter. Count every cluster that is not
all whitespace. The join step is what makes .NET and Python agree. Unicode 15.1 started gluing
conjuncts itself, Python already does, and .NET 8 does not. Joining after a virama gives the
same answer on every version:

```csharp
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;

public static class BiteLength
{
    public const int MaxSummary = 750;
    public const int MaxHeadline = 80;

    // The viramas that join conjuncts (Unicode 15.1 InCB=Linker): Devanagari, Bengali,
    // Gujarati, Oriya, Telugu, Malayalam.
    static readonly int[] Linkers = { 0x094D, 0x09CD, 0x0ACD, 0x0B4D, 0x0C4D, 0x0D4D };

    // Requires .NET 5 or later (StringInfo became grapheme-cluster aware in .NET 5).
    public static int Count(string text)
    {
        int total = 0;
        bool joinNext = false;
        var e = StringInfo.GetTextElementEnumerator(text);
        while (e.MoveNext())
        {
            var runes = e.GetTextElement().EnumerateRunes().ToList();
            bool joined = joinNext && Rune.IsLetter(runes[0]);
            bool space = runes.All(Rune.IsWhiteSpace);
            if (!joined && !space) total++;
            joinNext = (joined || !space) ? EndsWithLinker(runes) : false;
        }
        return total;
    }

    static bool EndsWithLinker(List<Rune> runes)
    {
        for (int i = runes.Count - 1; i >= 0; i--)
        {
            if (Linkers.Contains(runes[i].Value)) return true;
            var cat = Rune.GetUnicodeCategory(runes[i]);
            if (runes[i].Value == 0x200D || cat == UnicodeCategory.NonSpacingMark
                || cat == UnicodeCategory.EnclosingMark) continue;
            return false;
        }
        return false;
    }
}
```

- Trim the text, then count. Store the trimmed text.
- Over the limit, or empty: refuse the save with a validation error. Don't truncate the author's text.
- **Test vectors:** `contracts/bite_length_vectors.json`. Every row's `length` must equal
  `BiteLength.Count(text)`. The Python service and the demo page's JavaScript are both tested
  against the same file. If the .NET result ever disagrees, stored Bites can exceed 750.
- `POST /v1/bite/measure` with `{"Headline": "...", "Summary": "..."}` returns this service's
  count, for cross-checking while you build. **Don't call it on the save path**: edits must keep
  working when the model VPS is down.
- Spaces are free, so a 750-character Bite is about 880 characters with spaces in English. The
  card layout should allow for that.

**Read time** (to recompute after edits): words = the text split on whitespace;
`seconds = ceil(words × 60 / 200 / 5) × 5`, minimum 5.

## Hashtags: the .NET server checks the author's list too

Hashtags are a list stored with the Bite, separate from the text. The model first lists the
article's key terms (`KeyTerms`), then picks 3 to 5 of them as hashtags; any hashtag or term
that shares no word with the article is dropped. Hashtags the author already wrote in the
article come first. Hashtags are in the article's own language and script (`#দার্জিলিং`,
`#नाशिक`): when the model translated every one of them into English, they are made from the key
terms instead. This happens for short articles used as is too. The author may add,
remove or edit them, and the server must check the list **on every save**:

- At most **5** hashtags, no duplicates (compare case-insensitively). An empty list is fine.
- Each one is `#` then letters, marks, digits or `_`, no spaces or punctuation, with at least one letter:
  `^#(?=[\p{L}\p{M}\p{N}_]*\p{L})[\p{L}\p{M}\p{N}_]+$` (.NET: `\p{M}` is fine; use `RegexOptions.None`).
  `#पैकेजिंग` and `#FY26_Results` are valid; `#2026`, `#Supply-Chain` and `#two words` are not.
- At most **30** characters after the `#`, counted with `BiteLength.Count`.
- Refuse an invalid list with a validation error rather than fixing it silently.
- They never count towards the 750 of the summary or the 80 of the headline.

`POST /v1/bite/measure` accepts an optional `"Hashtags": [...]` and returns
`Data.Hashtags = {"Count", "Max", "Ok", "Invalid": [...], "Duplicates": [...]}` for cross-checking.

## Failure codes (`failed.code`, `Data.Error.code`)

| Code | Meaning |
|---|---|
| `unavailable` | Model server down, unreachable or overloaded |
| `timeout` | No first token within 120 s, or over 240 s in total |
| `bad_response` | The model server answered with something unusable |
| `invalid_output` | The model's output did not parse, after a retry |
| `empty_summary` | The model returned an empty summary, after a retry |
| `internal_error` | A bug in this service. Report it. |

All of them mean the same thing to the author: "We couldn't write this one, so write it yourself."
The article is already published, so a failure here never affects it.

## Regenerate

`POST /v1/bite/jobs` again with the same `ContentId` once the previous job has finished. It
gets a new job. While the previous job is still running, the POST returns that job instead.

## Sizing

One job at a time. Expected on the CPU VPS with BONC B&G AI, from `started` to `done`:
about 1 to 2 minutes, plus queue time (estimated from laptop CPU measurements; see
deploy/README.md). Real numbers will come from `deploy/bench.sh` on the box.
A draft that comes back too short is written a second time (`reset` with `too_short`), which
can double that job's time.

## Not part of this contract: demo-only routes

The service also has routes that exist only for the local `/bonc` demo, and only when
`DEMO_PAGE=1`. On a real server they return `404`. **Do not build on them.**

- `GET`/`POST /v1/bite/settings` and `GET /v1/bite/admin/logs`, `DELETE /v1/bite/admin/bites/{id}`:
  the demo's Admin tab. They need the service token when one is set. The limits above
  (750 / 80, `word_chars`) are fixed by this contract, and your length check must stay
  the same as ours, so they never change at runtime on a real server.
- `/api/userService/*`, `/api/Article/like/*`, `/api/Post/togglePostLike`, `/api/Bite/view/*` and
  the `/stats` routes: stand-ins for members, likes and views, which are yours. They let the
  demo show those features. They are mocks, and they check nothing.
