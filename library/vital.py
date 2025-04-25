import discord
import asyncio
import aiohttp
import typing
import random
import datetime
import os
import asyncpg
import pathlib
import shutil
import json

from discord import (
    Intents,
    Embed,
    Colour,
    HTTPException,
    NotFound,
    Forbidden,
    Activity,
    ActivityType,
    AllowedMentions,
    TextChannel, VoiceChannel, CategoryChannel,
    Member, User, Guild, Role, Message, Emoji, Sticker, Thread,
    Attachment, Reaction, Interaction
)
from discord.ext import commands
from discord.ext.commands import AutoShardedBot, Context, Command, Group, when_mentioned, when_mentioned_or
from discord.utils import utcnow, as_chunks, setup_logging

from library import config

from library.utilities.context import VitalContext

setup_logging()


class VitalSuper(AutoShardedBot):
    def __init__(self):
        super().__init__(
            command_prefix=self.get_prefix,
            intents=Intents.all(),
            case_insensitive=False,
            strip_after_prefix=True,
            max_messages=1000,
            allowed_mentions=AllowedMentions(
                everyone=False,
                roles=False,
                users=True,
                replied_user=False,
            ),
            activity=Activity(
                type=ActivityType.competing,
                name=f":#",
            ),
            help_command=None,
            owner_ids=config.owner_ids,
            shard_count=config.shard_count,
            chunk_guilds_at_startup=True,
            heartbeat_timeout=120,
        )
        self.ready: bool = False
        self.uptime: datetime.datetime = utcnow()
        self.db: asyncpg.Pool
        self.run()

    def run(self):
        super().run(
            token=config.token,
            reconnect=True
        )

    async def on_ready(self) -> None:

        if not self.ready:
            self.ready = True
        else:
            return
        
        self.uptime
        await self.create_pool()
        await self.load_extension("jishaku")

        print("""
    ▄   ▄█    ▄▄▄▄▀ ██   █     
     █  ██ ▀▀▀ █    █ █  █     
█     █ ██     █    █▄▄█ █     
 █    █ ▐█    █     █  █ ███▄  
  █  █   ▐   ▀         █     ▀ 
   █▐                 █        
   ▐                 ▀         
""")
        print(f"Logged in as {self.user} ({self.user.id})")
        print(f"{self.shard_count:,} shards with {len(self.users):,} users and {len(self.guilds):,} guilds")

        for category in pathlib.Path(
            "cogs"
        ).iterdir():
            if category.is_dir() and (category / "__init__.py").is_file():
                module = ".".join(category.parts)
                try:
                    await self.load_extension(module)
                    print(f"Loaded: {module}")
                except Exception as e:
                    print(f"Failed to load {module}: {e}")

        for root, dirs, files in os.walk("."):
            for dir_name in dirs:
                if dir_name == '__pycache__':
                    full_path = os.path.join(root, dir_name)
                    shutil.rmtree(full_path)

    async def create_pool(self) -> None:

        def encode_json(value):
            return json.dumps(value)

        def decode_json(value):
            return json.loads(value)

        async def init(connection: asyncpg.Connection) -> None:
            await connection.set_type_codec(
                "jsonb",
                schema="pg_catalog",
                format="text",
                encoder=encode_json,
                decoder=decode_json,
            )

        self.db = await asyncpg.create_pool(
            user=str(config.Database.user),
            password=str(config.Database.password),
            database=str(config.Database.database),
            host=str(config.Database.host),
            port=int(config.Database.port)
        )
        with open("library/schema/tables.sql", "r") as f:
            await self.db.execute(f.read())

    async def get_prefix(self, message: Message) -> typing.Any:

        if not message.guild:
            return when_mentioned(self, message)

        prefix = await self.db.fetchval(
            """
            SELECT prefix 
            FROM config 
            WHERE guild_id = $1
            """,
            message.guild.id,
        ) or config.prefix

        if prefix == "disabled":
            return when_mentioned(self, message)

        return when_mentioned_or(prefix)(self, message)

    async def get_context(self, origin: Message, *, cls=None) -> Context:
        return await super().get_context(origin, cls=cls or VitalContext)
    
    def check_message(self, message: Message) -> bool:
        if not self.is_ready() or message.author.bot or not message.guild:
            return False

        return True

    def get_command(self, *args, **kwargs) -> typing.Optional[Command]:
        if command := super().get_command(*args, **kwargs):
            if (
                (cog := command.cog_name)
                and cog.lower() in ("jishaku", "developer")
                or command.hidden
            ):
                return None

        return command

    def walk_commands(self) -> typing.Union[Command | Group | typing.Any]:
        for command in super().walk_commands():
            if (
                (cog := command.cog_name)
                and cog.lower() in ("jishaku", "developer")
                or command.hidden
            ):
                continue

            yield command

    async def on_message_edit(self, before: Message, message: Message) -> None:
        if not self.check_message(message):
            return

        elif before.content == message.content or not message.content:
            return

        else:
            await self.process_commands(message)
