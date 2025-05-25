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
import pomice

from discord import (
    Intents, Embed, Colour, HTTPException, NotFound, Forbidden, Activity,
    ActivityType, AllowedMentions, TextChannel, VoiceChannel, CategoryChannel,
    Member, User, Guild, Role, Message, Emoji, Sticker, Thread, Attachment, Reaction, Interaction
)
from discord.ext import commands
from discord.ext.commands import AutoShardedBot, Context, Command, Group, when_mentioned, when_mentioned_or
from discord.utils import utcnow, as_chunks, setup_logging
from pomice import Node

from library import config
from library.utilities.context import VitalContext
from library.tools import plural, human_join, tuuid
from library.utilities.cache import Redis, redis_client
from library import load_patches
from library.utilities.functions.permissions import has_permissions, CustomMissingPermissions
from library.tools.network import ClientSession

import logging

setup_logging()
commands.has_permissions = has_permissions
os.environ['JISHAKU_NO_UNDERSCORE'] = 'True'

class VitalSuper(AutoShardedBot):
    def __init__(self):
        super().__init__(
            command_prefix=self.get_prefix,  # Use a wrapper for get_prefix
            intents=Intents(
                guilds=True,
                members=True,
                messages=True,
                message_content=True,
                presences=False,
                bans=True,
                emojis_and_stickers=True,
                reactions=True,
                voice_states=True,
            ),
            case_insensitive=True,
            strip_after_prefix=True,
            max_messages=1000,
            command_attrs=dict(hidden=True),
            allowed_mentions=AllowedMentions(
                everyone=False,
                roles=False,
                users=True,
                replied_user=False,
            ),
            activity=Activity(
                type=ActivityType.competing,
                name=f"🔗 /vitalbot",
            ),
            help_command=None,
            owner_ids=config.owner_ids,
            shard_count=1,
        )
        self.ready: bool = False
        self.uptime: datetime.datetime = utcnow()
        self.db: typing.Optional[asyncpg.Pool] = None
        self.node: Node
        self.cache: Redis = redis_client
        self.session: ClientSession
        self.support_server: str = config.support_server
        self.annoying_users: list = config.annoying_users
        self.admins: list = config.admin_ids
        self.voice_join_times = {}
        self.command_cooldowns = {}
        self.cooldown_message_sent = {}

        self.run()

    def run(self):
        """Start the bot and run it."""
        super().run(
            token=config.v2,
            reconnect=True,
            root_logger=logging.Logger(name="vital")
        )

# MOEW
    async def on_ready(self) -> None:
        """Handles the on_ready event when the bot has successfully logged in."""
        if self.ready:
            return

        self.ready = True
        self.session = ClientSession()
        await self.create_pool()
        await self.load_extension("jishaku")
        for guild in self.guilds:
            if not guild.chunked:
                await guild.chunk()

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

        for category in pathlib.Path("cogs").iterdir():
            if category.is_dir() and (category / "__init__.py").is_file():
                module = ".".join(category.parts)
                try:
                    await self.load_extension(module)
                    print(f"Loaded: {module}")
                except Exception as e:
                    print(f"Failed to load {module}: {e}")

        load_patches()

    async def create_pool(self) -> None:
        """Creates a database connection pool for asyncpg."""
        def encode_json(value):
            """Encodes Python objects to JSON."""
            return json.dumps(value)

        def decode_json(value):
            """Decodes JSON to Python objects."""
            return json.loads(value)

        async def init(connection: asyncpg.Connection) -> None:
            """Initializes the connection with custom JSON type codec."""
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

        # Initialize database tables
        with open("library/schema/tables.sql", "r") as f:
            await self.db.execute(f.read())


    async def get_prefix(self, message: Message) -> typing.Any:
        """Gets the prefix for commands in a guild."""
        if not message.guild:
            return when_mentioned(self, message)

        if self.user.id == 1367261839477571794:
            prefix = ";"
            return when_mentioned_or(prefix)(self, message)

        # Check if the database connection is available
        if self.db:
            try:
                prefix = await self.db.fetchval(
                    """
                    SELECT prefix
                    FROM config
                    WHERE guild_id = $1
                    """,
                    message.guild.id,
                ) or config.prefix
            except Exception as e:  # Catch any database errors
                print(f"Error fetching prefix: {e}")
                prefix = config.prefix # Fallback to default prefix
        else:
            prefix = config.prefix  # Fallback to default prefix

        if prefix == "disabled":
            return when_mentioned(self, message)

        return when_mentioned_or(prefix)(self, message)

    async def get_context(self, origin: Message, *, cls=None) -> Context:
        """Overrides get_context to return a custom context."""
        return await super().get_context(origin, cls=cls or VitalContext)

    def check_message(self, message: Message) -> bool:
        """Checks if the message is valid for processing."""
        return self.is_ready() and not message.author.bot and message.guild

    def get_command(self, *args, **kwargs) -> typing.Optional[Command]:
        """Override to exclude certain commands like jishaku and developer commands."""
        command = super().get_command(*args, **kwargs)
        if command:
            cog = command.cog_name.lower() if command.cog_name else ''
            if cog in ("jishaku", "developer") or command.hidden:
                return None
        return command

    def walk_commands(self) -> typing.Union[Command | Group | typing.Any]:
        """Overrides walk_commands to filter out certain cogs."""
        for command in super().walk_commands():
            cog = command.cog_name.lower() if command.cog_name else ''
            if cog in ("jishaku", "developer") or command.hidden:
                continue
            yield command

    async def on_message_edit(self, before: Message, message: Message) -> None:
        """Handles message edits and processes commands."""
        if not self.check_message(message) or before.content == message.content or not message.content:
            return
        await self.process_commands(message)

    async def on_command_error(self, ctx: Context, error: Exception) -> Message:
        """Handles errors during command execution."""
        ignored_errors = (
            commands.CommandNotFound,
            commands.NotOwner,
            commands.DisabledCommand,
            commands.UserInputError,
        )
        if isinstance(error, ignored_errors):
            return

        # Get the original error if it's wrapped
        error = getattr(error, 'original', error)

        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send_help()

        elif isinstance(error, CustomMissingPermissions):
            permissions_list = ", ".join([f"`{perm}`" for perm in error.missing_permissions])
            return await ctx.warn(f"You're missing permissions: {permissions_list}")

        elif isinstance(error, commands.CommandInvokeError):
            if isinstance(error.original, HTTPException):
                if error.original.code == 50035:
                    return await ctx.warn(f"**Invalid code**: {error.original}")
                elif error.original.code == 50013:
                    return await ctx.warn("I'm missing necessary **permissions**!")
                elif error.original.code == 60003:
                    return await ctx.warn(f"**{self.application.owner}** doesn't have **2FA** enabled!")
            # ... rest of your CommandInvokeError handlers ...

        # Handle uncaught errors
        if "*" in str(error) or "`" in str(error):
            return await ctx.warn(str(error))
        else:
            error_code = tuuid()
            await self.db.execute(
                """
                INSERT INTO traceback (
                    command,
                    error_code,
                    error_message,
                    guild_id,
                    channel_id,
                    user_id
                ) VALUES ($1, $2, $3, $4, $5, $6)
                """,
                ctx.command.qualified_name,
                error_code,
                str(error),
                ctx.guild.id,
                ctx.channel.id,
                ctx.author.id,
            )
            print(error)
            return await ctx.warn(
                f"Error occurred while performing command **{ctx.command.qualified_name}**. Use this error code `{error_code}` to report to the"
                f" developers in the [support server]({config.support_server})"
            )
        
    async def on_guild_join(self, guild: discord.Guild):
        if not guild.chunked:
            await guild.chunk(cache=True)

    async def process_commands(self, message: Message) -> None:
        """Processes commands after checking for cooldowns."""
        ctx = await self.get_context(message)

        if ctx.command is None:
            return

        # Check for command cooldown
        user_id = message.author.id
        command_name = ctx.command.qualified_name
        now = datetime.datetime.utcnow()

        if user_id in self.command_cooldowns and command_name in self.command_cooldowns[user_id]:
            last_used = self.command_cooldowns[user_id][command_name]
            time_elapsed = (now - last_used).total_seconds()

            if time_elapsed < 2.5:
                retry_after = 2.5 - time_elapsed

                # Check if a cooldown message has already been sent for this command
                if user_id in self.cooldown_message_sent and command_name in self.cooldown_message_sent[user_id] and self.cooldown_message_sent[user_id][command_name]:
                    return  # Don't send the message again

                # Send the cooldown message
                print(
                    f"Ratelimited for {retry_after:.2f} seconds. User: {ctx.author.name} ({ctx.author.id})"
                )
                await ctx.send(
                    embed=Embed(
                        colour=config.Color.cooldown,
                        description=f"{config.Emote.cooldown} Please wait **{retry_after:.2f} seconds** before using this command again"
                    ),
                    delete_after=int(retry_after),
                )

                # Mark that a cooldown message has been sent for this command
                if user_id not in self.cooldown_message_sent:
                    self.cooldown_message_sent[user_id] = {}
                self.cooldown_message_sent[user_id][command_name] = True
                return

        # Update command cooldown and reset message sent flag
        if user_id not in self.command_cooldowns:
            self.command_cooldowns[user_id] = {}
        self.command_cooldowns[user_id][command_name] = now

        # Reset the cooldown message sent flag
        if user_id in self.cooldown_message_sent and command_name in self.cooldown_message_sent[user_id]:
            self.cooldown_message_sent[user_id][command_name] = False

        await self.invoke(ctx)
