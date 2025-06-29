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
import logging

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

setup_logging()
commands.has_permissions = has_permissions
os.environ['JISHAKU_NO_UNDERSCORE'] = 'True'

class VitalSuper(AutoShardedBot):
    def __init__(self):
        super().__init__(
            command_prefix=self.get_prefix,
            intents=Intents(
                guilds=True,
                members=True,
                messages=True,
                message_content=True,
                presences=True,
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
                name=f"🔗 /late",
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

        # Rate limit tracking setup
        self.rate_limit_logger = logging.getLogger('rate_limits')
        handler = logging.FileHandler('rate_limits.log')
        handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
        self.rate_limit_logger.addHandler(handler)
        self.rate_limit_logger.setLevel(logging.INFO)

        self.rate_limit_stats = {
            'total_rate_limits': 0,
            'rate_limited_commands': {},
            'rate_limited_endpoints': {},
            'rate_limited_guilds': {}
        }

        self.run()

    def run(self):
        super().run(
            token=config.token,
            reconnect=True,
            root_logger=logging.Logger(name="vital")
        )

    async def on_ready(self) -> None:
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

    async def on_socket_response(self, msg):
        if msg.get('t') == 'RATE_LIMITED':
            self.rate_limit_logger.warning(
                f"WebSocket rate limit!\n"
                f"Data: {msg.get('d')}\n"
                f"Bot: {self.user.id}\n"
                f"Time: {datetime.datetime.now()}\n"
                "-" * 50
            )
            
            self.rate_limit_stats['total_rate_limits'] += 1

    async def on_http_request_failure(self, request_info):
        if request_info.response.status == 429:
            retry_after = request_info.response.headers.get('Retry-After', 0)
            route = request_info.route
            
            self.rate_limit_logger.warning(
                f"Rate limit hit!\n"
                f"Method: {request_info.method}\n"
                f"Route: {route}\n"
                f"Retry After: {retry_after}s\n"
                f"Headers: {dict(request_info.response.headers)}\n"
                f"Bot ID: {self.user.id}\n"
                f"Shard ID: {request_info.shard_id if hasattr(request_info, 'shard_id') else 'N/A'}\n"
                f"Time: {datetime.datetime.now()}\n"
                "-" * 50
            )

            self.rate_limit_stats['total_rate_limits'] += 1
            self.rate_limit_stats['rate_limited_endpoints'][str(route)] = \
                self.rate_limit_stats['rate_limited_endpoints'].get(str(route), 0) + 1

            try:
                if hasattr(config, 'SUPPORT_CHANNEL_ID'):
                    support_channel = self.get_channel(config.SUPPORT_CHANNEL_ID)
                    if support_channel:
                        await support_channel.send(
                            embed=Embed(
                                title="⚠️ Rate Limit Detected",
                                description=(
                                    f"**Method:** {request_info.method}\n"
                                    f"**Route:** {route}\n"
                                    f"**Retry After:** {retry_after}s\n"
                                    f"**Bot:** {self.user}\n"
                                    f"**Shard:** {request_info.shard_id if hasattr(request_info, 'shard_id') else 'N/A'}"
                                ),
                                color=Colour.red()
                            )
                        )
            except Exception as e:
                self.rate_limit_logger.error(f"Failed to send rate limit notification: {e}")

    async def get_prefix(self, message: Message) -> typing.Any:
        if not message.guild:
            return when_mentioned(self, message)

        if self.user.id == 1367261839477571794:
            prefix = ";"
            return when_mentioned_or(prefix)(self, message)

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
            except Exception as e:
                self.rate_limit_logger.error(f"Error fetching prefix: {e}")
                prefix = config.prefix
        else:
            prefix = config.prefix

        if prefix == "disabled":
            return when_mentioned(self, message)

        return when_mentioned_or(prefix)(self, message)

    async def get_context(self, origin: Message, *, cls=None) -> Context:
        return await super().get_context(origin, cls=cls or VitalContext)

    def check_message(self, message: Message) -> bool:
        return self.is_ready() and not message.author.bot and message.guild

    def get_command(self, *args, **kwargs) -> typing.Optional[Command]:
        command = super().get_command(*args, **kwargs)
        if command:
            cog = command.cog_name.lower() if command.cog_name else ''
            if cog in ("jishaku", "developer") or command.hidden:
                return None
        return command

    def walk_commands(self) -> typing.Union[Command | Group | typing.Any]:
        for command in super().walk_commands():
            cog = command.cog_name.lower() if command.cog_name else ''
            if cog in ("jishaku", "developer") or command.hidden:
                continue
            yield command

    async def on_message_edit(self, before: Message, message: Message) -> None:
        if not self.check_message(message) or before.content == message.content or not message.content:
            return
        await self.process_commands(message)

    async def on_command(self, ctx):
        """Log command execution with additional context"""
        command_name = ctx.command.qualified_name
        guild_id = ctx.guild.id if ctx.guild else None
        channel_id = ctx.channel.id
        
        log_data = {
            "command": command_name,
            "guild_id": guild_id,
            "channel_id": channel_id,
            "user_id": ctx.author.id,
            "timestamp": datetime.datetime.now().isoformat()
        }
        
        self.rate_limit_logger.info(
            f"Command executed: {command_name} | "
            f"Guild: {guild_id} | Channel: {channel_id} | "
            f"User: {ctx.author.id}"
        )

        # Track command usage for analytics
        try:
            await self.db.execute(
                """
                INSERT INTO command_usage (command_name, guild_id, user_id, timestamp)
                VALUES ($1, $2, $3, $4)
                """,
                command_name, guild_id, ctx.author.id, datetime.datetime.utcnow()
            )
        except Exception as e:
            self.rate_limit_logger.error(f"Failed to log command usage: {e}")

    async def on_command_error(self, ctx: Context, error: Exception) -> Message:
        ignored_errors = (
            commands.CommandNotFound,
            commands.NotOwner,
            commands.DisabledCommand,
            commands.UserInputError,
        )
        
        if isinstance(error, ignored_errors):
            return

        error = getattr(error, 'original', error)

        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send_help()

        elif isinstance(error, CustomMissingPermissions):
            permissions_list = ", ".join([f"`{perm}`" for perm in error.missing_permissions])
            return await ctx.warn(f"You're missing permissions: {permissions_list}")

        elif isinstance(error, commands.BadArgument):
            return await ctx.warn("Invalid argument provided!")

        elif isinstance(error, commands.MemberNotFound):
            return await ctx.warn("Could not find that member!")

        elif isinstance(error, commands.ChannelNotFound):
            return await ctx.warn("Could not find that channel!")

        elif isinstance(error, commands.RoleNotFound):
            return await ctx.warn("Could not find that role!")

        elif isinstance(error, commands.MaxConcurrencyReached):
            return await ctx.warn("This command is already running!")

        elif isinstance(error, commands.BotMissingPermissions):
            permissions = ", ".join([f"`{perm}`" for perm in error.missing_permissions])
            return await ctx.warn(f"I'm missing required permissions: {permissions}")

        elif isinstance(error, commands.NoPrivateMessage):
            return await ctx.warn("This command cannot be used in DMs!")

        elif isinstance(error, commands.NSFWChannelRequired):
            return await ctx.warn("This command can only be used in NSFW channels!")

        elif isinstance(error, commands.CheckFailure):
            return await ctx.warn("You don't have permission to use this command!")
        
        elif isinstance(error, commands.DisabledCommand):
            return await ctx.warn("This command is currently disabled.")

        elif isinstance(error, pomice.exceptions.TrackLoadError):
            return await ctx.warn("Failed to load the track. Please try again.")

        elif isinstance(error, commands.CommandInvokeError):
            if isinstance(error.original, HTTPException):
                if error.original.code == 429:
                    # Enhanced rate limit tracking
                    rate_limit_data = {
                        "command": ctx.command.qualified_name,
                        "guild_id": ctx.guild.id if ctx.guild else None,
                        "channel_id": ctx.channel.id,
                        "user_id": ctx.author.id,
                        "retry_after": getattr(error.original, 'retry_after', None),
                        "timestamp": datetime.datetime.utcnow().isoformat()
                    }
                    
                    await self.log_rate_limit("command", rate_limit_data)
                    
                    retry_after = error.original.retry_after if hasattr(error.original, 'retry_after') else None
                    message = "This command is currently rate limited."
                    if retry_after:
                        message += f" Please try again in {retry_after:.1f} seconds."
                    return await ctx.warn(message)

                elif error.original.code == 50013:
                    return await ctx.warn("I'm missing necessary **permissions**!")
                elif error.original.code == 50035:
                    return await ctx.warn(f"**Invalid code**: {error.original}")
                elif error.original.code == 60003:
                    return await ctx.warn(f"**{self.application.owner}** doesn't have **2FA** enabled!")

        # Enhanced error tracking
        error_code = tuuid()
        error_data = {
            "command": ctx.command.qualified_name,
            "error_code": error_code,
            "error_type": type(error).__name__,
            "error_message": str(error),
            "guild_id": ctx.guild.id if ctx.guild else None,
            "channel_id": ctx.channel.id,
            "user_id": ctx.author.id,
            "timestamp": datetime.datetime.utcnow()
        }

        try:
            await self.db.execute(
                """
                INSERT INTO traceback (
                    command, error_code, error_message, error_type,
                    guild_id, channel_id, user_id, timestamp
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                """,
                ctx.command.qualified_name, error_code, str(error),
                type(error).__name__, ctx.guild.id, ctx.channel.id,
                ctx.author.id, datetime.datetime.utcnow()
            )
        except Exception as e:
            self.rate_limit_logger.error(f"Failed to log error: {e}")

        print(f"Error {error_code}: {error}")
        return await ctx.warn(
            f"Error occurred while performing command **{ctx.command.qualified_name}**. "
            f"Use error code `{error_code}` to report to the developers in the "
            f"[support server]({config.support_server})"
        )
    
    async def process_commands(self, message: Message) -> None:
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

                cooldown_key = f"{user_id}:{command_name}"
                if not self.cooldown_message_sent.get(cooldown_key, False):
                    try:
                        await ctx.send(
                            embed=Embed(
                                colour=config.Color.cooldown,
                                description=f"{config.Emote.cooldown} Please wait **{retry_after:.1f}s** before using this command again"
                            ),
                            delete_after=min(retry_after, 5)
                        )
                        self.cooldown_message_sent[cooldown_key] = True
                        
                        async def clear_cooldown_message():
                            await asyncio.sleep(2.5)
                            self.cooldown_message_sent.pop(cooldown_key, None)
                        
                        asyncio.create_task(clear_cooldown_message())
                        
                    except (HTTPException, Forbidden) as e:
                        self.rate_limit_logger.error(f"Failed to send cooldown message: {e}")
                return

        # Update command cooldown
        if user_id not in self.command_cooldowns:
            self.command_cooldowns[user_id] = {}
        self.command_cooldowns[user_id][command_name] = now

        # Clean up old cooldowns periodically
        if random.random() < 0.01:  # 1% chance to clean up on each command
            self._cleanup_cooldowns()

        try:
            await self.invoke(ctx)
        except Exception as e:
            self.rate_limit_logger.error(f"Command invocation error: {e}")
            await self.on_command_error(ctx, e)

    def _cleanup_cooldowns(self):
        """Clean up expired cooldowns to prevent memory leaks"""
        now = datetime.datetime.utcnow()
        
        # Clean command cooldowns
        for user_id in list(self.command_cooldowns.keys()):
            for cmd in list(self.command_cooldowns[user_id].keys()):
                if (now - self.command_cooldowns[user_id][cmd]).total_seconds() > 5:
                    del self.command_cooldowns[user_id][cmd]
            if not self.command_cooldowns[user_id]:
                del self.command_cooldowns[user_id]

    async def get_rate_limit_stats(self):
        """Get current rate limit statistics"""
        return {
            'total_rate_limits': self.rate_limit_stats['total_rate_limits'],
            'most_rate_limited_commands': dict(sorted(
                self.rate_limit_stats['rate_limited_commands'].items(),
                key=lambda x: x[1],
                reverse=True
            )[:5]),
            'most_rate_limited_endpoints': dict(sorted(
                self.rate_limit_stats['rate_limited_endpoints'].items(),
                key=lambda x: x[1],
                reverse=True
            )[:5]),
            'most_rate_limited_guilds': dict(sorted(
                self.rate_limit_stats['rate_limited_guilds'].items(),
                key=lambda x: x[1],
                reverse=True
            )[:5])
        }

    async def on_guild_join(self, guild: discord.Guild):
        if not guild.chunked:
            await guild.chunk(cache=True)

    async def log_rate_limit(self, rate_limit_type: str, details: dict):
        """Centralized method for logging rate limits"""
        timestamp = datetime.datetime.now()
        log_entry = {
            'timestamp': timestamp.isoformat(),
            'type': rate_limit_type,
            'details': details,
            'bot_id': self.user.id
        }
        
        self.rate_limit_logger.warning(
            f"Rate Limit Detected\n"
            f"Type: {rate_limit_type}\n"
            f"Details: {json.dumps(details, indent=2)}\n"
            f"Time: {timestamp}\n"
            "-" * 50
        )

        # Update statistics
        self.rate_limit_stats['total_rate_limits'] += 1
        
        # Store rate limit data in database if needed
        try:
            await self.db.execute(
                """
                INSERT INTO rate_limits (
                    timestamp,
                    type,
                    details,
                    bot_id
                ) VALUES ($1, $2, $3, $4)
                """,
                timestamp,
                rate_limit_type,
                json.dumps(details),
                self.user.id
            )
        except Exception as e:
            self.rate_limit_logger.error(f"Failed to store rate limit data: {e}")

    async def clear_rate_limit_stats(self):
        """Clear rate limit statistics"""
        self.rate_limit_stats = {
            'total_rate_limits': 0,
            'rate_limited_commands': {},
            'rate_limited_endpoints': {},
            'rate_limited_guilds': {}
        }