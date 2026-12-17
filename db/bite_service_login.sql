-- A login for the Bite service, with only what POST /v1/bite/draft/save needs. Run once as an
-- admin (sa) in SSMS on the BONC database server. Put a long random password in place of the placeholder,
-- and the same in deploy/.env (BITE_DB_PASSWORD) and bite_service/.env - nowhere else.
USE master;
CREATE LOGIN bonc_bite_service WITH PASSWORD = '<long random password>', CHECK_POLICY = ON;
GO
USE RN_BoncNetwork_Staging;
CREATE USER bonc_bite_service FOR LOGIN bonc_bite_service;
-- write a Bite and its hashtags
GRANT SELECT, INSERT ON dbo.Bites TO bonc_bite_service;            -- SELECT: OUTPUT INSERTED.CreatedAt
GRANT UPDATE ON dbo.Bites (IsDeleted, DeletedAt) TO bonc_bite_service; -- delete = hide, nothing else
GRANT SELECT, INSERT, UPDATE ON dbo.Hashtags TO bonc_bite_service; -- UPDATE: UsageCount + 1
GRANT SELECT, INSERT ON dbo.HashtagUsages TO bonc_bite_service;
-- read only these columns: the author's state, and a source's writer and slug (Slug: since 17 Dec)
GRANT SELECT ON dbo.BoncUser (UserRowId, IsActive, IsDeleted) TO bonc_bite_service;
GRANT SELECT ON dbo.Articles (Id, UserId, IsDeleted, Slug) TO bonc_bite_service;
GRANT SELECT ON dbo.NetworkArticles (Id, UserId, IsDeleted, Slug) TO bonc_bite_service;
GRANT SELECT ON dbo.Posts (Id, UserRowId, IsDeleted) TO bonc_bite_service;
GRANT SELECT ON dbo.GroupPosts (Id, UserId, IsDeleted) TO bonc_bite_service;
GO
-- Check: as bonc_bite_service this works...
--   SELECT TOP 1 BiteId FROM dbo.Bites;
-- ...and this is refused (no access to members' other data):
--   SELECT TOP 1 FirstName FROM dbo.BoncUser;
