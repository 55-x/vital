--- Vital © 2025–present 440c --- 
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

CREATE TABLE IF NOT EXISTS membercount (
    guild_id BIGINT UNIQUE NOT NULL,
    members BIGINT DEFAULT 0,
    messages BIGINT DEFAULT 0
);

--- Antinuke ---
CREATE TABLE IF NOT EXISTS antinuke (
    guild_id BIGINT UNIQUE NOT NULL,
    whitelist BIGINT[] NOT NULL DEFAULT '{}'::BIGINT[],
    admins BIGINT[] NOT NULL DEFAULT '{}'::BIGINT[],
    botadd JSONB NOT NULL DEFAULT '{}'::JSONB,
    webhook JSONB NOT NULL DEFAULT '{}'::JSONB,
    emoji JSONB NOT NULL DEFAULT '{}'::JSONB,
    ban JSONB NOT NULL DEFAULT '{}'::JSONB,
    kick JSONB NOT NULL DEFAULT '{}'::JSONB,
    channel JSONB NOT NULL DEFAULT '{}'::JSONB,
    role JSONB NOT NULL DEFAULT '{}'::JSONB,
    permissions JSONB NOT NULL DEFAULT '[]'::JSONB  -- Changed from JSONB[] to JSONB
);

--- SERVERS --- 
CREATE TABLE IF NOT EXISTS config (
    guild_id BIGINT UNIQUE NOT NULL,
    prefix VARCHAR(10) DEFAULT ','
);

CREATE TABLE IF NOT EXISTS cache_members (
    guild_id BIGINT NOT NULL,
    member BIGINT NOT NULL,
    roles TEXT[] NOT NULL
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
    attachments TEXT[] DEFAULT '{}'
);

--- Autoresponder --- 

CREATE TABLE IF NOT EXISTS autoresponder (
    guild_id BIGINT NOT NULL,
    trigger TEXT NOT NULL,
    response TEXT NOT NULL
);

--- Sticky Reactions ---

CREATE TABLE IF NOT EXISTS sticky_reaction (
    guild_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    reaction TEXT[] NOT NULL DEFAULT '{}'::TEXT[],
    roles TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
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
    unmute_channel_id_1 BIGINT NOT NULL,
    unmute_channel_id_2 BIGINT,
    bypass_role BIGINT NOT NULL,
    in_vc_role BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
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

CREATE TABLE IF NOT EXISTS voicemaster.sorting (
    guild_id BIGINT NOT NULL,
    category_id BIGINT NOT NULL
);

--- LastFM ---

CREATE TABLE IF NOT EXISTS lastfm (
    user_id BIGINT NOT NULL,
    username TEXT NOT NULL,
    session_key TEXT NOT NULL
);

--- Giveaways ---
CREATE TABLE IF NOT EXISTS giveaways (
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT PRIMARY KEY,
    prize TEXT NOT NULL,
    winners INTEGER NOT NULL,
    end_time TIMESTAMP WITH TIME ZONE NOT NULL,
    repping_vanity BOOLEAN NOT NULL DEFAULT FALSE,
    in_voice_channel BOOLEAN NOT NULL DEFAULT FALSE,
    is_ended BOOLEAN NOT NULL DEFAULT FALSE,
    is_cancelled BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS giveaway_entries (
    giveaway_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (giveaway_id, user_id),
    FOREIGN KEY (giveaway_id) REFERENCES giveaways (message_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS giveaway_winners (
    giveaway_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (giveaway_id, user_id),
    FOREIGN KEY (giveaway_id) REFERENCES giveaways (message_id) ON DELETE CASCADE
);