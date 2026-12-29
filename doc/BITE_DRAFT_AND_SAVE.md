# Create Bite: the draft, save and delete endpoints

For the frontend teams (app and web), and for the backend team. This covers the endpoints of
the **Create Bite** feature, the screen each one belongs to, and what changes (and doesn't)
for the existing summary endpoints.

| | |
|---|---|
| **Staging base URL** | `https://boncaistageapi.boncnetwork.com/svm/bites` |
| **Production base URL** | `https://boncaiprodapi.boncnetwork.com/svm/bites`: same paths and answers; saves to the production database. A job is only found at the address it was created on. See [PRODUCTION_API.md](PRODUCTION_API.md). |
| **Swagger UI** | `<base URL>/docs` |
| **All endpoints** | [API_ENDPOINTS.md](API_ENDPOINTS.md) |

Every response uses the usual envelope `{ "Success", "Message", "Data" }`. On a refusal,
`Success` is `false` and `Data.code` is a stable code to branch on. On the save and delete
endpoints, `Message` is written for the member: show it as it is.

---

## 1. Two ways a Bite is made

BONC makes Bites in two places, and each has its own set of endpoints:

| | **A. Bite made while writing an article** (existing) | **B. "Create Bite"** (new) |
|---|---|---|
| AI writes the Bite | `POST /v1/bite/summary` | `POST /v1/bite/draft` |
| Live text while it is written | `GET /v1/bite/summary/{jobId}/stream` | `GET /v1/bite/draft/{jobId}/stream` |
| Saved to the database by | **this service**: `POST /v1/bite/draft/save` | **this service**: `POST /v1/bite/draft/save` |
| Deleted by | **this service**: `DELETE /v1/bite/draft/save/{biteId}` | **this service**: `DELETE /v1/bite/draft/save/{biteId}` |

**This service is the only one that writes Bites.** The site saves both kinds through
`POST /v1/bite/draft/save`; the BONC backend writes nothing to `dbo.Bites` and only reads it
(feed, Bite detail, profiles, search). So a Bite looks the same everywhere whichever way it was
made.

```
 Create Bite screen
   │ 1. POST /v1/bite/draft ─────────────────► JobId          (AI starts writing)
   │ 2. GET  /v1/bite/draft/{jobId}/stream ──► text, live … done + BitePost
   │ 3. author edits text, picks colour / font / tagline / location
   │ 4. POST /v1/bite/draft/save ────────────► saved Bite (BiteId)   ──► dbo.Bites
   ▼
 Bite card (IsMine) ── Delete ──► DELETE /v1/bite/draft/save/{biteId}  (hidden, like the backend)
```

---

## 2. Signing in: `X-Bonc-Token`

Saving and deleting act **as a member**, so both need the member's BONC sign-in token:

```
X-Bonc-Token: <the member's token>
```

- **App:** the `AuthToken` from `POST /api/userService/login`, the token the app already sends to the backend.
- **Web:** the same token. On `stage.boncnetwork.com` it is the `bonc_token` cookie.

The service asks the backend (`GET /api/userService/getUserDetail`) whose token it is, and
saves the Bite as **that** member. An `AuthorId` in the request is ignored, so nobody can post
as someone else. A token the backend refuses gives `401 member_unauthorized`: send the member
to sign in again.

`POST /v1/bite/draft` itself needs no member token: it only writes text.

---

## 3. The endpoints

### 3.1 `POST /v1/bite/draft`: the AI writes the Bite

The same request as `POST /v1/bite/summary`, and the same answers (see
[API_ENDPOINTS.md](API_ENDPOINTS.md)): `202` with a job to follow, or `200` with the finished
Bite when you send `"Wait": true`.

```json
{
  "Title": "How Edge AI Is Reshaping Everyday Smart Devices",
  "Body": "<the article or post text>",
  "BodyFormat": "text",
  "SourceType": "article",
  "ContentId": "71c4f934-2456-4bf1-b10b-37ea5b216c3f",
  "Format": "brief_highlights"
}
```

- `ContentId`: the BONC article's or post's id (a GUID) when the Bite is made from one. The
  saved Bite is then linked to it and shows "Originally by …". Leave it out for a Bite written
  from scratch.
- `SourceType`: `article`, `network_article`, `post` or `group_post`.
- `Format`: left out, it is `brief_highlights` (1–2 sentences, then bullet points), for short
  posts too. Send `"brief"` for one paragraph: a post of 750 characters or fewer is then used as
  it is.

**The difference from `/v1/bite/summary`:** every answer also carries **`Data.BitePost`**, the
Bite already shaped for saving. It is `null` until the job has succeeded. The stream's `done`
event carries it too: `{"Result": {...}, "BitePost": {...}}`.

```json
"BitePost": {
  "Title": "Edge AI moves smart devices off the cloud",
  "Summary": "Edge AI runs machine learning on the device itself…",
  "KeyPoints": [],
  "Hashtags": ["EdgeAI", "SmartDevices"],
  "SourcePostId": "71c4f934-2456-4bf1-b10b-37ea5b216c3f",
  "SourceType": "Article"
}
```

Following the job:

| Call | Use |
|---|---|
| `GET /v1/bite/draft/{jobId}/stream` | live text (Server-Sent Events), then `done` with `Result` and `BitePost` |
| `GET /v1/bite/draft/{jobId}` | the job now, for polling |
| `DELETE /v1/bite/draft/{jobId}` | **cancel the AI** when the author leaves the screen. This is not a Bite delete: nothing is in the database yet. |

Writing takes about 1.5–2.5 minutes on the server's CPU (measured 2026-12-15), so show the live
text.

### 3.2 `POST /v1/bite/draft/save`: save the Bite

Call it when the author presses **Post**. The body is `BitePost` with the author's edits and
the card's look added. It is the same body as the backend's `POST /api/bites`, with the same
rules and messages.

```http
POST /v1/bite/draft/save
X-Bonc-Token: <member token>
Content-Type: application/json
```

```json
{
  "Title": "Edge AI moves smart devices off the cloud",
  "Summary": "Edge AI runs machine learning on the device itself… #EdgeAI",
  "KeyPoints": ["Faster replies", "Works offline"],
  "Hashtags": ["EdgeAI", "SmartDevices"],
  "Tagline": "Smart, right here",
  "TaglineStyle": "sunny",
  "TaglineX": 0,
  "TaglineY": -0.6,
  "ImageUrl": "/uploads/temp/6f1c2a7e-0d5b-4a43-9a43-1f3d2c9b8e11.webp",
  "Background": "ocean",
  "Font": "serif",
  "Location": "Indore, Madhya Pradesh",
  "SourcePostId": "71c4f934-2456-4bf1-b10b-37ea5b216c3f",
  "SourceType": "Article"
}
```

| Field | Required | Rule | Message when broken |
|---|---|---|---|
| `Title` | **yes** | at most 150 characters | `Title is required.` / `Title can be at most 150 characters.` |
| `Summary` | **yes** | at most 750 (spaces not counted) | `Summary is required.` / `Summary can be at most 750 characters.` |
| `KeyPoints` | no | 0–3 items, each at most 100; empty items are dropped | `A Bite can have at most 3 key points.` / `A key point can be at most 100 characters.` |
| `Hashtags` | no | with or without `#`, each at most 100, at most 30 in total. `#words` in `Summary` are added automatically. Stored lower case. | `A hashtag can be at most 100 characters.` / `At most 30 hashtags.` |
| `Tagline` | no | at most 60 | `Tagline can be at most 60 characters.` |
| `TaglineStyle` | no | `sunny` \| `light` \| `dark` \| `brand`, kept only with a `Tagline` | `TaglineStyle must be one of: sunny, light, dark, brand.` |
| `TaglineX`, `TaglineY` | no | -1 to 1 (0,0 = centre), 3 decimals, kept only with a `Tagline` | `TaglineX must be between -1 and 1.` |
| `ImageUrl` | no | the `Path` from `POST /api/commonService/upload-files`, or an `https://` link | `ImageUrl must be an uploaded photo path or an https link.` |
| `Background` | no | `creative` \| `classic` \| `editorial` \| `midnight`, or the older `ocean` \| `sunset` \| `forest` \| `royal` \| `teal` \| `night` (empty = app default). Returned as sent. | `Background must be one of: …` |
| `Font` | no | `serif` \| `mono` \| `hand` \| `casual` \| `condensed` (empty = app default) | `Font must be one of: …` |
| `Location` | no | at most 200 | `Location can be at most 200 characters.` |
| `SourcePostId` | no | the source article's or post's id, as `BitePost` has it | `The original post or article was not found.` (404) |
| `BiteId` | no | the id the create call reserved (`BitePost.BiteId`); left out: a new one | `This Bite has already been posted.` (409) |
| `SourceType` | no | `Article`, `NetworkArticle` or `Quick BONC`; without it, articles are searched first, then posts. Only says where to look: the type stored is the one the source really is | `SourceType must be Article or Quick BONC.` |

**Answer:** `200`, `Message: "Bite posted."`. `Data` is the saved Bite, shaped like the
backend's Bite object (counters 0, `IsMine: true`), so it can go straight to the top of the
feed:

```json
{
  "BiteId": "3956bc53-250b-4d74-b541-19386d2d5b6d",
  "Title": "Edge AI moves smart devices off the cloud",
  "Summary": "…", "KeyPoints": ["Faster replies", "Works offline"],
  "Hashtags": ["edgeai", "smartdevices"],
  "Tagline": "Smart, right here", "TaglineStyle": "sunny", "TaglineX": 0.0, "TaglineY": -0.6,
  "ImageUrl": "/uploads/temp/….webp", "Background": "ocean", "Font": "serif",
  "Location": "Indore, Madhya Pradesh",
  "SourcePostId": "71c4f934-…", "SourceType": "Article",
  "SourceSlug": "edge-ai-moves-smart-devices-off-the-cloud", "SourceAuthorId": "01e94826-…",
  "AuthorId": "204b29b3-…", "AuthorName": "Vikas Garg",
  "CreatedAt": "2026-12-15T07:56:10.568Z",
  "Views": 0, "Likes": 0, "CommentsCount": 0, "RepostsCount": 0,
  "IsLiked": false, "IsSaved": false, "IsReposted": false, "IsMine": true
}
```

**The source** (since 17 Dec), for a Bite made from an article or post:

| Field | Value |
|---|---|
| `SourceType` | Where the source really is: `Article` (`dbo.Articles`), `NetworkArticle` (`dbo.NetworkArticles`; until 17 Dec these were stored as `Article`) or `Quick BONC` (a post). `null` for a Bite written from scratch. |
| `SourcePostId` | The source's id. |
| `SourceSlug` | The article's or network article's `Slug`, to open "Read full post" by its address. `null` for posts, which have no slug. Also in the draft's `BitePost` (since 24 Dec). Not stored: `dbo.Bites` has no slug column, and the backend's Bite APIs don't send one, so for the Bite detail page use `GET /v1/bites/{BiteId}` (below), and elsewhere link to `GET /v1/bite/source/{SourcePostId}`. |
| `SourceAuthorId` | The source's writer, for "Originally by". |
| `SourceLinked` | `true` when the source's own row now carries this `BiteId` (its `BiteId` column, and for an article also the `IsBite` / `Bites` fields the feed sends: see "Feed card" below). `false` for a Bite written from scratch, or while that column is not added yet. |

**Keep `BiteId`**: the card needs it for Delete.

**Errors:**

| Status | `Data.code` | Meaning, what to do |
|---|---|---|
| 400 | `invalid_field` | a rule above is broken: show `Message` on the form |
| 400 | `too_long_for_database` | the text is longer than the database column holds (see section 5) |
| 401 | `member_unauthorized` | no token, or the backend refused it: sign in again |
| 403 | `member_not_active` | the member's account is not active |
| 404 | `source_not_found` | `SourcePostId` points at an article/post that is gone |
| 503 | `db_not_configured`, `auth_not_configured`, `auth_unavailable`, `db_unavailable` | saving is off or a server is unreachable. **Nothing was saved**: let the author try again. |

A save is all-or-nothing: the Bite and its hashtags are written in one transaction.

**@mentions** (since 23 Dec): send the mentioned members' ids as `MentionUserIds`. Each active
member (not the author) is recorded the backend's way (`BiteGlanceMentions`) and gets a
`TagMention` alert in the bell, "{Name} mentioned you in a Bite", in the same transaction as the
Bite. The answer's `MentionsNotified` says how many. `Mentions` (handles) alone are not resolved:
the `Message` says so. At most 20; an id that is not a GUID is refused (400).

### 3.3 `DELETE /v1/bite/draft/save/{biteId}`: delete a saved Bite

```http
DELETE /v1/bite/draft/save/3956bc53-250b-4d74-b541-19386d2d5b6d
X-Bonc-Token: <member token>
```

It deletes the way the backend does: the Bite is **hidden** (`IsDeleted = 1`, `DeletedAt`), not
erased, and disappears from every feed. Only its **author** may delete it, or a member with
the `Admin` or `SuperAdmin` role. In the same transaction the source's `BiteId` column (and an
article's `IsBite` / `Bites`) move to its newest remaining live Bite, or back to `NULL` (`IsBite`
false) when none is left.

| Status | Message | |
|---|---|---|
| 200 | `Bite deleted.` | remove the card |
| 401 | (sign-in message) | sign in again |
| 403 | `Only the author can delete this Bite.` | hide Delete when `IsMine` is false |
| 404 | `Bite not found.` | already deleted, or unknown: remove the card anyway |

---

## 4. Where each call goes in the frontend

### Create Bite screen

| Step on screen | Call |
|---|---|
| Author picks an article/post, or pastes text, and taps **Create** | `POST /v1/bite/draft` (with `ContentId` = the article's id when made from one) |
| Bite appears word by word | `GET /v1/bite/draft/{jobId}/stream`; on `done`, fill the editor from `Result` and keep `BitePost` |
| Author leaves the screen before it is done | `DELETE /v1/bite/draft/{jobId}` |
| **Regenerate** / another format | a new `POST /v1/bite/draft` (cancel the old job first) |
| Author edits title, summary, hashtags; adds key points, tagline, photo, colour, font, location | nothing: kept on screen |
| **Post** | `POST /v1/bite/draft/save` with `BitePost` + the edits and look (below) |
| Success | add `Data` to the top of the Bites feed; keep `Data.BiteId` |

Building the save body from what is on screen:

| Save field | From |
|---|---|
| `Title`, `Summary`, `Hashtags` | the editor (the author's version, not `BitePost`'s) |
| `BiteId`, `SourcePostId`, `SourceType` | `BitePost` as it is: don't build them yourself |
| `KeyPoints`, `Tagline`, `TaglineStyle`, `TaglineX/Y`, `Location` | the card editor |
| `ImageUrl` | upload the photo first (`POST /api/commonService/upload-files`, `type=Post`), then send its `Path` |
| `Background`, `Font` | the pickers, as the values in the table above. Send nothing for "default". |

### Bite card and Bite detail

| Action | Call |
|---|---|
| **Delete** (menu on the member's own card, `IsMine: true`) | `DELETE /v1/bite/draft/save/{BiteId}` |
| Like, save, view, repost, comments, send | the backend's existing `/api/bites/...` endpoints: unchanged |
| **Bite detail page** | `GET {service}/v1/bites/{BiteId}` instead of the backend's `GET /api/bites/{BiteId}`, with the same `Authorization` header: the backend's answer unchanged, plus `SourceSlug` and `BiteSlug` (since 26 Dec) |
| **Read full article** | `SourceSlug` when the Bite has it: `/article/{SourceSlug}` (`?source=network` for a `NetworkArticle`). A Bite from the backend's other APIs (the feed) has none: link to `{service}/v1/bite/source/{SourcePostId}`, which redirects to the right page when clicked |

The backend's Bite APIs send `SourcePostId` but no slug, and the site's article page opens only by
slug (`GET /api/NetworkArticle/GetArticle/{id}` answers "Article not found."). For the detail
page, `GET /v1/bites/{BiteId}` passes the member's token on to the backend's `GET /api/bites/{id}`
and adds the slug, so `IsLiked`, `IsSaved` and `IsMine` stay the member's and every other field
is as the backend sent it. Anywhere else:

```
href = bite.SourceSlug
  ? `/article/${bite.SourceSlug}` + (bite.SourceType === "NetworkArticle" ? "?source=network" : "")
  : bite.SourceType === "Quick BONC"
    ? `/post/${bite.SourcePostId}`
    : `${BITE_SERVICE}/v1/bite/source/${bite.SourcePostId}`
```

### The Bite's own address (Bite slug)

A Bite's page is `/bites/{slug}`, like an article's `/article/{slug}`: the Bite's `Title` in words
and the first 8 characters of its `BiteId`, e.g. `/bites/greenpack-opens-second-plant-in-pune-00affe31`.
Nothing is stored (no database change): the backend's Bite APIs already send `Title` and `BiteId`,
so the site builds it for every card with the same rule the service uses (`app/bite_slug.py`):

```js
function biteSlug(title, biteId) {
  let w = String(title || "").toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "");
  if (w.length > 80) {
    const cut = w.slice(0, 81);
    w = (cut.includes("-") ? cut.slice(0, cut.lastIndexOf("-")) : cut.slice(0, 80)).replace(/^-+|-+$/g, "");
  }
  const id = String(biteId).toLowerCase().slice(0, 8);
  return w ? `${w}-${id}` : id;
}
```

| Where | What |
|---|---|
| Card link | `/bites/${biteSlug(bite.Title, bite.BiteId)}` |
| After posting | the save answer's `BiteSlug` (also in the draft's `BitePost`, from the Title before edits) |
| Bite page `/bites/[slug]` | a GUID: load it as before. Else, on the server, `GET {BITE_SERVICE}/v1/bite/slug/{slug}` → `BiteId`, then the backend's `GET /api/bites/{BiteId}`. `IsCanonical: false` (old or wrong words) → 301 to `Url`. Put `Url` in `<link rel="canonical">` |
| Unknown slug | `404 bite_not_found`: show the page's "not found" |

The last 8 characters are what finds the Bite, so a link with old words still opens. Words in any
script are kept (a Hindi title keeps its Devanagari words, where article slugs drop them).

`BITE_SERVICE` is `https://boncaiprodapi.boncnetwork.com/svm/bites` (staging:
`https://boncaistageapi.boncnetwork.com/svm/bites`). The link looks the slug up only when it is
clicked; with `?Redirect=false` it answers `{SourceType, SourceSlug, Url}` as JSON, for the app.

### The BiteId is known from the start

Every create call, `POST /v1/bite/draft` and `POST /v1/bite/summary`, answers with a
**`Data.BiteId`** at once, before the Bite is written. The same id is in every later answer for the
job, in the stream's `done` event and in `BitePost`. The save writes the Bite **under that id**,
so once it is posted, `GET /api/bites/{BiteId}` finds it.

- Send it back in the save body as `BiteId` (`BitePost` already has it). Left out, the save makes a
  new id.
- Saving the same `BiteId` twice is refused, `409 bite_already_saved` "This Bite has already been
  posted.", and nothing is written: a double tap on Post can't make two Bites.
- A second create tap for the same article (same `ContentId`, format, Advanced) returns the same
  job, so the same `BiteId`. A new job (another format, "Regenerate") has a new one.
- The id means nothing until the save: a Bite never posted is never in the database.

### Feed card: "View BONC Bite" or "Make a Bite"

**Read it from the backend's article lists.** Every article and network article carries two
fields this service fills in (since 18 Dec):

| Field on the article | Value |
|---|---|
| `IsBite` | `true` while the article has a live Bite |
| `Bites` | `{"BiteId": "<id>"}`: its newest Bite, or `null` |

Which backend endpoints send them (checked 18 Dec):

| Endpoint | `IsBite` / `Bites` |
|---|---|
| `GET /api/Article/GetAllArticles` | ✅ sent as stored |
| `GET /api/NetworkArticle/GetAll` | ✅ sent as stored |
| `GET /api/commonService/getAllPostsAndArticles` (mixed feed) | ❌ always `false` / `null` |
| `GET /api/NetworkArticle/GetArticle/{slug}` (detail) | ❌ always `false` / `null` |

For each article card:
- `IsBite` is `true` **and** `Bites.BiteId` is set → **"⚡ View BONC Bite"**, which opens
  `GET /api/bites/{Bites.BiteId}`;
- otherwise → **"⚡ Make a Bite"**.

```js
const biteId = article.IsBite && article.Bites && article.Bites.BiteId;
biteId ? showViewBite(biteId) : showMakeBite();
```

After a member posts a Bite, switch that card to "View" straight away with the `BiteId` the save
returned; the next load has it anyway.

This service keeps them right, in the same transaction as the Bite: a save sets them, and a
delete moves them to the article's next newest Bite, or back to `IsBite = false`,
`Bites = null`. (They belong to an earlier Bite feature, which kept its generated Bite in
`Bites` as `{"Headline": …, "Summary": …}`: 19 articles on Staging, none on Prod on 18 Dec.
Such a value is never overwritten or cleared, and `BiteStatus` / `BiteError` are left alone;
it has no `BiteId`, so the rule above shows "Make a Bite" for it.) They do not change when a
member is deactivated: if `GET /api/bites/{id}` says the Bite is not found, show "Make a Bite".

Underneath, `dbo.Articles`, `dbo.NetworkArticles` and `dbo.Posts` also have a `BiteId` column with
the same Bite, kept the same way ([db/bite_source_link.sql](../db/bite_source_link.sql)); the
backend does not send it. [db/bite_feed_flag.sql](../db/bite_feed_flag.sql) lets this service
write `IsBite` / `Bites` and fills them for earlier Bites.

**Quick BONC posts:** the backend's `Post` object has no such field, so a post's card can't tell yet.
Its `dbo.Posts.BiteId` is kept; the feed would have to send it.

**The Bite must be saved with `SourcePostId`** (the article's id; `BitePost` from
`/v1/bite/draft` carries it when the draft was made with `ContentId`). A Bite saved without it
is not linked to any article and its card keeps showing "Make a Bite".

**Editing a posted Bite:** BONC has no edit. To change one, post the new version
(`/v1/bite/draft/save`), then delete the old one (`DELETE /v1/bite/draft/save/{oldBiteId}`).

### Web frontend: one thing first

The app (mobile) can call these endpoints directly. A **web page** on `stage.boncnetwork.com`
calling this service from the browser is blocked by the browser's cross-origin (CORS) rules:
this service does not send CORS headers yet. Before the web team uses these endpoints from the
browser, CORS has to be enabled for the BONC web origins. The headers allowed must include
`X-Bonc-Token`. Until then, a web page can only reach them through its own server.

---

## 5. What changes for the summary endpoints (feature A)

**Nothing breaks.** `POST /v1/bite/summary` and its `/{jobId}`, `/stream` and `DELETE` calls work
exactly as before, with the same request and the same answer.

What the teams should know:

1. **Feature A saves and deletes through this service too.** Bites from `/v1/bite/summary` are
   saved with `POST /v1/bite/draft/save` and deleted with `DELETE /v1/bite/draft/save/{biteId}`,
   like Create Bite. The backend does not write Bites.
2. **`DELETE /v1/bite/summary/{jobId}` cancels an AI job; it never deletes a Bite.** The same
   holds for `DELETE /v1/bite/draft/{jobId}`.
3. **Turning a summary `Result` into the save body** (`/v1/bite/summary` has no `BitePost`):
   apply the same mapping `BitePost` uses:
   - `Title` = `Result.Headline`;
   - `Summary` = `Result.Summary`;
   - `Hashtags` = `Result.Hashtags` without `#`;
   - `SourcePostId` = the article's id;
   - `SourceType`: `Article`, `NetworkArticle` or `Quick BONC`. It only says where to look: the
     save stores the type the source really is.
4. **Optional:** feature A can switch to `/v1/bite/draft` by changing only the path
   (`/summary` → `/draft`, in all four calls). The request, the events and `Result` are the
   same, and it gets `BitePost` ready-made, so no mapping is needed.
5. **Column width, both features.** `dbo.Bites.Summary` was `nvarchar(1000)` on Staging and
   `nvarchar(750)` on Prod on 15 Dec; on 17 Dec Prod's columns matched Staging's. SQL Server counts every character
   *including spaces*, and Indic text takes more (क्ष is 3). Our 750 doesn't count spaces, so a
   full Bite can be longer by SQL Server's count:
   - English, at our 750: about 880, which fits on Staging but **not on Prod**;
   - Hindi or Tamil: up to about 1,600, which fits on neither.

   **Widen `Summary` to `nvarchar(2000)` on both before Create Bite goes live on Prod.** Until
   then, an over-long Bite is refused with `too_long_for_database`.

---

## 6. Setting it up (server)

Saving is off (`503`) until these are set in `deploy/.env` on the VPS. Staging and production
each have their own `deploy/.env` (production: `/opt/bonc-bite-prod`, see
[deploy/README.md](../deploy/README.md#production-copy-boncaiprodapiboncnetworkcomsvmbites)):

| Setting | Value |
|---|---|
| `BONC_BACKEND_URL` | `https://stageapi.boncnetwork.com` (Staging), the production backend on production: used to check sign-in tokens |
| `BITE_DB_SERVER`, `BITE_DB_PORT` | the BONC SQL Server and its port (1433) |
| `BITE_DB_NAME` | `RN_BoncNetwork_Staging` (Staging), the production database on production |
| `BITE_DB_USER`, `BITE_DB_PASSWORD` | the service's own login, `bonc_bite_service`, never `sa` |

[db/bite_service_login.sql](../db/bite_service_login.sql) creates that login with only what it
needs:
- add Bites and hashtags;
- hide a Bite (`IsDeleted`, `DeletedAt`);
- read a few columns to check the author and find a source's writer.

It cannot read members' other data or erase rows. Run it once per database (Staging, then Prod).

Then [db/bite_source_link.sql](../db/bite_source_link.sql), once per database too: it adds the
`BiteId` column to the three source tables, lets the login write only that column, and fills it
for Bites made earlier.
Then [db/bite_feed_flag.sql](../db/bite_feed_flag.sql): it lets the login write the articles'
`IsBite` / `Bites` and fills them from `BiteId`.
