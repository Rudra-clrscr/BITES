-- Bite layouts (29 Dec 2026): where a Bite's card shows its image and its key points, as the
-- author picked before posting (app/bite_layout.py, design/bte posiioning theme).
--
-- Adds one table of the Bite service's own (nothing of the backend's is changed):
--   dbo.BiteLayouts  one row per Bite posted with a layout. A Bite without a row (every Bite from
--                    before, or one posted without a layout) is the standard card: image on top,
--                    key points after the text.
-- The service's login may read it and add rows: nothing else, so a saved layout is never changed
-- or removed by the service.
--
-- Run as an admin in SSMS, once in EACH database (Staging, then Prod). Safe to run twice.
-- Until it has run, Bites are posted without their layout (the save answer says so) and every
-- card is the standard one. No deploy setting is needed.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

IF OBJECT_ID(N'dbo.BiteLayouts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.BiteLayouts (
        BiteId             uniqueidentifier NOT NULL CONSTRAINT PK_BiteLayouts PRIMARY KEY,   -- dbo.Bites.BiteId
        ImagePosition      nvarchar(10)     NOT NULL
            CONSTRAINT CK_BiteLayouts_Image CHECK (ImagePosition IN (N'top', N'middle', N'hidden')),
        KeyPointsPosition  nvarchar(10)     NOT NULL
            CONSTRAINT CK_BiteLayouts_KeyPoints CHECK (KeyPointsPosition IN (N'start', N'end', N'inline')),
        CreatedAt          datetime2        NOT NULL CONSTRAINT DF_BiteLayouts_CreatedAt DEFAULT SYSUTCDATETIME()
    );
END
GO

DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXEC (N'GRANT SELECT, INSERT ON dbo.BiteLayouts TO ' + @who);
SELECT @who AS GrantedTo;
GO

-- Check, as the service's login: the first two 1, the last two 0.
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXECUTE AS USER = @who;
SELECT HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'SELECT')  AS ReadLayouts,
       HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'INSERT')  AS SaveLayouts,
       HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'UPDATE')  AS Change_MustBe0,
       HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'DELETE')  AS Delete_MustBe0;
REVERT;
GO
