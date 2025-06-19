"""
Vital © 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

# Enable alpha token when in development mode.
alpha: str = "MTM2NzI2MTgzOTQ3NzU3MTc5NA.GiFIQ7.M8s3GPijASR1IMvj_A9pufgwTnMo9b-J3Img3Q" # Vital Alpha
token: str = "MTM3MjE1OTkwODEyODEwMDM2Mg.GAGo6m.ddrSWClxaC0txDVFkxuJRrf2PqLrMPfKNvQmP0" # Vital
v2: str = "MTM4NTIyODY4NzU1Njg3MDI3NQ.GeGKmB.vOYrmkcA9YQURmKuKqF0V-qFtSA2LcmFejXspA" # Vital V2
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

# Worker tokens for voicemaster
WORKER_TOKENS = [
    "MTM4NTI3MTYwMTUwMjYyMTcwNg.G4QOQr.wbjrgK1MNrJ_SAe58hmQE7-z9bbna-e3Q_GqK4",
    "MTM4NTI3MTcyMzI5Njk1MjM0MA.G4R3BS.vH08dFeaxob6EFeXtVFy_f9Eai97KLUEkydFGY"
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

    approve: str = "<:approve:1375614260369166476>"
    deny: str = "<:deny:1375614273123909662>"
    warn: str = "<:warn:1375614248130183240>"
    loading: str = "<a:loading:1375614285610483904>"
    cooldown: str = "<:cooldown:1375614266857623552>"
    search: str = "🔎"
    remove: str = "<:remove:1375614223153107015>"
    add: str = "<:add:1375614254312329246>"
    permissions: str = "👷‍♂️"

    class Interface:
        """
        Vital's Interface Emotes
        """

        lock: str = "<:lock:1375614357735608351>"
        unlock: str = "<:unlock:1375614347229003816>"
        reveal: str = "<:reveal:1375614352761294918>"
        information: str = "<:information:1375614364131790960>"
        increase: str = "<:increase:1375614369802485992>"
        decrease: str = "<:decrease:1375614388647624846>"
        ghost: str = "<:ghost:1375614375884361780>"
        disconnect: str = "<:disconnect:1375614381160927282>"
        activity: str = "<:activity:1375614402698412052>"
        claim: str = "<:claim:1375614394163007640>"
        warn: str = "<:warn:1365494154729095278>"

    class Music:
        """
        Vital's Music Emotes
        """

        resume: str = "<:play:1375614431064625316>"
        pause: str = "<:pause:1375614474840440962>"
        next: str = "<:nexttrack:1375614461016014938>"
        previous: str = "<:lasttrack:1375614605526564984>"
        queue: str = "📀"
        playing: str = "💿"
        headphones: str = "🎧"
        note: str = "🎵"
        spotify: str = "<:spotify:1375614236578938930>"
        lastfm: str = "<:lastfm:1375614279499124786>"
        shazam: str = "<:shazam:1375614230757245048>"
        soundcloud: str = "<:soundcloud:1375614664137904198>"
        youtube: str = "<:youtube:1375614653459206144>"
        apple_music: str = "<:Apple_Music:1375614636141051904>"

    class Paginator:
        """
        Vital's Paginator Emotes
        """

        previous: str = "<:previous:1375614329658806342>"
        next: str = "<:next:1375614321706406008>"
        cancel: str = "<:exit:1375614304254169141>"
        navigate: str = "<:navigate:1375614314114973736>"

    class Badges:
        """
        Vital's Profile Badges
        """

        verified_bot_developer: str = "<:verified_bot_developer:1375614121927512165>"
        staff: str = "<:staff:1375614130647601252>"
        partner: str = "<:partner:1375614137115086980>"
        nitro: str = "<:nitro:1375614143327109120>"
        hypesquad_bravery: str = "<:hypesquad_bravery:1375614155301589152>"
        hypesquad_balance: str = "<:hypesquad_balance:1375614162994204773>"
        hypesquad_brilliance: str = "<:hypesquad_brilliance:1375614149417242755>"
        hypesquad: str = "<:hypesquad:1375614170980155432>"
        early_supporter: str = "<:early_supporter:1375614177384726710>"
        discord_certified_moderator: str = "<:discord_certified_moderator:1375614183110082610>"
        bug_hunter_level_2: str = "<:bug_hunter_level_2:1375614190303051806>"
        bug_hunter: str = "<:bug_hunter:1375614196405895218>"
        boost: str = "<:boost:1375614202240041071>"
        active_developer: str = "<:active_developer:1375614208166858842>"
