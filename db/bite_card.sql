-- Bite cards (29 Dec 2026): the card's own pieces, beside its layout (app/bite_layout.py,
-- app/bite_card.py, design/bte posiioning theme):
--   Style         standard | comparison | steps
--   Tag           the chip above the title ("Market pulse")
--   CalloutLabel  the callout box's label ("Key metric") ...
--   CalloutText   ... and its line
--   Blocks        JSON: {"Comparison": {...}} or {"Steps": [...]}, for Style comparison / steps
--
-- Adds these columns to our own dbo.BiteLayouts (db/bite_layout.sql must have run first). Nothing
-- of the backend's is changed. The login's SELECT, INSERT on the table already covers them.
--
-- Run as an admin in SSMS, once in EACH database (Staging, then Prod). Safe to run twice.
-- Pick the database in the toolbar and run the whole file (no text selected).
-- Until it has run, Bites are posted with their positions only (the save answer says so).

SELECT DB_NAME() AS RunningIn;
GO

IF OBJECT_ID(N'dbo.BiteLayouts', N'U') IS NULL
    THROW 50000, 'dbo.BiteLayouts is missing: run db/bite_layout.sql first.', 1;
GO

IF COL_LENGTH(N'dbo.BiteLayouts', N'Style') IS NULL
    ALTER TABLE dbo.BiteLayouts ADD
        Style         nvarchar(12)   NOT NULL CONSTRAINT DF_BiteLayouts_Style DEFAULT N'standard'
            CONSTRAINT CK_BiteLayouts_Style CHECK (Style IN (N'standard', N'comparison', N'steps')),
        Tag           nvarchar(40)   NULL,
        CalloutLabel  nvarchar(30)   NULL,
        CalloutText   nvarchar(200)  NULL,
        Blocks        nvarchar(2000) NULL
            CONSTRAINT CK_BiteLayouts_Blocks CHECK (Blocks IS NULL OR ISJSON(Blocks) = 1);
GO

-- Check: the five columns are there, and the service's login may read and add them.
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
SELECT COUNT(*) AS CardColumns_MustBe5 FROM sys.columns
WHERE object_id = OBJECT_ID(N'dbo.BiteLayouts') AND name IN (N'Style', N'Tag', N'CalloutLabel', N'CalloutText', N'Blocks');
EXECUTE AS USER = @who;
SELECT HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'INSERT') AS SaveCard,
       HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'SELECT', N'Blocks', N'COLUMN') AS ReadCard,
       HAS_PERMS_BY_NAME(N'dbo.BiteLayouts', N'OBJECT', N'UPDATE') AS Change_MustBe0;
REVERT;
GO
