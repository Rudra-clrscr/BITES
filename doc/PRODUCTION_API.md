# BONC Bite API in production

The production Bite API went live on 17 Dec 2026. It is the same service as staging, with the
same paths, requests and answers. It makes Bites for **www.boncnetwork.com** and the app, and
saves them to the **production** database.

| | |
|---|---|
| **Base URL** | `https://boncaiprodapi.boncnetwork.com/svm/bites` |
| **Swagger UI** | https://boncaiprodapi.boncnetwork.com/svm/bites/docs ("Try it out" calls production: Bites saved from it are real) |
| **OpenAPI spec** | https://boncaiprodapi.boncnetwork.com/svm/bites/openapi.yaml |
| **Ready check** | https://boncaiprodapi.boncnetwork.com/svm/bites/ready |
| **Auth** | None: the API is open, as on staging. Saving and deleting also need the member's sign-in token (`X-Bonc-Token`). |
| **Every endpoint in detail** | [API_ENDPOINTS.md](API_ENDPOINTS.md) |
| **Create Bite (draft, save, delete)** | [BITE_DRAFT_AND_SAVE.md](BITE_DRAFT_AND_SAVE.md) |

Every answer uses the envelope `{ "Success", "Message", "Data" }`. On a refusal, `Success` is
`false` and `Data.code` is a stable code to branch on.

---

## 1. Staging and production side by side

Code built against staging works on production by changing only the base URL.

| | Staging | Production |
|---|---|---|
| Base URL | `https://boncaistageapi.boncnetwork.com/svm/bites` | `https://boncaiprodapi.boncnetwork.com/svm/bites` |
| Used by | stage.boncnetwork.com, test builds of the app | www.boncnetwork.com, the released app |
| Paths, requests, answers | the same | the same |
| Member token (`X-Bonc-Token`) checked with | `https://stageapi.boncnetwork.com` | `https://api.boncnetwork.com` |
| Bites saved to | `RN_BoncNetwork_Staging` | `RN_BoncNetwork_Prod` |
| Model | BONC B&G AI | BONC B&G AI (the same one) |
| Prompt version | `/ready` → `prompt_version` | `/ready` → `prompt_version` |

**Don't mix the two.** A job is only found at the address that created it: a `JobId` from
staging gives `404 job_not_found` on production. Member tokens, `UserRowId`s and `BiteId`s also
differ between the two databases. A staging token sent to production gives
`401 member_unauthorized`.

---

## 2. The endpoints

### Making a Bite

| Endpoint | What it does | When to call it |
|---|---|---|
| `POST /v1/bite/summary` | Starts a Bite from an article. Answers **202** with a `JobId` and `StreamUrl`, or **200** with the finished Bite when the body has `"Wait": true`. | A Bite made while publishing an article. Saved like every Bite, with `POST /v1/bite/draft/save`. |
| `GET /v1/bite/summary/{id}/stream` | The Bite as it is written (Server-Sent Events): `queue`, `started`, `headline`, `summary`, then `done` with the final `Result`. | To show the Bite being written live. |
| `GET /v1/bite/summary/{id}` | A snapshot of the job: `Status`, `Position`, text so far, `Result` when done. | To poll instead of streaming, or after reconnecting. |
| `DELETE /v1/bite/summary/{id}` | Cancels the job. | When the author leaves the preview. This frees the model for the next person. |

### Create Bite: written and saved by this service

| Endpoint | What it does | When to call it |
|---|---|---|
| `POST /v1/bite/draft` | Works like `POST /v1/bite/summary`, and every answer also carries `Data.BitePost`: the finished Bite, ready to save. | The "Create Bite" screen. |
| `GET /v1/bite/draft/{id}/stream`, `GET` / `DELETE /v1/bite/draft/{id}` | Stream, snapshot and cancel, as above. | |
| `POST /v1/bite/draft/save` | Saves the author's final Bite to the **production** database (`dbo.Bites` and its hashtags) as the member whose token comes in `X-Bonc-Token`. Same body, rules and messages as the backend's `POST /api/bites`. | When the author presses **Post**. |
| `DELETE /v1/bite/draft/save/{biteId}` | Deletes a saved Bite the backend's way: it is hidden (`IsDeleted = 1`), not removed. Only the author or an Admin/SuperAdmin. | When the author deletes their Bite. |
| `POST /v1/bite/lookup` | Which of up to 50 posts or articles already have a Bite: `BiteId`, `ReadTimeSec` and more for each that does; the others are left out. | Once per feed page: "⚡ View BONC Bite · {N}s read" for the ids that come back, "Make a Bite" for the rest. Simpler since 18 Dec: the post's or article's own `BiteId` column says the same with no call. |

### Translating

| Endpoint | What it does |
|---|---|
| `GET /v1/bite/languages` | The 24 languages a Bite can be translated into. Can be cached. |
| `POST /v1/bite/translate` | Translates a Bite's headline, summary and hashtags. `"Wait": true` returns the result; otherwise follow `GET /v1/bite/translate/{id}/stream`. |
| `GET` / `DELETE /v1/bite/translate/{id}` | Snapshot and cancel for a translation job. |

### Checks

| Endpoint | What it does |
|---|---|
| `GET /health` | The service is up: `{"status": "ok"}`. |
| `GET /ready` | The model is reachable (**503** if not), plus the prompt version, limits and queue length. Use it for monitoring. |
| `POST /v1/bite/measure` | Applies the 750/80 length rule to a headline and summary. For cross-checking only. |

**Not on production:** the test pages and mock endpoints (`/bonc`, `/demo`, the mock login, likes,
views, stats, settings and admin logs) answer `404`. The old `/v1/bite/jobs/...` paths still work
but are deprecated: use `/v1/bite/summary/...`.

---

## 3. Saving a Bite: the member's production token

`POST /v1/bite/draft/save` and `DELETE /v1/bite/draft/save/{biteId}` act as a member:

```
X-Bonc-Token: <the member's production AuthToken>
```

- **App:** the `AuthToken` the released app gets from the production backend's login.
- **Web:** the same token from www.boncnetwork.com's sign-in.

The service asks `https://api.boncnetwork.com/api/userService/getUserDetail` whose token it is,
and saves the Bite as that member. An `AuthorId` in the body is ignored, so nobody can post as
someone else.

**Web pages:** this service does not send CORS headers yet. A page on www.boncnetwork.com can't
call it straight from the browser. Call it through your own server until CORS is turned on for
the BONC web origins.

---

## 4. Typical flows

This service is the only one that writes Bites: both flows save with `POST /v1/bite/draft/save`.
The backend only reads them (feed, Bite detail).

**Bite while publishing an article:**

```
POST /v1/bite/summary  {"Body": "...", "Title": "...", "ContentId": "<article id>"}  → 202, JobId, BiteId
GET  /v1/bite/summary/{JobId}/stream   → headline / summary text … done (Result)
POST /v1/bite/draft/save   X-Bonc-Token: <token>   body built from Result (BITE_DRAFT_AND_SAVE.md §5)
```

**Create Bite:**

```
POST /v1/bite/draft    {"Body": "...", "ContentId": "<post id>", "SourceType": "post"}  → 202, JobId, BiteId
GET  /v1/bite/draft/{JobId}/stream     → … done (Result + BitePost)
POST /v1/bite/draft/save   X-Bonc-Token: <token>   body: BitePost + edits + card look  → saved Bite, BiteId
```

Every create answer has **`BiteId`** from the start: the save writes the Bite under it (send it
back as `BiteId`; `BitePost` has it), so `GET /api/bites/{BiteId}` finds the Bite once it is
posted. A second save of the same `BiteId` is refused (`409 bite_already_saved`).

Field-by-field request and answer tables are in [API_ENDPOINTS.md](API_ENDPOINTS.md) and
[BITE_DRAFT_AND_SAVE.md](BITE_DRAFT_AND_SAVE.md).

---

## 5. Errors to handle

| HTTP | `Data.code` | Meaning | What to do |
|---|---|---|---|
| 400 | `invalid_field`, `invalid_json` | The request is wrong; `Message` says which field. | Fix the request. |
| 401 | `member_unauthorized` | The backend refused the member's token (expired, or a staging token). | Send the member to sign in again. |
| 403 | | Deleting someone else's Bite. | Show "Only the author can delete this Bite." |
| 404 | `job_not_found` | The job expired (15 minutes after it finished), the service restarted, or the `JobId` came from staging. | Treat as failed; start again. |
| 404 | `bite_not_found` | No such Bite to delete. | |
| 409 | `bite_already_saved` | This `BiteId` was already posted (a double tap on Post). Nothing was written. | Show the Bite already posted. |
| 413 | `body_too_large` | The article is over 100,000 characters. | |
| 422 | `empty_article`, `invalid_output` | Nothing to summarize, or the model failed after its retries. | Offer manual writing. |
| 503 | `queue_full` | 20 jobs are already waiting. | Retry in a minute. |
| 503 | `unavailable`, `db_unavailable`, `auth_unavailable` | The model, the database or the backend could not be reached. | Retry later; offer manual writing. |
| 504 | `timeout` | `"Wait": true` waited too long. The job keeps running: `Data` has its `JobId`. | Follow the job instead. |

---

## 6. Timing and limits

- **One job at a time.** Production and staging share the model, which writes one Bite at a
  time. A production Bite waits while a staging Bite is being written. `Data.EstimatedWaitSec`
  and the stream's `queue` event count production's own queue only.
- A Bite takes **about 1 to 2 minutes**, plus any wait. A translation is shorter.
- **Client timeouts:** with `"Wait": true`, set the HTTP timeout above **12 minutes**. When
  polling or streaming, don't give up after a fixed few minutes: allow for the queue
  (`EstimatedWaitSec` + about 3 minutes), and send `DELETE` only when the author leaves.
- Jobs are kept in memory for 15 minutes after they finish and are lost on a restart.
- **Limits:** summary 750 characters, headline 80 (spaces don't count; an Indic conjunct counts 1);
  up to 5 hashtags of up to 30 characters, which don't count towards the 750. On save,
  `POST /v1/bite/draft/save` checks the author's edited text: `Summary` 750, `Title` 150, up to
  30 hashtags of up to 100 characters.

---

## 7. Quick test with curl

```bash
BASE=https://boncaiprodapi.boncnetwork.com/svm/bites

# Up, and which prompt version is live?
curl -s $BASE/ready

# Make a Bite and wait for it (1-2 minutes). This only writes text; nothing is saved.
curl -s -X POST $BASE/v1/bite/summary -H 'Content-Type: application/json' \
  -d '{"Body":"<paste a long article here>","Wait":true}'

# Or start it and watch it being written
JOB=$(curl -s -X POST $BASE/v1/bite/summary -H 'Content-Type: application/json' \
  -d '{"Body":"<paste a long article here>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["Data"]["JobId"])')
curl -N $BASE/v1/bite/summary/$JOB/stream
```

`POST /v1/bite/draft/save` writes a real Bite to the production database under the member whose
token is sent. Test saving on staging, and on production only with your own account.

---

## 8. Where it runs (AI/ML team)

| | |
|---|---|
| Server | The same VPS as staging (77.216.146.113). The domain also serves resume autofill (`/svm/`) and AI moderation. |
| Clone | `/opt/bonc-bite-prod`, `deploy/.env` with `DEPLOY_ENV=prod` |
| Container | `bonc-bite-prod-bite-api-1` on `127.0.0.1:8091`. It uses staging's model container, `bonc-bite-ollama-1`, so **staging must stay up**. |
| Database login | `bonc_bite_prod` on `RN_BoncNetwork_Prod`, with only the rights saving needs |
| Update | `cd /opt/bonc-bite-prod && sudo bash deploy/update.sh` |
| Logs | `sudo docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env logs -f bite-api` |

Setup, nginx and model sharing are explained in
[deploy/README.md](../deploy/README.md#production-copy-boncaiprodapiboncnetworkcomsvmbites).
