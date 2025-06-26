--- Drop LastFM tables ---
DROP TABLE IF EXISTS lastfm_rate_limits;
DROP TABLE IF EXISTS lastfm_cache;
DROP TABLE IF EXISTS lastfm;

--- Drop VoiceMaster tables ---
DROP INDEX IF EXISTS idx_voicemaster_activity_timestamp;
DROP INDEX IF EXISTS idx_voicemaster_activity_user;
DROP INDEX IF EXISTS idx_voicemaster_activity_channel;
DROP INDEX IF EXISTS idx_voicemaster_activity_guild;
DROP INDEX IF EXISTS idx_voicemaster_channels_owner;
DROP INDEX IF EXISTS idx_voicemaster_channels_guild;

DROP TABLE IF EXISTS voicemaster.activity_log;
DROP TABLE IF EXISTS voicemaster.channels;
DROP TABLE IF EXISTS voicemaster.categories;
DROP TABLE IF EXISTS voicemaster.leaderboard;
DROP TABLE IF EXISTS voicemaster.configuration;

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