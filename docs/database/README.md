# Database migration preparation

`postgresql_schema.sql` is the reviewed schema reference. The executable, versioned Supabase migrations are under `supabase/migrations/`. They are not applied automatically by the application. The approved local data migration is complete; the Chunk 4 migration report is in [PLATFORM_UPGRADE_CHUNK4.md](../reports/PLATFORM_UPGRADE_CHUNK4.md).

Authentication migrations `0003_authentication.sql` and `0004_pending_registration.sql` are applied. They add Auth UUID links, role mappings, ownership indexes, and durable password-free registration intent without creating accounts or passwords for existing customers. See [PLATFORM_UPGRADE_CHUNK5.md](../reports/PLATFORM_UPGRADE_CHUNK5.md).
