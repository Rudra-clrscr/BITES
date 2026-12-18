-- The BiteId on the post or article a Bite was made from (asked for by the site team, 18 Dec 2026).
--
-- Articles, NetworkArticles and Posts get a BiteId column: the newest live Bite made
-- from that row, or NULL. The feed reads it with the post, so it knows "View BONC Bite" or
-- "Make a Bite" without asking anyone. The Bite service keeps it right:
--   - saving a Bite sets it, in the same transaction as the Bite itself;
--   - deleting a Bite moves it to that row's newest remaining live Bite, or back to NULL.
-- Nothing else should write it. GroupPosts has no column (site team's choice, 18 Dec): Bites of
-- group posts are not linked; the service links any table only once it has the column. It does not change when a member is deactivated: a reader that
-- shows the Bite should still skip Bites of members who are not active, as GET /api/bites does.
--
-- Run it as an admin in SSMS, once in EACH database: first RN_BoncNetwork_Staging, then
-- RN_BoncNetwork_Prod. Choose the database in the toolbar (or the USE line) and check the first
-- result says the one you meant. Safe to run twice. The service can be deployed before or after:
-- it writes the column only once it exists and the service's login may write it.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

-- 1. The column (left alone where it is already there, e.g. added by a backend migration)
IF COL_LENGTH('dbo.Articles', 'BiteId') IS NULL        ALTER TABLE dbo.Articles        ADD BiteId uniqueidentifier NULL;
IF COL_LENGTH('dbo.NetworkArticles', 'BiteId') IS NULL ALTER TABLE dbo.NetworkArticles ADD BiteId uniqueidentifier NULL;
IF COL_LENGTH('dbo.Posts', 'BiteId') IS NULL           ALTER TABLE dbo.Posts           ADD BiteId uniqueidentifier NULL;
GO

-- 2. The Bite service's login may read and write that one column, nothing more
--    (bonc_bite_service on Staging, bonc_bite_prod on Prod - picked from the database name)
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
DECLARE @t sysname, @sql nvarchar(400);
DECLARE @tables TABLE (Name sysname NOT NULL PRIMARY KEY);
INSERT INTO @tables VALUES (N'Articles'), (N'NetworkArticles'), (N'Posts');
WHILE EXISTS (SELECT 1 FROM @tables)
BEGIN
    SELECT TOP 1 @t = Name FROM @tables;
    DELETE FROM @tables WHERE Name = @t;
    SET @sql = N'GRANT SELECT, UPDATE ON dbo.' + QUOTENAME(@t) + N' (BiteId) TO ' + QUOTENAME(@who) + N';';
    EXEC (@sql);
END
SELECT @who AS GrantedTo;
GO

-- 3. Bites made before today: each source gets its newest live Bite
;WITH newest AS (
    SELECT b.SourcePostId, b.BiteId,
           ROW_NUMBER() OVER (PARTITION BY b.SourcePostId ORDER BY b.CreatedAt DESC) AS Rn
    FROM dbo.Bites b
    JOIN dbo.BoncUser u ON u.UserRowId = b.AuthorId
    WHERE b.SourcePostId IS NOT NULL AND b.IsDeleted = 0
      AND ISNULL(u.IsActive, 1) = 1 AND ISNULL(u.IsDeleted, 0) = 0)
SELECT SourcePostId, BiteId INTO #newest FROM newest WHERE Rn = 1;

UPDATE a SET BiteId = n.BiteId FROM dbo.Articles a        JOIN #newest n ON n.SourcePostId = a.Id;
UPDATE a SET BiteId = n.BiteId FROM dbo.NetworkArticles a JOIN #newest n ON n.SourcePostId = a.Id;
UPDATE a SET BiteId = n.BiteId FROM dbo.Posts a           JOIN #newest n ON n.SourcePostId = a.Id;
DROP TABLE #newest;
GO

-- 4. Check: sources with a BiteId per table, and that every one points at a live Bite of that source
SELECT 'Articles' AS TableName, COUNT(*) AS WithBite FROM dbo.Articles WHERE BiteId IS NOT NULL
UNION ALL SELECT 'NetworkArticles', COUNT(*) FROM dbo.NetworkArticles WHERE BiteId IS NOT NULL
UNION ALL SELECT 'Posts', COUNT(*) FROM dbo.Posts WHERE BiteId IS NOT NULL;

SELECT s.TableName, s.Id, s.BiteId AS Wrong
FROM (SELECT 'Articles' AS TableName, Id, BiteId FROM dbo.Articles WHERE BiteId IS NOT NULL
      UNION ALL SELECT 'NetworkArticles', Id, BiteId FROM dbo.NetworkArticles WHERE BiteId IS NOT NULL
      UNION ALL SELECT 'Posts', Id, BiteId FROM dbo.Posts WHERE BiteId IS NOT NULL) s
LEFT JOIN dbo.Bites b ON b.BiteId = s.BiteId AND b.SourcePostId = s.Id AND b.IsDeleted = 0
WHERE b.BiteId IS NULL;   -- expect no rows
GO
