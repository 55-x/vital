token: str = "MTM2NTMzOTU1MzM5MjYyMzY1OA.GTWRcz.JvPZfaiGwVZ_DYUpbRCe5VaM5jfwgkCLaAAQNU"
owner_ids = [110267825616084992]
shard_count = 1

prefix: str = ","
support_server: str = "https://discord.com/invite/4SMAnEFThw"
support_server_id: int = 1365339816958365849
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

class Database:

    user: str = "postgres"
    password: str = "xv-!vxfear?"
    database: str = "vital"
    host: str = "localhost"
    port: int = 5432

class Color:

    default: int = 0x36363b
    info: int = 0xFFFFFF
    warn: int = 0xfaa71b
    approve: int = 0xa3eb78
    deny: int = 0xff6564
    cooldown: int = 0x5bc4f0

class Emote:

    approve: str = ""
    deny: str = ""
    warn: str = ""
    loading: str = ""
    cooldown: str = ""
    search: str = "🔎"

    class Music:

        resume: str = "<:play:1365393012003438602>"
        pause: str = "<:pause:1365393015392309449>"
        next: str = "<:nexttrack:1365393014100459610>"
        previous: str = "<:lasttrack:1365393016423976960>"
        queue: str = "📀"
        playing: str = "💿"
        headphones: str = "🎧"
        note: str = "🎵"

    class System:

        ram: str = "<:RAM:1365393061039046736>"
        motherboard: str = "<:MOTHERBOARD:1365393022933532732>"
        ssd: str = "<:DISK:1365393017502171207>"
        terminal: str = "<:CMD:1365393021465792593>"
        network: str = "<:NETWORK:1365393018609209436>"
        node: str = "<:NODE:1365393020136198265>"
        read: str = "💾"
        write: str = "💽"

    class Paginator:
        previous: str = "<:previous:1365393026507210782>"
        next: str = "<:next:1365393103011315772>"
        cancel: str = "<:cancel:1365393033750777907>"
        navigate: str = "<:navigate:1365393030978342956>"