"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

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
from library.utilities.cache import VitalCache
from library import load_patches
from library.utilities.functions.permissions import has_permissions
from library.tools.network import ClientSession

setup_logging()
commands.has_permissions = has_permissions
os.environ['JISHAKU_NO_UNDERSCORE'] = 'True'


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
                name=f",help",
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
        self.node: Node
        self.cache: VitalCache = VitalCache(self)
        self.session: ClientSession
        self.voice_join_times = {}
        self.run()

    def run(self):
        """Start the bot and run it."""
        super().run(
            token=config.token,
            reconnect=True
        )

    async def on_ready(self) -> None:
        """Handles the on_ready event when the bot has successfully logged in."""
        if self.ready:
            return  # Skip if the bot is already ready

        self.ready = True
        self.session = ClientSession()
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

        # Load extensions from cogs folder
        for category in pathlib.Path("cogs").iterdir():
            if category.is_dir() and (category / "__init__.py").is_file():
                module = ".".join(category.parts)
                try:
                    await self.load_extension(module)
                    print(f"Loaded: {module}")
                except Exception as e:
                    print(f"Failed to load {module}: {e}")

        # Load backend configuration files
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
            commands.CheckFailure,
            commands.DisabledCommand,
            commands.UserInputError,
        )
        if isinstance(error, ignored_errors):
            return

        # Handle various error cases
        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send_help()

        elif isinstance(error, commands.MissingPermissions):
            missing_permissions = plural(error.missing_permissions, number=False)
            permissions_list = ", ".join([f"`{perm}`" for perm in error.missing_permissions])
            return await ctx.warn(f"You're missing {missing_permissions}: {permissions_list}")

        elif isinstance(error, commands.CommandOnCooldown):
            retry_after = error.retry_after
            return await ctx.send(
                embed=Embed(
                    colour=config.Color.cooldown,
                    description=f"{config.Emote.cooldown} Please wait **{retry_after:.2f} seconds** before using this command again"
                ),
                delete_after=int(retry_after),
            )

        elif isinstance(error, commands.BadArgument):
            return await ctx.warn(error)

        elif isinstance(error, commands.BadUnionArgument):
            if error.converters == (Member, User):
                return await ctx.warn("I was unable to find that **member** or the **ID** is invalid")
            elif error.converters == (discord.Guild, discord.Invite):
                return await ctx.warn("Invalid **invite code** given")
            else:
                return await ctx.warn(
                    f"Could not convert **{error.param.name}** into "
                    + human_join([f"`{converter.__name__}`" for converter in error.converters])
                )

        elif isinstance(error, commands.MemberNotFound):
            return await ctx.warn("I was unable to find that **member** or the **ID** is invalid")

        # Handle other error types
        elif isinstance(error, commands.UserNotFound):
            return await ctx.warn("I was unable to find that **user** or the **ID** is invalid")

        elif isinstance(error, commands.RoleNotFound):
            return await ctx.warn(f"I was unable to find a role with the name: **{error.argument}**")

        elif isinstance(error, commands.ChannelNotFound):
            return await ctx.warn(f"I was unable to find a channel with the name: **{error.argument}**")

        elif isinstance(error, commands.GuildNotFound):
            return await ctx.warn(f"I do not **share a server** with the ID `{error.argument}`" if error.argument.isdigit() else f"I do not **share a server** with the name `{error.argument}`")

        elif isinstance(error, commands.BadInviteArgument):
            return await ctx.warn("Invalid **invite code** given")

        elif isinstance(error, commands.CommandInvokeError):
            if isinstance(error.original, HTTPException):
                if error.original.code == 50035:
                    return await ctx.warn(f"**Invalid code**: {error.original}")
                elif error.original.code == 50013:
                    return await ctx.warn("I'm missing necessary **permissions**!")
                elif error.original.code == 60003:
                    return await ctx.warn(f"**{self.application.owner}** doesn't have **2FA** enabled!")
            elif isinstance(error.original, aiohttp.ClientConnectorError):
                return await ctx.warn("**API** no longer exists")
            elif isinstance(error.original, aiohttp.ClientResponseError):
                if error.original.status == 522:
                    return await ctx.warn("**Timed out** while requesting data - probably the API's fault")
                else:
                    return await ctx.warn(f"**API** returned a `{error.original.status}` - try again later")
            elif isinstance(error.original, aiohttp.ContentTypeError):
                return await ctx.warn("**API** returned an error for that request - try again later")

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