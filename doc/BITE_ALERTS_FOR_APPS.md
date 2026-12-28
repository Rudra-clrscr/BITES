# Bite and Glance alerts: what the app and site need to handle

For the mobile app and website developers who show BONC notifications. How the alerts are made
on the server is in [BITE_ALERTS.md](BITE_ALERTS.md).

**In short:** every Bite and Glance alert is a normal row in the BONC notifications table
(`dbo.Notifications`), in the same format as all other notifications. Your Alerts screen needs to:

1. load the list, the unread count and "mark as read" from the **Bite service's
   `/v1/notifications`** (section 5), not from the backend's `GET /api/Job/getMyNotifications`,
   which returns only Job and digest types;
2. show two new types, `BiteCommentLike` and `BiteViewMilestone`;
3. open the right page when an alert is tapped (`EntityType` + `EntityId`);
4. send `MentionUserIds` when posting a Bite, so tagged members get an alert.

`BITE_SERVICE` below is `https://boncaiprodapi.boncnetwork.com/svm/bites` (staging:
`https://boncaistageapi.boncnetwork.com/svm/bites`).

The alerts are live on staging since 23 Dec 2026. To see whether a server makes them, open
`{BITE_SERVICE}/ready`: `bite_alerts` is `"off"`, or `{"status": "on", ...}`.

## 1. The alert types

| `NotificationType` | `EntityType` | `Title` (example) | `Body` | Made by |
|---|---|---|---|---|
| `PostLike` | `Bite` | Asha Verma liked your Bite | the Bite's title | Bite service |
| `BiteCommentLike` **(new type)** | `Bite` | Asha Verma liked your comment on a Bite | the comment | Bite service |
| `BiteViewMilestone` **(new type)** | `Bite` | 50 people viewed your Bite! (also 100, 500, 1k) | the Bite's title | Bite service |
| `TagMention` | `Bite` | Asha Verma mentioned you in a Bite | the Bite's title | backend, and the Bite service for Bites it saves |
| `PostComment` | `Bite` | Asha Verma commented on your Bite | the comment | backend |
| `Repost` | `Bite` | Asha Verma reposted your Bite | the Bite's title | backend |
| `BiteGlanceSent` | `Bite` | Asha Verma sent you a Bite | the Bite's title | backend |
| `TagMention` | `Glance` | Asha Verma mentioned you in a Glance | the Glance's text | backend |
| `PostComment` | `Glance` | Asha Verma commented on your Glance | the comment | backend |
| `Repost` | `Glance` | Asha Verma reposted your Glance | the Glance's text | backend |

`PostLike`, `TagMention`, `PostComment` and `Repost` are types the app already knows from posts.
Only `EntityType` tells you the alert is about a Bite or a Glance, so check it before deciding
where a tap goes.

**If your list shows only the types it knows, add `BiteCommentLike` and `BiteViewMilestone`.**
Until then those two alerts won't appear.

The list (section 5) also returns every other notification of the member's: post likes and
comments, connection requests, followers, digests, chat alerts and so on, as stored. Show what
your screen supports and skip the rest.

## 2. The fields

One item of the list, from staging (names and ids replaced):

```json
{
  "NotificationId": "61a05651-b6ee-463e-ad6e-1e2737310c63",
  "NotificationType": "PostLike",
  "Category": "Composite",
  "EntityType": "Bite",
  "EntityId": "<BiteId>",
  "Title": "Asha Verma liked your Bite",
  "Body": "Jin Jiji India Gin: Premium Craft Spirit",
  "ActorUserRowId": "<id of the member who liked it>",
  "ActorName": "Asha Verma",
  "IsRead": false,
  "ReadAt": null,
  "CreatedAt": "2026-12-23T15:43:22.625Z"
}
```

| Field | How to use it |
|---|---|
| `Title` | Show it as it is. It is already the full sentence, with the member's name. |
| `Body` | The second line. |
| `ActorUserRowId`, `ActorName` | Who did it, for the avatar. **`null` for `BiteViewMilestone`** and digests: show a Bite or eye icon instead. |
| `EntityType`, `EntityId` | Where a tap goes (below). |
| `IsRead`, `ReadAt` | For the unread dot. |
| `CreatedAt` | UTC. |
| `Category` | `Composite` for the backend's types and `PostLike`, `Single` for the two new types. You don't need it to show the alert. |

## 3. Where a tap goes

| `EntityType` | Open | Load it with |
|---|---|---|
| `Bite` | the Bite | `GET {BITE_SERVICE}/v1/bites/{EntityId}` with the member's token: the backend's Bite details plus `SourceSlug` for "Read full article". The backend's own `GET /api/bites/{EntityId}` also works, without the slug. |
| `Glance` | the Glance | `GET /api/glances/{EntityId}` (backend) |

The Bite or Glance may have been deleted since the alert was sent. If the call fails, show "This
Bite is no longer available" rather than an empty page.

## 4. Mentions in a Bite

When posting a Bite (`POST {BITE_SERVICE}/v1/bite/draft/save`), send the tagged members' ids as
`MentionUserIds` (GUIDs). Each one gets a "mentioned you in a Bite" alert, and the answer's
`MentionsNotified` says how many were sent. Names alone (`Mentions`) are not enough. Details:
[BITE_DRAFT_AND_SAVE.md](BITE_DRAFT_AND_SAVE.md).

## 5. The list, the unread count, marking as read

Three calls on the Bite service. Each takes the member's BONC sign-in token, the same one the app
sends to the backend: `Authorization: Bearer <token>`. A member only ever sees and changes their
own notifications.

**The list**, newest first, 20 a page:

```
GET {BITE_SERVICE}/v1/notifications?Page=1&PageSize=20
```

```json
{
  "Success": true,
  "Message": "20 of 271 notifications.",
  "Data": {
    "Items": [ { "NotificationId": "...", "NotificationType": "PostLike", "...": "as in section 2" } ],
    "Page": 1,
    "PageSize": 20,
    "Total": 271,
    "HasMore": true,
    "UnreadCount": 270
  }
}
```

- Load the next page while `HasMore` is true (`Page=2`, ...). `PageSize` is at most 50.
- `UnreadOnly=true`: only unread ones.
- `Types=PostLike,BiteCommentLike,BiteViewMilestone,TagMention`: only those types. Use it if your
  screen should show only some types; `Total` then counts only those.
- `UnreadCount` is always every unread notification of the member's, for the badge.

**The badge** alone, cheaper than the list:

```
GET {BITE_SERVICE}/v1/notifications/unread-count
→ {"Success": true, "Message": "Unread count.", "Data": {"UnreadCount": 270}}
```

**Mark as read** when the member opens an alert (or the Alerts tab):

```
POST {BITE_SERVICE}/v1/notifications/read
{"NotificationIds": ["61a05651-b6ee-463e-ad6e-1e2737310c63"]}      1 to 100 ids
{"All": true}                                                      every unread one
→ {"Success": true, "Message": "1 marked read.", "Data": {"Marked": 1, "UnreadCount": 269}}
```

Ids that are someone else's, unknown or already read are skipped, so sending one twice is safe.

**Errors:** `401 member_unauthorized` means no token, or one that has expired: sign in again.
`400 invalid_field` means a bad parameter (`Data.field` names it). `503` means try again later.
Every answer has `Success`, `Message` and `Data`, like the backend's.

The full description, with a "Try it out" button, is in Swagger: `{BITE_SERVICE}/docs`, tag
**Notifications**.

## 6. Not included yet

- Likes, comment likes and view milestones on **Glances**. Only Bites have them for now. The Bite
  service can add these itself, with no backend change.
- Replies to comments, and @mentions inside comments: the backend's comments don't support them.
- **No phone push** for the alerts the Bite service makes (`PostLike` on a Bite, `BiteCommentLike`,
  `BiteViewMilestone`, and mentions on Bites it saves). They appear in the list only.

## 7. Backend work needed

The Bite service writes the alerts and now lists them, but these parts belong to the backend's
code and can only be done there.

| # | What | Why | What the backend would do |
|---|---|---|---|
| 1 | **Phone push for alerts it did not create** | The backend sends a push from its own code when it adds a notification. Rows the Bite service adds (`PostLike` on a Bite, `BiteCommentLike`, `BiteViewMilestone`, mentions on Bites it saves) get no push. | Either push every new unread row in `dbo.Notifications` (for example from a background job), or give the Bite service an internal endpoint to call with a `NotificationId` to push it. Device tokens are already registered (`/api/Notification/registerDeviceToken`). |
| 2 | **Allow the two new types** | `BiteCommentLike` and `BiteViewMilestone` are new. If the backend filters types (the digest email, `NotificationTypeConfigs`, push), they may be left out. | Allow both types wherever notifications are filtered by type. |
| 3 | **Replies and @mentions in comments** | The backend's Bite and Glance comments have no reply-to and no mentions, so there is nothing to alert on. | Add both to comments, and send `PostComment` / `TagMention` alerts for them. |

The list, the unread count and "mark as read" for every type were on this list. The Bite
service provides them now (section 5), so the backend does not need to.
