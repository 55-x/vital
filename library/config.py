"""
Vital © 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

token: str = "MTM3NDE4Njc3Nzc2NTc0NDY1MQ.GsLzTd.mYsd4wgrrbe9IW2njC3nWueDYLIPwVWhFMn_SI"
alpha: str = "MTM4NTIyODY4NzU1Njg3MDI3NQ.G1lT9H.8CZkxJH7CflT_xFrbonvsBpO_RIWkFPzISayfI"

WORKER_TOKENS = [
    "MTM2ODU3NjAxNjkzNDc2NDY1NA.GtllOS.CLrdSwbAMLjWLw5g9kU9l5ybfDZMC3ZuS6spSk",
    "MTM2ODU3NzExNjI1MzMyNzQyMA.Gr2Ar0.NGR1GzvLiy96NJMLJLRi6E9vFlK7X-GTw_6RvE",
    "MTM2ODU3NzMyODkyNTYzODY4Nw.Gwu5Jo.MR9TTPfL8mNkxLru7a1OdkQZU8TTEsYUGqhHHI",
    "MTM2OTc2NjMwMzQ5NzE5MTUxNA.GN8Xfn.ZqAWS-7K1Y94ctLFDNGNBivdYGWpcPkQ2offK4",
    "MTM4NTI3MTYwMTUwMjYyMTcwNg.G4QOQr.wbjrgK1MNrJ_SAe58hmQE7-z9bbna-e3Q_GqK4",
    "MTM4NTI3MTcyMzI5Njk1MjM0MA.G4R3BS.vH08dFeaxob6EFeXtVFy_f9Eai97KLUEkydFGY",
    "MTM4NTU5NDk1MTA3Njk0MTkxNA.GK7p7t.Kd_k7m6jn5y2WhSV2niORrv2haVUDwI3pvdsGk"
]
BETA_WORKER_TOKENS = [
    "MTM4NTI3MTYwMTUwMjYyMTcwNg.G4QOQr.wbjrgK1MNrJ_SAe58hmQE7-z9bbna-e3Q_GqK4",
    "MTM4NTI3MTcyMzI5Njk1MjM0MA.G4R3BS.vH08dFeaxob6EFeXtVFy_f9Eai97KLUEkydFGY",
    "MTM4NTU5NDk1MTA3Njk0MTkxNA.GK7p7t.Kd_k7m6jn5y2WhSV2niORrv2haVUDwI3pvdsGk"
]


owner_ids = [110267825616084992, 1365002561937084588]
admin_ids = []
shard_count = 1

prefix: str = ","
support_server: str = "https://discord.gg/late"
support_server_id: int = 1369108084953452574
support_channel_id: int = 1387932288448204872
vital_id: int = 1374186777765744651

annoying_users: list = []

vital_skids: list = [
    None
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
        
        api_key: str = "8685c791d97878f8c67311a171f6bf22"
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

        rename: str = "<:rename:1387247888660434954>"
        lock: str = "<:lock:1385380932478832752>"
        unlock: str = "<:unlock:1385380944130736188>"
        permit: str = "<:permit:1385381014746038434>"
        reject: str = "<:reject:1385381022795042867>"
        disconnect: str = "<:disconnect:1385380986245611561>"
        activity: str = ""
        information: str = ""
        increase: str = ""
        decrease: str = ""
        limit: str = "<:increase:1385380995267825845>"
        mute: str = "<:mute:1385381037177176154>"
        ghost: str = "<:ghost:1385380965920280789>"
        reveal: str = "<:reveal:1385380954645856297>"
        claim: str = "<:claim:1385380974476394546>"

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
