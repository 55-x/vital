--- Drop LastFM tables ---
DROP TABLE IF EXISTS lastfm_rate_limits;
DROP TABLE IF EXISTS lastfm_cache;
DROP TABLE IF EXISTS lastfm;

--- Drop VoiceMaster tables ---
-- Drop indexes first
DROP INDEX IF EXISTS idx_voicemaster_activity_timestamp;
DROP INDEX IF EXISTS idx_voicemaster_activity_user;
DROP INDEX IF EXISTS idx_voicemaster_activity_channel;
DROP INDEX IF EXISTS idx_voicemaster_activity_guild;
DROP INDEX IF EXISTS idx_voicemaster_channels_owner;
DROP INDEX IF EXISTS idx_voicemaster_channels_guild;
DROP INDEX IF EXISTS idx_voicemaster_channels_active;
DROP INDEX IF EXISTS idx_voicemaster_leaderboard_time;

-- Drop triggers
DROP TRIGGER IF EXISTS update_voicemaster_configuration_updated_at ON voicemaster.configuration;

-- Drop functions
DROP FUNCTION IF EXISTS update_updated_at_column();

-- Drop tables in correct order (respecting foreign key constraints)
DROP TABLE IF EXISTS voicemaster.activity_log;
DROP TABLE IF EXISTS voicemaster.channels;
DROP TABLE IF EXISTS voicemaster.leaderboard;
DROP TABLE IF EXISTS voicemaster.configuration;

-- Finally drop the schema
DROP SCHEMA IF EXISTS voicemaster CASCADE;

--- Drop Music tables ---
DROP TABLE IF EXISTS music.playlist_history;
DROP TABLE IF EXISTS music.playlist_shares;
DROP TABLE IF EXISTS music.playlist_likes;
DROP TABLE IF EXISTS music.playlist;

DROP SCHEMA IF EXISTS music CASCADE;

--- Drop other tables ---
DROP TABLE IF EXISTS sticky_reaction;
DROP TABLE IF EXISTS autoresponder;
DROP TABLE IF EXISTS message_snipe;
DROP TABLE IF EXISTS boosters_lost;
DROP TABLE IF EXISTS autorole;
DROP TABLE IF EXISTS fake_permissions;
DROP TABLE IF EXISTS cache_members;
DROP TABLE IF EXISTS config;
DROP TABLE IF EXISTS antinuke;
DROP TABLE IF EXISTS membercount;
DROP TABLE IF EXISTS afk;
DROP TABLE IF EXISTS traceback;

--- Drop extensions ---
DROP EXTENSION IF EXISTS citext; 