--- Vital --- 
--- © 2025–present 440c --- 
--- Licensed under the Eclipse Public License v2.0. --- 
--- Distributed on an "AS IS" basis, without warranties or conditions of any kind. --- 
--- Full license: https://www.eclipse.org/legal/epl-2.0/ --- 

--- GLOBAL ---
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE IF NOT EXISTS traceback (
    id SERIAL PRIMARY KEY NOT NULL,
    command TEXT NOT NULL,
    error_code TEXT NOT NULL,
    error_message TEXT NOT NULL,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    date TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

--- MEMBER ---

CREATE TABLE IF NOT EXISTS afk (
    user_id BIGINT UNIQUE NOT NULL,
    status TEXT DEFAULT 'AFK'::TEXT,
    date TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

--- SERVERS --- 
CREATE TABLE IF NOT EXISTS config (
    guild_id BIGINT UNIQUE NOT NULL,
    prefix VARCHAR(10) DEFAULT ','
);

CREATE TABLE IF NOT EXISTS fake_permissions (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    permission VARCHAR(64) NOT NULL,
    granted BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (guild_id, role_id, permission)
);

CREATE TABLE IF NOT EXISTS autorole (
    guild_id BIGINT PRIMARY KEY,
    role_id BIGINT[] NOT NULL
);

CREATE TABLE IF NOT EXISTS boosters_lost (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    expired_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS message_snipe (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    username TEXT NOT NULL,
    content TEXT NOT NULL,
    channel_id BIGINT NOT NULL,
    timestamp TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    attachments TEXT[] DEFAULT '{}'  -- New column to store attachment URLs as an array of text
);

--- AntiNuke ---
CREATE TABLE IF NOT EXISTS antinuke (
    guild_id BIGINT UNIQUE NOT NULL,
    whitelist BIGINT[] NOT NULL DEFAULT '{}'::BIGINT[],
    admins BIGINT[] NOT NULL DEFAULT '{}'::BIGINT[],
    botadd JSONB NOT NULL DEFAULT '{}'::JSONB,
    webhook JSONB NOT NULL DEFAULT '{}'::JSONB,
    emoji JSONB NOT NULL DEFAULT '{}'::JSONB,
    ban JSONB NOT NULL DEFAULT '{"status": false, "punishment": null, "threshold": 3}'::JSONB,  -- Default threshold for ban
    kick JSONB NOT NULL DEFAULT '{"status": false, "punishment": null, "threshold": 3}'::JSONB,  -- Default threshold for kick
    channel JSONB NOT NULL DEFAULT '{}'::JSONB,
    role JSONB NOT NULL DEFAULT '{}'::JSONB,
    permissions JSONB NOT NULL DEFAULT '{"status": false, "type": "grant", "permissions": []}'::JSONB
);

--- VoiceMaster ---
CREATE SCHEMA IF NOT EXISTS voicemaster;

CREATE TABLE IF NOT EXISTS voicemaster.configuration (
    guild_id BIGINT UNIQUE NOT NULL,
    category_id BIGINT NOT NULL,
    interface_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    leaderboard_channel_id BIGINT NOT NULL,
    leaderboard_message_id BIGINT NOT NULL,
    unmute_channel_id BIGINT NOT NULL,
    role_id BIGINT,
    region TEXT,
    bitrate BIGINT
);

CREATE TABLE IF NOT EXISTS voicemaster.channels (
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    owner_id BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS voicemaster.leaderboard (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    total_voice_time BIGINT DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

--- LastFM ---

CREATE TABLE IF NOT EXISTS lastfm (
    user_id BIGINT NOT NULL,
    username TEXT NOT NULL,
    session_key TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS giveaways (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    prize TEXT NOT NULL,
    winners INTEGER NOT NULL DEFAULT 1,
    end_time TIMESTAMP WITH TIME ZONE NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    is_ended BOOLEAN NOT NULL DEFAULT FALSE,
    is_cancelled BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_giveaways_guild_id ON giveaways(guild_id);
CREATE INDEX IF NOT EXISTS idx_giveaways_message_id ON giveaways(message_id);
CREATE INDEX IF NOT EXISTS idx_giveaways_end_time ON giveaways(end_time) WHERE NOT is_ended AND NOT is_cancelled;

CREATE TABLE IF NOT EXISTS giveaway_entries (
    id SERIAL PRIMARY KEY,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    entered_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    UNIQUE(giveaway_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_giveaway_entries_giveaway_id ON giveaway_entries(giveaway_id);

CREATE TABLE IF NOT EXISTS giveaway_winners (
    id SERIAL PRIMARY KEY,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    selected_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    UNIQUE(giveaway_id, user_id)
);