-- "View BONC Bite" from the feed the site already loads (18 Dec 2026).
--
-- The backend's article lists do not send the new BiteId column, but they do send each
-- article's old IsBite / Bites fields (from an earlier Bite feature). The Bite service now keeps
-- them in step with BiteId on Articles and NetworkArticles:
--   IsBite = 1 and Bites = {"BiteId":"<id>"} while the article has a live Bite,
--   IsBite = 0 and Bites = NULL once its last Bite is deleted.
-- The site: Article.IsBite and Article.Bites.BiteId -> "View BONC Bite", opening
-- GET /api/bites/{Article.Bites.BiteId}; otherwise "Make a Bite". Sent by the backend's article
-- lists (/api/Article/GetAllArticles, /api/NetworkArticle/GetAll); its mixed feed
-- (/api/commonService/getAllPostsAndArticles) and slug detail always send false/null.
-- Posts have no such fields. BiteStatus / BiteError are not touched.
--
-- Needs db/bite_source_link.sql first (the BiteId column). Run as an admin in SSMS, once in
-- EACH database (Staging, then Prod). Safe to run twice.

-- USE RN_BoncNetwork_Staging;
SELECT DB_NAME() AS RunningIn;
GO

-- 1. For information: articles whose Bites holds the old feature's generated Bite (JSON).
--    Steps 2-3 never touch those (Prod 0 / 0, Staging 6 / 13 on 18 Dec).
SELECT 'Articles' AS TableName,
       SUM(CASE WHEN IsBite = 1 OR Bites IS NOT NULL THEN 1 ELSE 0 END) AS UsingIsBiteOrBites,
       SUM(CASE WHEN BiteStatus IS NOT NULL OR BiteError IS NOT NULL THEN 1 ELSE 0 END) AS UsingBiteStatus
FROM dbo.Articles
UNION ALL
SELECT 'NetworkArticles',
       SUM(CASE WHEN IsBite = 1 OR Bites IS NOT NULL THEN 1 ELSE 0 END),
       SUM(CASE WHEN BiteStatus IS NOT NULL OR BiteError IS NOT NULL THEN 1 ELSE 0 END)
FROM dbo.NetworkArticles;
GO

-- 2. The Bite service's login may write those two columns (and read Bites, to see whether it
--    holds an old generated Bite), nothing more
--    (bonc_bite_service on Staging, bonc_bite_prod on Prod - picked from the database name)
DECLARE @who sysname = CASE DB_NAME() WHEN N'RN_BoncNetwork_Prod' THEN N'bonc_bite_prod' ELSE N'bonc_bite_service' END;
EXEC (N'GRANT UPDATE ON dbo.Articles (IsBite, Bites) TO '        + @who);
EXEC (N'GRANT UPDATE ON dbo.NetworkArticles (IsBite, Bites) TO ' + @who);
EXEC (N'GRANT SELECT ON dbo.Articles (Bites) TO '                + @who);
EXEC (N'GRANT SELECT ON dbo.NetworkArticles (Bites) TO '         + @who);
SELECT @who AS GrantedTo;
GO

-- 3. Articles that already have a Bite: Bites = {"BiteId":"<id>"} (JSON, as the backend sends
--    Bites on; a bare id written earlier on 18 Dec is replaced). Not where Bites holds an old
--    generated Bite ({"Headline": ...}).
UPDATE dbo.Articles        SET IsBite = 1, Bites = N'{"BiteId":"' + LOWER(CONVERT(nvarchar(36), BiteId)) + N'"}'
WHERE BiteId IS NOT NULL AND (Bites IS NULL OR TRY_CONVERT(uniqueidentifier, Bites) IS NOT NULL
      OR CASE WHEN ISJSON(Bites) = 1 THEN JSON_VALUE(Bites, '$.BiteId') END IS NOT NULL);
UPDATE dbo.NetworkArticles SET IsBite = 1, Bites = N'{"BiteId":"' + LOWER(CONVERT(nvarchar(36), BiteId)) + N'"}'
WHERE BiteId IS NOT NULL AND (Bites IS NULL OR TRY_CONVERT(uniqueidentifier, Bites) IS NOT NULL
      OR CASE WHEN ISJSON(Bites) = 1 THEN JSON_VALUE(Bites, '$.BiteId') END IS NOT NULL);
GO

-- 4. Check: every row with a Bite, IsBite = 1 and Bites = its BiteId (InStep = 1, except rows
--    whose Bites holds an old generated Bite, which are left as they were)
SELECT 'Articles' AS TableName, Id, BiteId, IsBite, Bites,
       CASE WHEN IsBite = 1 AND Bites = N'{"BiteId":"' + LOWER(CONVERT(nvarchar(36), BiteId)) + N'"}' THEN 1 ELSE 0 END AS InStep
FROM dbo.Articles WHERE BiteId IS NOT NULL OR IsBite = 1
UNION ALL
SELECT 'NetworkArticles', Id, BiteId, IsBite, Bites,
       CASE WHEN IsBite = 1 AND Bites = N'{"BiteId":"' + LOWER(CONVERT(nvarchar(36), BiteId)) + N'"}' THEN 1 ELSE 0 END
FROM dbo.NetworkArticles WHERE BiteId IS NOT NULL OR IsBite = 1;
GO
