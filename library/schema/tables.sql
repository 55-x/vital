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
    original_message_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    reaction TEXT[] NOT NULL DEFAULT '{}'::TEXT[],
    roles TEXT[] NOT NULL DEFAULT '{}'::TEXT[]
);

--- Music ---

CREATE SCHEMA IF NOT EXISTS music;

CREATE TABLE IF NOT EXISTS music.playlist (
    user_id BIGINT NOT NULL,
    playlist_name TEXT NOT NULL,
    tracks JSONB DEFAULT '[]'::JSONB,
    visability TEXT DEFAULT 'private',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    total_plays BIGINT DEFAULT 0,
    total_likes BIGINT DEFAULT 0,
    PRIMARY KEY (user_id, playlist_name)  -- Make this the primary key
);

CREATE TABLE IF NOT EXISTS music.playlist_likes (
    user_id BIGINT NOT NULL,
    owner_id BIGINT NOT NULL,
    playlist_name TEXT NOT NULL,
    PRIMARY KEY (user_id, owner_id, playlist_name),
    FOREIGN KEY (owner_id, playlist_name) 
        REFERENCES music.playlist (user_id, playlist_name) 
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS music.playlist_shares (
    owner_id BIGINT NOT NULL,
    playlist_name TEXT NOT NULL,
    shared_with BIGINT NOT NULL,
    PRIMARY KEY (owner_id, playlist_name, shared_with),
    FOREIGN KEY (owner_id, playlist_name) 
        REFERENCES music.playlist (user_id, playlist_name) 
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS music.playlist_history (
    owner_id BIGINT NOT NULL,
    playlist_name TEXT NOT NULL,
    track JSONB NOT NULL,
    played_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    PRIMARY KEY (owner_id, playlist_name, played_at),
    FOREIGN KEY (owner_id, playlist_name) 
        REFERENCES music.playlist (user_id, playlist_name) 
        ON DELETE CASCADE
);

--- VoiceMaster ---
CREATE SCHEMA IF NOT EXISTS voicemaster;

CREATE TABLE IF NOT EXISTS voicemaster.configuration (
    guild_id BIGINT UNIQUE NOT NULL,
    category_id BIGINT NOT NULL,
    controls_id BIGINT NOT NULL,
    leaderboard_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    unmute_channel_id BIGINT NOT NULL,
    role_id BIGINT,
    region TEXT DEFAULT 'auto',
    bitrate INTEGER DEFAULT 64000,
    user_limit INTEGER DEFAULT 0,
    max_channels_per_category INTEGER DEFAULT 50,
    default_user_limit INTEGER DEFAULT 0,
    default_bitrate INTEGER DEFAULT 64000,
    auto_delete_empty BOOLEAN DEFAULT true,
    logging_channel_id BIGINT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS voicemaster.leaderboard (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    total_voice_time BIGINT NOT NULL DEFAULT 0,
    channels_created INTEGER DEFAULT 0,
    last_active TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS voicemaster.channels (
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    last_activity TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    settings JSONB DEFAULT '{
        "locked": false,
        "hidden": false,
        "user_limit": null,
        "bitrate": null,
        "region": "auto",
        "permitted_users": [],
        "permitted_roles": [],
        "rejected_users": [],
        "rejected_roles": [],
        "name_format": "{user}''s channel"
    }'::JSONB,
    active_members INTEGER DEFAULT 0,
    total_joins INTEGER DEFAULT 0,
    total_messages INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS voicemaster.activity_log (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    action_type TEXT NOT NULL,
    action_data JSONB DEFAULT '{}'::JSONB,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Indexes for better performance
CREATE INDEX IF NOT EXISTS idx_voicemaster_channels_guild ON voicemaster.channels(guild_id);
CREATE INDEX IF NOT EXISTS idx_voicemaster_channels_owner ON voicemaster.channels(owner_id);
CREATE INDEX IF NOT EXISTS idx_voicemaster_channels_active ON voicemaster.channels(last_activity);
CREATE INDEX IF NOT EXISTS idx_voicemaster_leaderboard_time ON voicemaster.leaderboard(total_voice_time DESC);
CREATE INDEX IF NOT EXISTS idx_voicemaster_activity_guild ON voicemaster.activity_log(guild_id);
CREATE INDEX IF NOT EXISTS idx_voicemaster_activity_channel ON voicemaster.activity_log(channel_id);
CREATE INDEX IF NOT EXISTS idx_voicemaster_activity_user ON voicemaster.activity_log(user_id);
CREATE INDEX IF NOT EXISTS idx_voicemaster_activity_timestamp ON voicemaster.activity_log(timestamp);
 
-- Add foreign key constraints
ALTER TABLE voicemaster.channels
    ADD CONSTRAINT fk_voicemaster_channels_guild
    FOREIGN KEY (guild_id)
    REFERENCES voicemaster.configuration(guild_id)
    ON DELETE CASCADE;

ALTER TABLE voicemaster.leaderboard
    ADD CONSTRAINT fk_voicemaster_leaderboard_guild
    FOREIGN KEY (guild_id)
    REFERENCES voicemaster.configuration(guild_id)
    ON DELETE CASCADE;

ALTER TABLE voicemaster.activity_log
    ADD CONSTRAINT fk_voicemaster_activity_guild
    FOREIGN KEY (guild_id)
    REFERENCES voicemaster.configuration(guild_id)
    ON DELETE CASCADE;

ALTER TABLE voicemaster.activity_log
    ADD CONSTRAINT fk_voicemaster_activity_channel
    FOREIGN KEY (channel_id)
    REFERENCES voicemaster.channels(channel_id)
    ON DELETE CASCADE;

-- Add triggers for updating timestamps
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_voicemaster_configuration_updated_at
    BEFORE UPDATE ON voicemaster.configuration
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

--- LastFM ---

CREATE TABLE IF NOT EXISTS lastfm (
    user_id BIGINT PRIMARY KEY NOT NULL,
    username TEXT NOT NULL,
    session_key TEXT NOT NULL,
    registered_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    last_updated TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    total_scrobbles BIGINT DEFAULT 0,
    error_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS lastfm_cache (
    cache_key TEXT PRIMARY KEY NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS lastfm_rate_limits (
    key_type TEXT NOT NULL,
    key_value TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    last_reset TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    PRIMARY KEY (key_type, key_value)
);

CREATE INDEX IF NOT EXISTS idx_lastfm_cache_expires ON lastfm_cache(expires_at);
CREATE INDEX IF NOT EXISTS idx_lastfm_rate_limits_reset ON lastfm_rate_limits(last_reset);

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
