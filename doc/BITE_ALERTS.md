# Bite alerts in the BONC notification bell

Since 23 Dec 2026 the Bite service adds the Bite alerts the backend does not send to the bell the
site already shows (`dbo.Notifications`). Nothing changes for the site: they arrive like every
other notification.

| Alert | Sent by | `NotificationType` | Title |
|---|---|---|---|
| Comment on your Bite | the backend (already) | `PostComment` | {Name} commented on your Bite |
| Repost of your Bite | the backend (already) | `Repost` | {Name} reposted your Bite |
| @mention in a Bite | the backend for Bites it saves; **this service** for Bites it saves (`MentionUserIds`) | `TagMention` | {Name} mentioned you in a Bite |
| **Like on your Bite** | **this service** | `PostLike` | {Name} liked your Bite |
| **Like on your comment** | **this service** | `BiteCommentLike` | {Name} liked your comment on a Bite |
| **Viewers milestone** | **this service** | `BiteViewMilestone` | 50 / 100 / 500 / 1k people viewed your Bite! |

Every row has `EntityType = 'Bite'` and `EntityId` = the BiteId, so tapping it opens the Bite
(`GET /api/bites/{EntityId}`). `ActorUserRowId` is the member who did it (none for milestones);
`Body` is the Bite's title, or the comment for a comment like. `BiteCommentLike` and
`BiteViewMilestone` are new types: a site that only draws known types should add them.

**How:** a background watcher in the service (`app/bite_alerts.py`) looks every 15 seconds at
the backend's own tables: `BiteGlanceReactions` (Kind 1 = like; 2 = save, 3 = repost),
`BiteGlanceCommentLikes`, `BiteViews` (distinct viewers, the author not counted).
- Never twice: an alert the bell already has (same type, member, Bite) is not added again, so a
  restart or a like toggled off and on sends nothing more.
- Nothing old: at start it looks back only 10 minutes, so switching it on sends no backlog.
- Not to yourself: your own like or view sends nothing.
- A type switched off in `NotificationTypeConfigs` (`IsEnabled = 0`) is not sent.
- It only adds rows: it never changes or removes one.

**Not possible without the backend:** replies to a comment and @mentions inside a comment (the
backend's comments have neither).

**Switching it on**, per server:
1. Run [db/bite_alerts_bell.sql](../db/bite_alerts_bell.sql) on that database (as an admin).
2. `BITE_ALERTS=1` in that server's `deploy/.env`, then `sudo bash deploy/update.sh`.
3. Like a Bite as another member: within 15 seconds its author has "{Name} liked your Bite".

`BITE_ALERTS=0` (the default) switches it off again; the alerts already sent stay.
