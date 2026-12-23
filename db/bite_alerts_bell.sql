-- Bite alerts in the BONC notification bell (dbo.Notifications), 23 Dec 2026.
--
-- The Bite service adds the alerts the backend does not send:
--   PostLike / Bite            "{Name} liked your Bite"
--   BiteCommentLike / Bite     "{Name} liked your comment on a Bite"
--   BiteViewMilestone / Bite   "50 people viewed your Bite!" (50 / 100 / 500 / 1k distinct viewers)
--   TagMention / Bite          "{Name} mentioned you in a Bite", when a Bite it saves has MentionUserIds
-- Comments and reposts on Bites are already in the bell (the backend sends them) and are left alone.
--
-- These grants let its login read what happened and add bell rows - never change or remove one.
-- Run as an admin in SSMS, once in EACH database (Staging, then Prod). Safe to run twice.
-- Then switch the watcher on: BITE_ALERTS=1 in that server's deploy/.env, and update.sh.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
-- what happened: likes (Kind 1), comment likes, the comments themselves, viewers
EXEC (N'GRANT SELECT ON dbo.BiteGlanceReactions TO '         + @who);
EXEC (N'GRANT SELECT ON dbo.BiteGlanceCommentLikes TO '      + @who);
EXEC (N'GRANT SELECT ON dbo.BiteGlanceComments TO '          + @who);
EXEC (N'GRANT SELECT ON dbo.BiteViews TO '                   + @who);
-- names in the alerts ("Vikas Garg liked your Bite")
EXEC (N'GRANT SELECT ON dbo.BoncUser (FirstName, LastName) TO ' + @who);
-- the bell: its types (a type switched off is not sent) and its rows (read: never send one twice)
EXEC (N'GRANT SELECT ON dbo.NotificationTypeConfigs TO '     + @who);
EXEC (N'GRANT SELECT, INSERT ON dbo.Notifications TO '       + @who);
-- @mentions on a saved Bite, recorded the backend's way
EXEC (N'GRANT SELECT, INSERT ON dbo.BiteGlanceMentions TO '  + @who);
SELECT @who AS GrantedTo;
GO

-- Check: the alerts it has added (empty until BITE_ALERTS=1 and someone likes a Bite)
SELECT TOP 20 NotificationType, Title, Body, CreatedAt
FROM dbo.Notifications
WHERE EntityType = N'Bite' AND NotificationType IN (N'PostLike', N'BiteCommentLike', N'BiteViewMilestone', N'TagMention')
ORDER BY CreatedAt DESC;
GO
