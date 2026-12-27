# Bites admin: statistics and removing Bites

For BONC's admins, the web and app teams (the Share button), and whoever runs the
servers. Added 25 Dec 2026.

| | |
|---|---|
| **Admin page (staging)** | `https://boncaistageapi.boncnetwork.com/svm/bites/admin` |
| **Admin page (production)** | `https://boncaiprodapi.boncnetwork.com/svm/bites/admin` |
| **Who can open it** | A BONC account with the **Admin** or **SuperAdmin** role. Everyone else is refused. |
| **Swagger** | `<base URL>/docs`, sections *Share* and *Bites admin* |

Everything is done by the Bite service and its own two tables. The .NET backend is not changed.

---

## 1. Setting it up (once per database)

1. In SSMS, as an admin, open `db/bite_admin.sql`. Run it on **RN_BoncNetwork_Staging**, then
   again on **RN_BoncNetwork_Prod** (change the `USE` line, or pick the database in SSMS).
   It creates `dbo.BiteRemovals` and `dbo.BiteShares` and lets the Bite service's login read
   only what the page needs (from `BoncUser`: names and the profile's `Location` and
   `CountryCode` - never `Password`). It doesn't change any existing table, and it is safe to
   run twice. The last result should show `1` in every column except `PasswordRead_MustBe0`,
   which must be `0`.
2. Deploy the service as usual (`deploy/update.sh`). There are no new settings.
3. Open the admin page and sign in with your BONC email and password.

Until step 1 is done, the page and the Share button answer
`503 admin_not_set_up` ("run db/bite_admin.sql").

---

## 2. What the admin page shows

**Overview**: pick a period (7 days, 30 days, 90 days, 1 year, all time). It counts Bites posted
in that period.

| Asked for | Shown as | Where the numbers come from |
|---|---|---|
| No. of Bites | *Bites posted*, split into live / removed by an admin / deleted by the author; a chart per day (per month for all time), with a table view | `dbo.Bites` |
| Bites per user, top contributors | *Top contributors* (top 10); the **Members** tab lists every member | `dbo.Bites` + the member's name |
| Bites per location | *Locations* (top 20, plus *Not given*) | The place the author added to the Bite. It is optional, so a Bite without one takes the place on its author's BONC profile (their location, else their country code); the list says how many came from profiles. Spellings are matched ignoring case and spaces. |
| Language split | *Languages* | Not stored anywhere: told from each Bite's text by the service's language detector. A language it can't tell is *Other*. |
| Likes, views, counts | *Views*, *Likes*, *Comments*, *Shares* tiles; *Most liked*, *Most viewed* | Each Bite's own counters, kept by the backend |
| Maximum shared Bites | *Most shared*: shares + reposts | Shares come from the new Share call (section 3), reposts from the backend |
| Trending Bites | *Trending*: the most activity in the period | Like ×3, comment ×4, repost or share ×5, save ×2, member who viewed ×1 |
| Removed Bites | *Removed by admins*; the **Bites** tab, status *Removed by admin* | `dbo.BiteRemovals`: who removed each one, why and when |
| Repeat offenders | *Repeat offenders*; listed on the **Members** tab | Members with 2 or more Bites removed by an admin |
| Particular Bite details | Click any Bite: its text and card, counts, shares by channel, who removed it and why, its last 50 comments, a link to it on BONC, and its author's record | |

Members can't report (flag) Bites: that was taken out on 25 Dec 2026. Admins find Bites to
remove themselves, on the **Bites** tab.

The numbers are at most 30 seconds old.

**Removing a Bite**: open any live Bite and pick **Remove Bite**, with a reason and an optional
note. The Bite is hidden everywhere on BONC, the same way as when its author deletes it, and it
counts against the author. There is no undo on the page.

Reasons: `spam` (Spam), `abusive` (Abusive or hateful), `misleading` (Misleading or false),
`adult` (Adult content), `violent` (Violence), `copyright` (Copyright), `other` (Other).

**Bites**: every Bite, with search (title, author, Bite id) and filters (status, language,
location, period), sortable by views, likes, comments, shares or trending.

**Members**: repeat offenders, then Bites per member (their reach, removed Bites and
languages). Clicking a member lists their Bites.

---

## 3. Share button (web and app)

When a signed-in member shares a Bite (after they pick where), so it counts towards
*most shared*:

```
POST <base URL>/v1/bite/{BiteId}/share
X-Bonc-Token: <the member's BONC AuthToken>
Content-Type: application/json

{ "Channel": "whatsapp" }
```

- `Channel` is one of `whatsapp`, `linkedin`, `x`, `facebook`, `telegram`, `email`,
  `copy_link` or `other` (the default).
- Answer `200` with `Data.Shares`, the Bite's share count, to show next to the button.
- A share counts once per member, Bite, channel and day, so repeated taps don't inflate it
  (`Counted: false`).
- Fire and forget: if the call fails, the share itself must still go ahead.

```js
function countShare(biteId, channel, authToken) {
  fetch(`${BITE_API}/v1/bite/${biteId}/share`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Bonc-Token": authToken },
    body: JSON.stringify({ Channel: channel }),
  }).catch(() => {});             // never block the share on this
}
```

`BITE_API` is the base URL above: staging or production.

---

## 4. For the servers

- **Tables** (the service's own): `dbo.BiteRemovals` holds one row per removed Bite (the
  admin, reason, note, when). `dbo.BiteShares` holds one row per member, Bite, channel and day.
- **Reading**: the service's login may read only the Bite tables it shows and, from
  `BoncUser`, the name, `Location` and `CountryCode` columns: not the whole database.
- **Removing** uses the same soft delete as an author's delete (`IsDeleted = 1`, `DeletedAt`);
  the article's `BiteId` / `IsBite` move to its newest remaining Bite, as for a delete.
- **Sign-in**: the page sends the email and password to this service. It passes them once to
  the backend's `POST /api/userService/login` (a browser on this domain may not call the backend
  directly), and returns the token only for an Admin or SuperAdmin. The password is never kept
  or logged, and an address gets 10 tries per 10 minutes. The token is kept only in that
  browser tab. An admin who signs in to BONC with an OTP can paste their sign-in token instead.
- **Load**: the statistics read every Bite's counters once per 30 seconds, on a database
  connection of their own, so they never slow an author's save. This is fine for tens of
  thousands of Bites.
