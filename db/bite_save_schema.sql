-- Read-only. What the Bite service needs to know to insert a Bite exactly as the backend does.
-- Run in SSMS against Staging, then save each result grid to this folder (Results.N.csv).
USE RN_BoncNetwork_Staging;
GO

-- R1: identity columns and decimal sizes (Bites, Hashtags, HashtagUsages)
SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, NUMERIC_PRECISION, NUMERIC_SCALE,
       COLUMNPROPERTY(OBJECT_ID(TABLE_SCHEMA + '.' + TABLE_NAME), COLUMN_NAME, 'IsIdentity') AS IsIdentity
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME IN ('Bites', 'Hashtags', 'HashtagUsages')
ORDER BY TABLE_NAME, ORDINAL_POSITION;

-- R2: how the backend stores a Bite's hashtags (name case, # or not, entity type, usage count)
SELECT TOP 25 h.Id, h.Name, h.UsageCount, u.EntityType, u.EntityId, u.CreatedAt
FROM dbo.HashtagUsages u JOIN dbo.Hashtags h ON h.Id = u.HashtagId
WHERE u.EntityType LIKE '%bite%'
ORDER BY u.CreatedAt DESC;

-- R3: every entity type hashtags are used for
SELECT EntityType, COUNT(*) AS Uses FROM dbo.HashtagUsages GROUP BY EntityType;

-- R4: indexes and triggers on the hashtag tables and Bites (a unique Name? a trigger that counts?)
SELECT OBJECT_NAME(i.object_id) AS TableName, i.name, i.is_unique,
       STUFF((SELECT ',' + c.name FROM sys.index_columns ic
              JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
              WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id FOR XML PATH('')), 1, 1, '') AS Columns
FROM sys.indexes i
WHERE OBJECT_NAME(i.object_id) IN ('Hashtags', 'HashtagUsages') AND i.name IS NOT NULL;
SELECT OBJECT_NAME(parent_id) AS TableName, name FROM sys.triggers
WHERE OBJECT_NAME(parent_id) IN ('Bites', 'Hashtags', 'HashtagUsages');

-- R5: Bites made from an article or post: what SourceType and SourceAuthorId the backend saved
SELECT TOP 20 SourcePostId, SourceType, SourceAuthorId, ContentType, ContentTypeId,
       CASE WHEN KeyPoints IS NULL THEN 'NULL' WHEN KeyPoints = '[]' THEN '[]' ELSE 'items' END AS KeyPointsKind,
       TaglineStyle, TaglineX, TaglineY
FROM dbo.Bites WHERE SourcePostId IS NOT NULL OR Tagline IS NOT NULL
ORDER BY CreatedAt DESC;

-- R6: the article / post tables, to find a source's writer (SourceAuthorId)
SELECT t.name AS TableName, c.name AS ColumnName, ty.name AS DataType
FROM sys.tables t
JOIN sys.columns c ON c.object_id = t.object_id
JOIN sys.types ty ON ty.user_type_id = c.user_type_id
WHERE (t.name LIKE '%Article%' OR t.name LIKE '%Post%')
  AND (c.name LIKE '%Id' OR c.name LIKE '%UserRowId%' OR c.name LIKE '%Author%' OR c.name LIKE '%CreatedBy%' OR c.name LIKE '%IsDeleted%')
ORDER BY t.name, c.column_id;

-- R7: the member table the Bite's AuthorId points to
SELECT c.name AS ColumnName, ty.name AS DataType
FROM sys.columns c JOIN sys.types ty ON ty.user_type_id = c.user_type_id
WHERE c.object_id = OBJECT_ID('dbo.BoncUser')
  AND (c.name LIKE '%RowId%' OR c.name LIKE '%Active%' OR c.name LIKE '%Delete%' OR c.name LIKE '%Name%');
