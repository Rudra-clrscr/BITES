-- The Bites admin module (25 Dec 2026): removing Bites, shares and the statistics.
--
-- Adds two tables of the Bite service's own (nothing of the backend's is changed):
--   dbo.BiteRemovals  an admin took a Bite down: who, why and when. One per Bite.
--   dbo.BiteShares    a member shared a Bite (site/app Share button): one per member, Bite,
--                     channel and day, so the count can't be inflated by clicking.
-- and lets the Bite service's login read what the statistics need - only those tables and
-- columns (not all of BoncUser: never its Password).
--
-- Run as an admin in SSMS, once in EACH database (Staging, then Prod). Safe to run twice.
-- The service's admin pages answer "admin_not_set_up" until this has run.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

IF OBJECT_ID(N'dbo.BiteRemovals', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.BiteRemovals (
        BiteId     uniqueidentifier NOT NULL CONSTRAINT PK_BiteRemovals PRIMARY KEY,
        RemovedBy  uniqueidentifier NOT NULL,               -- BoncUser.UserRowId of the admin
        Reason     nvarchar(30)     NOT NULL,               -- spam, abusive, misleading, adult, violent, copyright, other
        Note       nvarchar(500)    NULL,
        RemovedAt  datetime2        NOT NULL CONSTRAINT DF_BiteRemovals_RemovedAt DEFAULT SYSUTCDATETIME()
    );
END
GO

IF OBJECT_ID(N'dbo.BiteShares', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.BiteShares (
        ShareId    bigint IDENTITY(1, 1) NOT NULL CONSTRAINT PK_BiteShares PRIMARY KEY,
        BiteId     uniqueidentifier NOT NULL,
        UserId     uniqueidentifier NOT NULL,
        Channel    nvarchar(30)     NOT NULL,               -- whatsapp, linkedin, x, facebook, email, copy_link, other
        ShareDay   date             NOT NULL,
        CreatedAt  datetime2        NOT NULL CONSTRAINT DF_BiteShares_CreatedAt DEFAULT SYSUTCDATETIME(),
        CONSTRAINT UQ_BiteShares_Once_A_Day UNIQUE (BiteId, UserId, Channel, ShareDay)
    );
    CREATE INDEX IX_BiteShares_Bite ON dbo.BiteShares (BiteId);
END
GO

-- The Bite service's login (bonc_bite_service on Staging, bonc_bite_prod on Prod - picked from
-- the database name): its own two tables, and reading what the statistics show.
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXEC (N'GRANT SELECT, INSERT ON dbo.BiteRemovals TO ' + @who);
EXEC (N'GRANT SELECT, INSERT ON dbo.BiteShares TO ' + @who);
-- remove = the backend's soft delete, as the author's delete already does
EXEC (N'GRANT UPDATE ON dbo.Bites (IsDeleted, DeletedAt) TO ' + @who);
-- names next to Bites and comments, and the profile place for "Bites per location"
-- (only these columns of BoncUser)
EXEC (N'GRANT SELECT ON dbo.BoncUser (UserRowId, FirstName, LastName, IsActive, IsDeleted, Location, CountryCode) TO ' + @who);
-- activity for "trending" and a Bite's details
IF OBJECT_ID(N'dbo.BiteViews', N'U') IS NOT NULL           EXEC (N'GRANT SELECT ON dbo.BiteViews TO ' + @who);
IF OBJECT_ID(N'dbo.BiteGlanceReactions', N'U') IS NOT NULL EXEC (N'GRANT SELECT ON dbo.BiteGlanceReactions TO ' + @who);
IF OBJECT_ID(N'dbo.BiteGlanceComments', N'U') IS NOT NULL  EXEC (N'GRANT SELECT ON dbo.BiteGlanceComments TO ' + @who);
SELECT @who AS GrantedTo;
GO

-- Check: both tables exist and the login may use them (every column 1, PasswordRead_MustBe0 = 0).
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXECUTE AS USER = @who;
SELECT HAS_PERMS_BY_NAME(N'dbo.BiteRemovals', N'OBJECT', N'INSERT')        AS RemovalsInsert,
       HAS_PERMS_BY_NAME(N'dbo.BiteShares', N'OBJECT', N'INSERT')          AS SharesInsert,
       HAS_PERMS_BY_NAME(N'dbo.BiteViews', N'OBJECT', N'SELECT')           AS ViewsRead,
       HAS_PERMS_BY_NAME(N'dbo.BiteGlanceReactions', N'OBJECT', N'SELECT') AS ReactionsRead,
       HAS_PERMS_BY_NAME(N'dbo.BiteGlanceComments', N'OBJECT', N'SELECT')  AS CommentsRead,
       HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'FirstName', N'COLUMN') AS NamesRead,
       HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'Location', N'COLUMN')  AS PlaceRead,
       HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'CountryCode', N'COLUMN') AS CountryRead,
       HAS_PERMS_BY_NAME(N'dbo.BoncUser', N'OBJECT', N'SELECT', N'Password', N'COLUMN')  AS PasswordRead_MustBe0;
REVERT;
GO
