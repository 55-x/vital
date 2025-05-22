"""
Vital © 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

# Enable alpha token when in development mode.
alpha: str = "MTM2NzI2MTgzOTQ3NzU3MTc5NA.GiFIQ7.M8s3GPijASR1IMvj_A9pufgwTnMo9b-J3Img3Q" # Vital Alpha
token: str = "MTM3MjE1OTkwODEyODEwMDM2Mg.GAGo6m.ddrSWClxaC0txDVFkxuJRrf2PqLrMPfKNvQmP0" # Vital
v2: str = "MTM3MDM5MzE0NDk4NTc4MDI0NA.GoONA5.20cwUhUyFxwIae9H1BbXe_8PfvAXO1T3GoUvpU" # Vital V2
owner_ids = [110267825616084992, 1365002561937084588] # ozu's id, dar's id
admin_ids = [
    315600386230714368, # Ian
    286229269779185666, # Dar - Old account
    1365002561937084588, # Dar - New account
    1366284137652027432, # Gio
    1367866498676428800, # Suge
    1336311564185108511, # Suge other account
    ]
shard_count = 2

prefix: str = "," # Changeable Prefix
support_server: str = "https://discord.gg/vitalbot"
support_server_id: int = 1367177146845630618 # Change this
vital_id: int = 1365339553392623658

annoying_users: list = [
    469965172702969877, # Jonathan (Bleed Bot Owner)
    186532514163064842, # Derick (Bleed Bot Developer)
    345462882902867969, # Ethan (Wock Bot Developer)
    352190010998390796, # Cop (Rival Bot Developer)
]

vital_skids: list = [
    None # I'll update this once someone tries to skid vital.
]

class Authorization:
    """
    Vital's API authorization
    """
    
    class Redis:

        host='redis-11083.c325.us-east-1-4.ec2.redns.redis-cloud.com',
        port=11083,
        decode_responses=True,
        username="default",
        password="ypNRx31YzEwwbfPSmTXpkNlbng42f8vg"

    coinbasemarket: str = "11925c03-4b56-495c-96b0-d0c8d3a44c67"

    class Spotify:
        """
        Spotify API credentials
        """
        
        client_id: str = "26b9821617424565b5f635fdb6135268"
        client_secret: str = "8420472a6685407e897751d8acccb176"

    class LastFM:
        """
        LastFM API credentials
        """
        
        api_key: str = "8685c791d97878f8c67311a171f6bf22" # Changed to Vital API
        client_secret: str = "ae3cadfcf30428ce5342ec1ec90d8ef2"

class Database:
    """
    Vital's Database
    """

    user: str = "postgres"
    password: str = "xv-!vxfear?"
    database: str = "vital"
    host: str = "localhost" # Use when localhosting or on VPS.
    port: int = 5432

class Color:
    """
    Vital's Colour Pallette
    """

    default: int = 0x36363b
    info: int = 0xFFFFFF
    warn: int = 0xfaa71b
    approve: int = 0xa3eb78
    deny: int = 0xff6564
    cooldown: int = 0x5bc4f0

class Emote:
    """
    Vital's Standard Emotes
    """

    approve: str = "<:approve:1365494163373822072>"
    deny: str = "<:deny:1365494161163423774>"
    warn: str = "<:warn:1365494154729095278>"
    loading: str = ""
    cooldown: str = "<:cooldown:1365494162266259579>"
    search: str = "🔎"
    remove: str = "<:remove:1365494158646706247>"
    add: str = "<:add:1365494195178967180>"
    permissions: str = "👷‍♂️"

    class Interface:
        """
        Vital's Interface Emotes
        """

        lock: str = "<:lock:1365494045584916711>"
        unlock: str = "<:unlock:1365494042716143647>"
        reveal: str = "<:reveal:1365494044360179753>"
        information: str = "<:information:1365494046566645852>"
        increase: str = "<:increase:1365494048114212914>"
        decrease: str = "<:decrease:1365494051662467233>"
        ghost: str = "<:ghost:1365494049208795136>"
        disconnect: str = "<:disconnect:1365494050555166840>"
        activity: str = "<:activity:1365494054766510110>"
        claim: str = "<:claim:1365494083614933103>"
        warn: str = "<:warn:1365494154729095278>"

    class Music:
        """
        Vital's Music Emotes
        """

        resume: str = "<:play:1365493775149043834>"
        pause: str = "<:pause:1365493777669689406>"
        next: str = "<:next_track:1365493776474177636>"
        previous: str = "<:previous_track:1365493778797957261>"
        queue: str = "📀"
        playing: str = "💿"
        headphones: str = "🎧"
        note: str = "🎵"
        spotify: str = "<:spotify:1365494155945447495>"
        lastfm: str = "<:lastfm:1365494159829635236>"
        shazam: str = "<:shazam:1365494157283430410>"
        soundcloud: str = "<:soundcloud:1365876227818258524>"
        youtube: str = "<:youtube:1365876229026222150>"
        apple_music: str = "<:apple_music:1365876230926241883>"

    class System:
        """
        Vital's System Emotes
        """

        ram: str = "<:ram:1365493891759083582>"
        motherboard: str = "<:motherboard:1365493889611595776>"
        ssd: str = "<:773290639990718504:1365493883508752445>"
        terminal: str = "<:terminal:1365493888458162208>"
        network: str = "<:network:1365493884700065923>"
        node: str = "<:node:1365493886256021598>"
        read: str = "💾"
        write: str = "💽"

    class Paginator:
        """
        Vital's Paginator Emotes
        """

        previous: str = "<:previous:1365493987900784742>"
        next: str = "<:next:1365493989171531938>"
        cancel: str = "<:cancel:1365493991587577856>"
        navigate: str = "<:navigate:1365493990337679380>"

    class Badges:
        """
        Vital's Profile Badges
        """

        verified_bot_developer: str = "<:verified_bot_developer:1365494167085776926>"
        staff: str = "<:staff:1365494264213278741>"
        partner: str = "<:partner:1365494265249136722>"
        nitro: str = "<:nitro:1365494267421786222>"
        hypesquad_bravery: str = "<:hypesquad_bravery:1365494268978008144>"
        hypesquad_balance: str = "<:hypesquad_balance:1365494270475243550>"
        hypesquad_brilliance: str = "<:hypesquad_brilliance:1365494350112489472>"
        hypesquad: str = "<:hypesquad:1365494277735583865>"
        early_supporter: str = "<:early_supporter:1365494279199391826>"
        discord_certified_moderator: str = "<:discord_certified_moderator:1365494280625590384>"
        bug_hunter_level_2: str = "<:bug_hunter_level_2:1365494281904853052>"
        bug_hunter: str = "<:bug_hunter:1365494283058282536>"
        boost: str = "<:boost:1365494284333088778>"
        active_developer: str = "<:active_developer:1365494285507629056>"
