-- A member's notifications for the BONC.me Alerts tab (28 Dec 2026): app/notifications.py.
--
--   GET  /v1/notifications               every row of the member's in dbo.Notifications, newest first
--   GET  /v1/notifications/unread-count  the badge
--   POST /v1/notifications/read          mark some or all read (IsRead = 1, ReadAt), own rows only
--
-- Reading needs SELECT on Notifications and BoncUser (FirstName, LastName): db/bite_alerts_bell.sql
-- already gives them, and they are given again here so this file works on its own.
-- Marking read needs UPDATE on just two columns, IsRead and ReadAt. Nothing else of a notification
-- can be changed, and none can be removed.
--
-- Run as an admin in SSMS, once in EACH database (Staging, then Prod). Safe to run twice.
-- No deploy setting is needed: the endpoints are on as soon as the code is deployed.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXEC (N'GRANT SELECT ON dbo.Notifications TO '                    + @who);
EXEC (N'GRANT SELECT ON dbo.BoncUser (FirstName, LastName) TO '   + @who);
EXEC (N'GRANT UPDATE ON dbo.Notifications (IsRead, ReadAt) TO '   + @who);
SELECT @who AS GrantedTo;
GO

-- Check, as the service's login: every column 1, except the two last, which must be 0.
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXECUTE AS USER = @who;
SELECT HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'SELECT')                          AS ReadList,
       HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'UPDATE', N'IsRead', N'COLUMN')   AS MarkIsRead,
       HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'UPDATE', N'ReadAt', N'COLUMN')   AS MarkReadAt,
       HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'UPDATE', N'Title', N'COLUMN')    AS EditTitle_MustBe0,
       HAS_PERMS_BY_NAME(N'dbo.Notifications', N'OBJECT', N'DELETE')                          AS Delete_MustBe0;
REVERT;
GO
