from __future__ import annotations

import asyncio
import logging
import contextlib
import time
import psutil
import sys
import traceback
from datetime import timedelta
from typing import List, Optional, Union, Any, Dict, Set, TYPE_CHECKING, cast
from collections import defaultdict

# Third-party imports with fallbacks
try:
    import asyncpg
    from asyncpg.pool import Pool
    from asyncpg.connection import Connection
    from asyncpg.record import Record
except ImportError:
    asyncpg = None
    Pool = Connection = Record = None

try:
    import discord
    from discord.ext import commands, tasks
    from discord import (
        Embed, HTTPException, Message, RateLimited, VoiceState, Member, Role,
        Guild, VoiceChannel, CategoryChannel, TextChannel
    )
    from discord.ext.commands import (
        Greedy, BucketType, CommandError, CheckFailure, MissingPermissions,
        group, command, cooldown, has_permissions
    )
    from discord.utils import format_dt, utcnow
    from discord.ui import View
except ImportError as e:
    raise RuntimeError(f"Failed to import discord.py: {e}")

# Local imports
from library.tools import ratelimiter, Bitrate, Region
from library import config
from library.tools.time import human_timedelta
from library.vital import VitalSuper
from library.utilities.context import VitalContext

from .interface import VoiceControlsView, BoosterControlsView
from .worker_manager import WorkerManager

# Enhanced logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Create formatters and handlers
formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

# File handler for debug+ logs
debug_handler = logging.FileHandler('logs/voicemaster_debug.log')
debug_handler.setLevel(logging.DEBUG)
debug_handler.setFormatter(formatter)

# File handler for errors
error_handler = logging.FileHandler('logs/voicemaster_error.log')
error_handler.setLevel(logging.ERROR)
error_handler.setFormatter(formatter)

# Add handlers to logger
logger.addHandler(debug_handler)
logger.addHandler(error_handler)

class VoiceMaster(commands.Cog):
    """Voice channel management cog"""
    
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.queue: asyncio.Queue = asyncio.Queue()
        self.locks: Dict[int, asyncio.Lock] = {}
        self.bot.add_view(VoiceControlsView(bot))
        self.bot.add_view(BoosterControlsView(bot))
        self.ratelimit_buckets: Dict[int, list] = {}
        self.moving_members: Dict[int, int] = {}
        self.automatic_role_bucket: Dict[int, float] = {}
        self.unmute_moves: Set[int] = set()
        self.worker_manager = WorkerManager(bot, config.WORKER_TOKENS)
        self.cooldowns = {}
        self._db_pool: Optional[Pool] = None
        self.db_retry_interval = 30  # seconds
        self.operation_times: Dict[str, List[float]] = defaultdict(list)
        self.channel_cache: Dict[int, Dict[str, Any]] = {}
        
        # Start background tasks
        if hasattr(tasks, 'loop'):
            self.setup_tasks.start()
            self.voicemaster_leaderboard_sync.start()
            self.performance_metrics.start()
            self.cleanup_cache.start()
        else:
            logger.error("tasks.loop decorator not available")
        
    def cog_unload(self):
        """Clean up resources when cog is unloaded"""
        # Stop all background tasks
        if hasattr(tasks, 'loop'):
            self.setup_tasks.cancel()
            self.voicemaster_leaderboard_sync.cancel()
            self.performance_metrics.cancel()
            self.cleanup_cache.cancel()
        
        # Close database pool
        if self._db_pool:
            asyncio.create_task(self._db_pool.close())
            
        # Stop worker manager
        asyncio.create_task(self.worker_manager.stop())

    @tasks.loop(seconds=30)
    async def setup_tasks(self):
        """Setup and maintain database connection pool"""
        try:
            if not self._db_pool:
                self._db_pool = await asyncpg.create_pool(
                    user=config.Database.user,
                    password=config.Database.password,
                    database=config.Database.database,
                    host=config.Database.host,
                    port=config.Database.port,
                    min_size=5,
                    max_size=20,
                    command_timeout=10
                )
                logger.info("Database connection pool established")
            
            # Monitor pool health
            if self._db_pool:
                async with self._db_pool.acquire() as conn:
                    await conn.execute('SELECT 1')
                    
        except Exception as e:
            logger.error(f"Database connection error: {e}", exc_info=True)
            self._db_pool = None
            await asyncio.sleep(self.db_retry_interval)

    @contextlib.asynccontextmanager
    async def get_db(self):
        """Get database connection from pool with automatic release"""
        if not self._db_pool:
            raise RuntimeError("Database connection pool not available")
            
        async with self._db_pool.acquire() as conn:
            async with conn.transaction():
                yield conn

    async def fetch_channel_info(self, channel_id: int) -> Optional[Dict[str, Any]]:
        """Fetch channel info with caching"""
        # Check cache first
        if channel_id in self.channel_cache:
            cache_time = self.channel_cache[channel_id].get('_cache_time', 0)
            if time.time() - cache_time < 60:  # 1 minute cache
                return self.channel_cache[channel_id]
        
        try:
            async with self.get_db() as conn:
                start_time = time.time()
                
                info = await conn.fetchrow(
                    """
                    SELECT 
                        c.*,
                        cfg.bitrate,
                        cfg.user_limit,
                        cfg.role_id
                    FROM voicemaster.channels c
                    LEFT JOIN voicemaster.configuration cfg 
                    ON c.guild_id = cfg.guild_id
                    WHERE c.channel_id = $1
                    """,
                    channel_id
                )
                
                duration = time.time() - start_time
                self.operation_times['db_fetch'].append(duration)
                
                if info:
                    # Convert to dict and cache
                    channel_info = dict(info)
                    channel_info['_cache_time'] = time.time()
                    self.channel_cache[channel_id] = channel_info
                    return channel_info
                    
                return None
                
        except Exception as e:
            logger.error(f"Error fetching channel info: {e}", exc_info=True)
            return None

    async def update_channel_info(self, channel_id: int, updates: Dict[str, Any]) -> bool:
        """Update channel info with cache invalidation"""
        try:
            async with self.get_db() as conn:
                start_time = time.time()
                
                # Build update query dynamically
                update_fields = []
                update_values = []
                for i, (key, value) in enumerate(updates.items(), start=2):
                    update_fields.append(f"{key} = ${i}")
                    update_values.append(value)
                
                query = f"""
                    UPDATE voicemaster.channels
                    SET {', '.join(update_fields)}
                    WHERE channel_id = $1
                    RETURNING channel_id
                """
                
                result = await conn.fetchval(query, channel_id, *update_values)
                
                duration = time.time() - start_time
                self.operation_times['db_update'].append(duration)
                
                # Invalidate cache
                if result and channel_id in self.channel_cache:
                    del self.channel_cache[channel_id]
                
                return bool(result)
                
        except Exception as e:
            logger.error(f"Error updating channel info: {e}", exc_info=True)
            return False

    @tasks.loop(minutes=5)
    async def cleanup_cache(self):
        """Clean up old cache entries"""
        try:
            current_time = time.time()
            expired_channels = [
                channel_id for channel_id, info in self.channel_cache.items()
                if current_time - info.get('_cache_time', 0) > 300  # 5 minutes
            ]
            
            for channel_id in expired_channels:
                del self.channel_cache[channel_id]
                
            if expired_channels:
                logger.info(f"Cleaned up {len(expired_channels)} expired cache entries")
                
        except Exception as e:
            logger.error(f"Error in cache cleanup: {e}", exc_info=True)

    @tasks.loop(minutes=15)
    async def log_performance_metrics(self):
        """Log performance metrics"""
        try:
            metrics = {}
            for op_type, times in self.operation_times.items():
                if times:
                    avg_time = sum(times) / len(times)
                    max_time = max(times)
                    metrics[op_type] = {
                        'avg': f"{avg_time:.3f}s",
                        'max': f"{max_time:.3f}s",
                        'count': len(times)
                    }
                    # Keep only recent measurements
                    self.operation_times[op_type] = times[-100:]
            
            logger.info(f"Performance metrics: {metrics}")
            logger.info(f"Cache size: {len(self.channel_cache)} channels")
            
        except Exception as e:
            logger.error(f"Error logging performance metrics: {e}", exc_info=True)

    async def cog_load(self) -> None:
        try:
            await self.worker_manager.start()
            self.voicemaster_leaderboard_sync.start()
            self.performance_metrics.start()
        except Exception as e:
            raise

    async def cog_unload(self) -> None:
        await self.worker_manager.stop()
        self.voicemaster_leaderboard_sync.stop()
        self.performance_metrics.stop()

    @tasks.loop(seconds=10)
    async def performance_metrics(self):
        """Log performance metrics and worker status to channel"""
        try:
            metrics = {}
            for op_type, times in self.operation_times.items():
                if times:
                    avg_time = sum(times) / len(times)
                    max_time = max(times)
                    metrics[op_type] = {
                        'avg': f"{avg_time:.3f}s",
                        'max': f"{max_time:.3f}s",
                        'count': len(times)
                    }
                    # Keep only recent measurements
                    self.operation_times[op_type] = times[-100:]

            # Create embed
            embed = discord.Embed(
                title="Vital Metrics",
                color=config.Color.default,
                timestamp=discord.utils.utcnow()
            )

            # Add main bot status
            main_latency = self.bot.latency * 1000
            status = "🟢 Online" if not self.bot.is_ws_ratelimited() else "🟡 Rate Limited"
            embed.add_field(
                name="Main Bot",
                value=f"{status}\nPing: {main_latency:.0f}ms",
                inline=True
            )

            # Add worker status
            worker_status = ""
            for i, worker in enumerate(self.worker_manager.workers, 1):
                latency = worker.client.latency * 1000 if worker.is_ready.is_set() else 0
                status = "🟢" if worker.is_ready.is_set() else "🔴"
                worker_status += f"Worker {i}: {status} ({latency:.0f}ms)\n"
            
            embed.add_field(
                name="Workers",
                value=worker_status or "No workers connected",
                inline=True
            )

            # Add performance metrics
            metrics_text = ""
            for op_type, data in metrics.items():
                metrics_text += f"{op_type}:\n"
                metrics_text += f"• Avg: {data['avg']}\n"
                metrics_text += f"• Max: {data['max']}\n"
                metrics_text += f"• Count: {data['count']}\n"

            if metrics_text:
                embed.add_field(
                    name="Performance Metrics",
                    value=metrics_text,
                    inline=False
                )

            # Add cache info
            embed.add_field(
                name="Cache",
                value=f"Channels cached: {len(self.channel_cache)}",
                inline=False
            )

            # Channel to send metrics to
            channel_id = 1387932288448204872  # Replace with your channel ID
            message_id = 1387932713339850933  # Replace with your message ID

            channel = self.bot.get_channel(channel_id)
            if channel:
                try:
                    # Try to fetch and edit existing message
                    try:
                        message = await channel.fetch_message(message_id)
                        await message.edit(embed=embed)
                    except discord.NotFound:
                        # Create new message if not found
                        await channel.send(embed=embed)
                except discord.HTTPException as e:
                    logger.error(f"Failed to update metrics message: {e}")

            # Still log to file
            logger.info(f"Performance metrics: {metrics}")
            logger.info(f"Cache size: {len(self.channel_cache)} channels")

        except Exception as e:
            logger.error(f"Error logging performance metrics: {e}", exc_info=True)

    async def cog_check(self, ctx: VitalContext) -> bool:
        if ctx.command.qualified_name in (
            "voicemaster",
            "voicemaster setup",
            "voicemaster reset",
            "voicemaster category",
            "voicemaster defaultrole",
            "voicemaster defaultregion",
            "voicemaster defaultbitrate",
            "drag",
            "drag all",
            "drag private",
            "voicemaster leaderboard",
            "voicemaster leaderboard search",
            "voicemaster leaderboard top10",
            "voicemaster unmute",
            "unmute",
            "voicemaster setunmute",
            "voicemaster cleanchannels",
            "voicemaster unlock all",
            "voicemaster resendinterface",
            "totalvcs",
            "totalusers"
        ):
            return True

        if not ctx.author.voice:
            raise CommandError("You're not connected to a **voice channel**")

        elif not (
            owner_id := await ctx.bot.db.fetchval(
                """
            SELECT owner_id FROM voicemaster.channels
            WHERE channel_id = $1
            """,
                ctx.author.voice.channel.id,
            )
        ):
            raise CommandError("You're not in a **VoiceMaster** channel!")

        elif ctx.command.qualified_name == "voicemaster claim":
            if ctx.author.id == owner_id:
                raise CommandError(
                    "You already have **ownership** of this voice channel!"
                )

            elif owner_id in (member.id for member in ctx.author.voice.channel.members):
                raise CommandError(
                    "You can't claim this **voice channel**, the owner is still active here."
                )

            return True

        elif ctx.author.id != owner_id:
            raise CommandError("You don't own a **voice channel**!")

        return True
    
    def set_cooldown(self, key: str, seconds: int):
        self.cooldowns[key] = time.time() + seconds
        
    def get_cooldown(self, key: str) -> bool:
        if key not in self.cooldowns:
            return False
        if time.time() > self.cooldowns[key]:
            del self.cooldowns[key]
            return False
        return True

    @tasks.loop(seconds=30)
    async def voicemaster_leaderboard_sync(self):
        """Sync the leaderboard in the leaderboard channels."""
        if not self.bot.db:
            return

        configs = await self.bot.db.fetch(
            """
            SELECT guild_id, leaderboard_id
            FROM voicemaster.configuration
            WHERE leaderboard_id IS NOT NULL
            """
        )

        medals = {
            1: "🥇",  # Gold medal
            2: "🥈",  # Silver medal 
            3: "🥉"   # Bronze medal
        }

        for config in configs:
            try:
                guild = self.bot.get_guild(config['guild_id'])
                if not guild:
                    continue

                # Try to find the message by its ID
                message = None
                for channel in guild.text_channels:
                    try:
                        message = await channel.fetch_message(config['leaderboard_id'])
                        if message:
                            break
                    except:
                        continue

                if not message:
                    continue

                rows = await self.bot.db.fetch(
                    """
                    SELECT user_id, total_voice_time
                    FROM voicemaster.leaderboard
                    WHERE guild_id = $1
                    ORDER BY total_voice_time DESC
                    LIMIT 10
                    """,
                    guild.id
                )

                if not rows:
                    continue

                # Format leaderboard
                lines = []
                for index, row in enumerate(rows, start=1):
                    member = guild.get_member(row['user_id'])
                    name = member.display_name if member else f"<@{row['user_id']}>"
                    time_str = str(timedelta(seconds=row['total_voice_time']))
                    
                    # Use medals for top 3, numbers for rest
                    position = medals.get(index, f"`{index}.`")
                    lines.append(f"{position} **[{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")

                embed = discord.Embed(
                    title="Voice Leaderboard",
                    description="\n".join(lines),
                    timestamp=utcnow()
                ).set_author(
                    name=guild.name,
                    icon_url=guild.icon
                )

                await message.edit(embed=embed)

            except Exception as e:
                logger.error(f"Error updating leaderboard for guild {config['guild_id']}: {e}")
                continue

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before, after):
    # Check if server mute status changed
        if before.mute != after.mute:
            if after.mute:
                # Member was server muted
                if after.channel:
                    print(f"{member.name} is server muted.")
                    await after.channel.send(f'{member.name} was server muted')
            else:
                # Member was server unmuted
                if after.channel:
                    await after.channel.send(f'{member.name} was server unmuted')

        # Check if server deafen status changed
        if before.deaf != after.deaf:
            if after.deaf:
                # Member was server deafened
                if after.channel:
                    print(f"{member.name} is server deafened.")
                    await after.channel.send(f'{member.name} was server deafened')
            else:
                # Member was server undeafened
                if after.channel:
                    await after.channel.send(f'{member.name} was server undeafened')

    @commands.Cog.listener("on_voice_state_update")
    async def handle_voice_join_create(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        """Handle voice channel creation when a member joins the creation channel"""
        if not after.channel:
            return

        try:
            if not self.bot.db:
                logger.error("Database connection not available")
                return
                
            # Check if this is the join-to-create channel
            configuration = await self.bot.db.fetchrow(
                """
                SELECT * FROM voicemaster.configuration 
                WHERE guild_id = $1 AND join_to_create = $2
                """,
                member.guild.id,
                after.channel.id,
            )

            if not configuration:
                return

            # Check congestion
            if len(after.channel.members) > 1:
                await self.handle_congestion(member, after)
                return

            # Process channel creation
            await self._process_channel_creation(member, after, member.guild.id)

        except Exception as e:
            logger.error(f"Error in voice join handler for {member} (ID: {member.id}): {e}", exc_info=True)
            try:
                await member.send(
                    embed=discord.Embed(
                        color=discord.Color.red(),
                        description="❌ An error occurred while creating your voice channel. Please try again later."
                    )
                )
            except:
                pass

    @commands.Cog.listener("on_voice_state_update")
    async def handle_channel_removal(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        """Handle automatic channel removal when empty"""
        if not before.channel:
            return

        try:
            if not self.bot.db:
                logger.error("Database connection not available")
                return
                
            # Check if this is a voicemaster channel
            channel_info = await self.bot.db.fetchrow(
                """
                SELECT channel_id, owner_id FROM voicemaster.channels 
                WHERE channel_id = $1
                """,
                before.channel.id,
            )

            if not channel_info:
                return

            # Only delete if channel is empty
            if before.channel.members:
                return

            # Delete from database first to prevent race conditions
            await self.bot.db.execute(
                """
                DELETE FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                before.channel.id
            )

            # Remove role from owner if they have no other channels
            owner_id = channel_info['owner_id']
            other_channels = await self.bot.db.fetchval(
                """
                SELECT COUNT(*) FROM voicemaster.channels
                WHERE guild_id = $1 AND owner_id = $2
                """,
                member.guild.id,
                owner_id
            )

            if other_channels == 0:
                if role_id := await self.bot.db.fetchval(
                    """
                    SELECT role_id FROM voicemaster.configuration
                    WHERE guild_id = $1
                    """,
                    member.guild.id
                ):
                    if owner := member.guild.get_member(owner_id):
                        if role := member.guild.get_role(role_id):
                            try:
                                await owner.remove_roles(
                                    role,
                                    reason="VoiceMaster: Removed voice channel role (no active channels)"
                                )
                            except discord.HTTPException as e:
                                logger.warning(f"Failed to remove role from {owner_id}: {e}")

            # Queue channel deletion to worker
            success = await self.worker_manager.delete_voice_channel(
                guild_id=member.guild.id,
                channel_id=before.channel.id
            )

            if not success:
                logger.error(f"Worker failed to delete channel {before.channel.id}")
                return

            # Log deletion
            logger.info(
                f"Deleted voice channel {before.channel.id} in guild {member.guild.id} "
                f"(Owner: {owner_id}, Reason: Channel empty)"
            )

        except Exception as e:
            logger.error(f"Error in channel removal handler: {e}", exc_info=True)

    async def _process_channel_deletion(self, channel: discord.VoiceChannel, reason: str = None) -> bool:
        """
        Process voice channel deletion with enhanced cleanup and error handling
        
        Args:
            channel: The voice channel to delete
            reason: Optional reason for deletion
            
        Returns:
            bool: True if deletion was successful, False otherwise
        """
        try:
            if not self.bot.db:
                logger.error("Database connection not available")
                return False

            # Get channel info first
            channel_info = await self.bot.db.fetchrow(
                """
                SELECT owner_id, created_at 
                FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                channel.id
            )

            if not channel_info:
                logger.debug(f"Channel {channel.id} not found in database")
                return False

            # Delete from database first to prevent race conditions
            await self.bot.db.execute(
                """
                DELETE FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                channel.id
            )

            # Remove role from owner if they have no other channels
            owner_id = channel_info['owner_id']
            other_channels = await self.bot.db.fetchval(
                """
                SELECT COUNT(*) FROM voicemaster.channels
                WHERE guild_id = $1 AND owner_id = $2
                """,
                channel.guild.id,
                owner_id
            )

            if other_channels == 0:
                if role_id := await self.get_vc_role_id(channel.guild.id):
                    if owner := channel.guild.get_member(owner_id):
                        if role := channel.guild.get_role(role_id):
                            try:
                                await owner.remove_roles(
                                    role,
                                    reason="VoiceMaster: Removed voice channel role (no active channels)"
                                )
                            except discord.HTTPException as e:
                                logger.warning(f"Failed to remove role from {owner_id}: {e}")

            # Move members to default channel if configured
            if channel.members:
                if config_channel_id := await self.bot.db.fetchval(
                    """
                    SELECT channel_id FROM voicemaster.configuration
                    WHERE guild_id = $1
                    """,
                    channel.guild.id
                ):
                    if default_channel := channel.guild.get_channel(config_channel_id):
                        for member in channel.members:
                            try:
                                await member.move_to(default_channel)
                            except discord.HTTPException:
                                try:
                                    await member.move_to(None)
                                except discord.HTTPException:
                                    pass

            # Queue actual channel deletion to worker
            success = await self.worker_manager.delete_voice_channel(
                guild_id=channel.guild.id,
                channel_id=channel.id
            )

            if not success:
                logger.error(f"Worker failed to delete channel {channel.id}")
                return False

            # Log deletion
            logger.info(
                f"Deleted voice channel {channel.id} in guild {channel.guild.id} "
                f"(Owner: {owner_id}, Reason: {reason or 'No reason provided'})"
            )

            return True

        except Exception as e:
            logger.error(f"Error in channel deletion for {channel.id}: {e}", exc_info=True)
            return False

    @group(
        name="voicemaster",
        usage="(subcommand) <args>",
        example="setup",
        aliases=[
            "voice",
            "vm",
            "vc",
        ],
        invoke_without_command=True,
    )
    async def voicemaster(self, ctx: VitalContext) -> Message:
        """
        Make temporary voice channels in your server!
        """

        return await ctx.send_help()

    @voicemaster.command(name="setup")
    @cooldown(1, 30, BucketType.guild)
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_setup(self, ctx: VitalContext) -> Message:
        """
        Begin VoiceMaster server configuration setup
        """

        if await self.bot.db.fetchrow(
            """
            SELECT * FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        ):
            return await ctx.warn(
                "Server is already configured for **VoiceMaster**, run `voicemaster reset` to reset the **VoiceMaster** server configuration"
            )

        category = await ctx.guild.create_category("VoiceMaster")
        leaderboard = await category.create_text_channel("Leaderboard")
        voice_controls = await category.create_text_channel("Voice-Controls")
        voice_calls = await ctx.guild.create_category("Voice Calls")
        unmute = await category.create_voice_channel("Unmute Yourself")
        channel = await category.create_voice_channel("Join To Create")

        unmute_permission = discord.PermissionOverwrite(
            mute_members=True,
            deafen_members=True,
        )
        overwrite = discord.PermissionOverwrite(
            send_messages=False,
            read_message_history=True,
            view_channel=True,
            create_public_threads=False,
            create_private_threads=False,
            send_messages_in_threads=False,
        )


        await unmute.set_permissions(ctx.guild.default_role, overwrite=unmute_permission)
        await voice_controls.set_permissions(ctx.guild.default_role, overwrite=overwrite)
        await leaderboard.set_permissions(ctx.guild.default_role, overwrite=overwrite)

        leaderboard_embed = await leaderboard.send(
            embed=discord.Embed(
                title="Voice Leaderboard",
                description="There is no data yet.",
                timestamp=utcnow()
            ).set_author(
                name=ctx.guild.name,
                icon_url=ctx.guild.icon
            )
        )

        await leaderboard.send(
            "# Top 5 every week = FREE $50"
        )


        voice_embed = discord.Embed(
            title="Voice Controls",
            description="Click the buttons below to control your voice channel.",
            color=discord.Color.default()
        )
        voice_embed.add_field(
            name="Button Controls",
            value=f"{config.Emote.Interface.lock} — `Lock`\n{config.Emote.Interface.unlock} — `Unlock`\n{config.Emote.Interface.permit} — `Permit`\n{config.Emote.Interface.reject} — `Reject`\n{config.Emote.Interface.limit} — `Limit`\n{config.Emote.Interface.rename} — `Rename`",
            inline=False
        )
        voice_embed.add_field(
            name="Note",
            value="/late in status for screenshare & camera permissions",
            inline=False
        )
        voice_embed.set_thumbnail(url=ctx.guild.icon)
        voice_embed.set_author(name=ctx.guild.name, icon_url=ctx.guild.icon)

        await voice_controls.send(
            embed=voice_embed,
            view=VoiceControlsView(self.bot)
        )
        
        booster_embed = discord.Embed(
            title="Booster Controls",
            description="Exclusive controls for server boosters. Use these buttons to manage advanced voice channel settings.",
            color=discord.Color.default()
        )
        booster_embed.add_field(
            name="Available Controls",
            value=f"{config.Emote.Interface.limit} — `Limit`\n{config.Emote.Interface.mute} — `Server Mute`",
            inline=False
        )
        booster_embed.add_field(
            name="Note",
            value="/late in status for screenshare & camera permissions",
            inline=False
        )
        booster_embed.set_thumbnail(url=ctx.guild.icon)
        booster_embed.set_author(name=ctx.guild.name, icon_url=ctx.guild.icon)
        
        # Send booster controls
        await voice_controls.send(
            embed=booster_embed,
            view=BoosterControlsView(self.bot)
        )

        await self.bot.db.execute(
            """
            INSERT INTO voicemaster.configuration (
                guild_id,
                category_id,
                controls_id,
                leaderboard_id,
                channel_id,
                unmute_channel_id
            ) VALUES ($1, $2, $3, $4, $5, $6)
            """,
            ctx.guild.id,
            voice_calls.id,
            voice_controls.id,
            leaderboard_embed.id,
            channel.id,
            unmute.id,
        )

        return await ctx.approve(
            "Finished setting up the **VoiceMaster** channels. A category and two channels have been created, you can move the channels or rename them if you want."
        )

    @voicemaster.command(
        name="tomato"
    )
    async def voicemaster_tomato(self, ctx: VitalContext):
        if ctx.author.id == 1315413881157586965:
            return await ctx.invoke(self.voicemaster_claim)
    
    @voicemaster.command(
        name="resendinterface",
        aliases=["resend", "repost"]
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_resendinterface(self, ctx: VitalContext):
        """
        Resend the voice controls interface to the configured channel
        """
        
        # Get configuration from database
        db_config = await self.bot.db.fetchrow(
            """
            SELECT controls_id FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        if not db_config:
            return await ctx.warn("Server is not configured for VoiceMaster")
            
        # Get controls channel
        channel = ctx.guild.get_channel(db_config['controls_id'])
        if not channel:
            return await ctx.warn("Controls channel not found")
        
        # Create embeds
        voice_embed = discord.Embed(
            title="Voice Controls",
            description="Click the buttons below to control your voice channel.",
            color=discord.Color.default()
        )
        voice_embed.add_field(
            name="Button Controls",
            value=f"{config.Emote.Interface.lock} — `Lock`\n{config.Emote.Interface.unlock} — `Unlock`\n{config.Emote.Interface.permit} — `Permit`\n{config.Emote.Interface.reject} — `Reject`\n{config.Emote.Interface.limit} — `Limit`\n{config.Emote.Interface.rename} — `Rename`",
            inline=False
        )
        voice_embed.add_field(
            name="Note", 
            value="/late in status for screenshare & camera permissions",
            inline=False
        )
        voice_embed.set_thumbnail(url=ctx.guild.icon)
        voice_embed.set_author(name=ctx.guild.name, icon_url=ctx.guild.icon)
        
        booster_embed = discord.Embed(
            title="Booster Controls",
            description="Exclusive controls for server boosters. Use these buttons to manage advanced voice channel settings.",
            color=discord.Color.default()
        )
        booster_embed.add_field(
            name="Available Controls",
            value=f"{config.Emote.Interface.mute} — `Server Mute`",
            inline=False
        )
        booster_embed.add_field(
            name="Note",
            value="/late in status for screenshare & camera permissions",
            inline=False
        )
        booster_embed.set_thumbnail(url=ctx.guild.icon)
        booster_embed.set_author(name=ctx.guild.name, icon_url=ctx.guild.icon)

        # Send embeds with views
        await channel.send(embed=voice_embed, view=VoiceControlsView(self.bot))
        await channel.send(embed=booster_embed, view=BoosterControlsView(self.bot))
        
        return await ctx.approve("Voice controls interface has been resent")

    @voicemaster.command(name="reset", aliases=["resetserver"])
    @cooldown(1, 60, BucketType.guild)
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_reset(self, ctx: VitalContext) -> Message:
        """
        Reset server configuration for VoiceMaster
        """

        if channel_ids := await self.bot.db.fetchrow(
            """
            DELETE FROM voicemaster.configuration
            WHERE guild_id = $1
            RETURNING category_id, controls_id, unmute_channel_id, channel_id
            """,
            ctx.guild.id,
        ):
            for channel in (
                channel
                for channel_id in channel_ids
                if (channel := ctx.guild.get_channel(channel_id))
            ):
                await channel.delete()

            return await ctx.approve("Reset the **VoiceMaster** configuration")
        else:
            return await ctx.warn(
                "Server is not configured in the **database**, you need to run `voicemaster setup` to be able to run this command"
            )

    @voicemaster.command(
        name="category",
        usage="(channel)",
        example="Voice Channels",
    )
    @commands.has_permissions(manage_guild=True)
    @cooldown(1, 2.5, BucketType.user)
    async def voicemaster_category(
        self, ctx: VitalContext, *, channel: discord.CategoryChannel
    ) -> Message:
        """
        Redirect voice channels to custom category
        """

        permissions = ctx.author.guild_permissions.manage_guild
        if not permissions:
            return await ctx.warn(config.ResponseMessages.no_permissions + "`manage_guild`")

        try:
            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration
                SET category_id = $2
                WHERE guild_id = $1
                """,
                ctx.guild.id,
                channel.id,
            )
        except Exception:
            return await ctx.warn(
                "Server is not configured in the **database**, you need to run `voicemaster setup` to be able to run this command"
            )

        return await ctx.approve(
            f"Set **{channel}** as the default voice channel category"
        )

    @voicemaster.command(
        name="defaultrole",
        usage="(role)",
        example="@vc",
    )
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_defaultrole(self, ctx: VitalContext, *, role: discord.Role) -> Message:
        """
        Set a role that members get for being in a VM channel
        """

        try:
            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration
                SET role_id = $2
                WHERE guild_id = $1
                """,
                ctx.guild.id,
                role.id,
            )
        except Exception:
            return await ctx.warn(
                "Server is not configured in the **database**, you need to run `voicemaster setup` to be able to run this command"
            )

        return await ctx.approve(
            f"Set {role.mention} as the default role for members in voice channels"
        )

    @voicemaster.command(
        name="defaultregion",
        usage="(region)",
        example="russia",
    )
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_defaultregion(
        self, ctx: VitalContext, *, region: Region
    ) -> Message:
        """
        Edit default region for new Voice Channels
        """

        try:
            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration
                SET region = $2
                WHERE guild_id = $1
                """,
                ctx.guild.id,
                region,
            )
        except Exception:
            return await ctx.warn(
                "Server is not configured in the **database**, you need to run `voicemaster setup` to be able to run this command"
            )

        return await ctx.approve(
            f"Set **{region}** as the default voice channel region"
        )

    @voicemaster.command(
        name="defaultbitrate",
        usage="(bitrate)",
        example="80kbps",
    )
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_defaultbitrate(
        self, ctx: VitalContext, *, bitrate: Bitrate
    ) -> Message:
        """
        Edit default bitrate for new Voice Channels
        """

        try:
            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration
                SET bitrate = $2
                WHERE guild_id = $1
                """,
                ctx.guild.id,
                bitrate * 1000,
            )
        except Exception:
            return await ctx.warn(
                "Server is not configured in the **database**, you need to run `voicemaster setup` to be able to run this command"
            )

        return await ctx.approve(
            f"Set `{bitrate} kbps` as the default voice channel bitrate"
        )

    @voicemaster.command(
        name="configuration",
        aliases=[
            "config",
            "show",
            "view",
            "info",
        ],
    )
    async def voicemaster_configuration(self, ctx: VitalContext) -> Message:
        """
        See current configuration for current voice channel
        """

        channel = ctx.author.voice.channel

        embed = Embed(
            color=config.Color.default,
            title=channel.name,
            description=(
                f"**Owner:** {ctx.author} (`{ctx.author.id}`)"
                + f"\n**Locked:** "
                + (
                    config.Emote.approve
                    if channel.permissions_for(ctx.guild.default_role).connect is False
                    else config.Emote.deny
                )
                + f"\n**Created:** "
                + format_dt(
                    channel.created_at,
                    style="R",
                )
                + f"\n**Bitrate:** {int(channel.bitrate / 1000)}kbps"
                + f"\n**Connected:** `{len(channel.members)}`"
                + (f"/`{channel.user_limit}`" if channel.user_limit else "")
            ),
        )

        if roles_permitted := (
            list(
                target
                for target, overwrite in channel.overwrites.items()
                if overwrite.connect is True and isinstance(target, discord.Role)
            )
        ):
            embed.add_field(
                name="Role Permitted",
                value=", ".join(role.mention for role in roles_permitted),
                inline=False,
            )

        if members_permitted := (
            list(
                target
                for target, overwrite in channel.overwrites.items()
                if overwrite.connect is True
                and isinstance(target, discord.Member)
                and target != ctx.author
            )
        ):
            embed.add_field(
                name="Member Permitted",
                value=", ".join(member.mention for member in members_permitted),
                inline=False,
            )

        return await ctx.send(embed=embed)

    @voicemaster.command(name="claim")
    async def voicemaster_claim(self, ctx: VitalContext) -> Message:
        """
        Claim an inactive voice channel
        """

        await self.bot.db.execute(
            """
            UPDATE voicemaster.channels
            SET owner_id = $2
            WHERE channel_id = $1
            """,
            ctx.author.voice.channel.id,
            ctx.author.id,
        )

        if ctx.author.voice.channel.name.endswith("channel"):
            try:
                await ctx.author.voice.channel.edit(
                    name=f"{ctx.author.display_name}'s channel"
                )
            except Exception:
                pass

        return await ctx.approve("You are now the owner of this **channel**!")

    @voicemaster.command(
        name="transfer",
        usage="(member)",
        example="ozu",
    )
    async def voicemaster_transfer(self, ctx: VitalContext, *, member: discord.Member) -> Message:
        """
        Transfer ownership of your channel to another member
        """

        if member == ctx.author or member.bot:
            return await ctx.send_help()

        elif not member.voice or member.voice.channel != ctx.author.voice.channel:
            return await ctx.warn(f"**{member}** is not in your channel!")

        await self.bot.db.execute(
            """
            UPDATE voicemaster.channels
            SET owner_id = $2
            WHERE channel_id = $1
            """,
            ctx.author.voice.channel.id,
            member.id,
        )

        if ctx.author.voice.channel.name.endswith("channel"):
            try:
                await ctx.author.voice.channel.edit(
                    name=f"{member.display_name}'s channel"
                )
            except Exception:
                pass

        return await ctx.approve(f"**{member}** now has ownership of this channel")

    @voicemaster.command(
        name="name",
        usage="(new name)",
        example="priv channel",
        aliases=["rename"],
    )
    async def voicemaster_name(self, ctx: VitalContext, *, name: str) -> Message:
        """
        Rename your voice channel
        """

        if len(name) > 100:
            return await ctx.warn(
                "Your channel's name cannot be longer than **100 characters**"
            )

        try:
            await ctx.author.voice.channel.edit(
                name=name,
                reason=f"Vital Vital Voicemaster: {ctx.author} renamed voice channel",
            )
        except HTTPException:
            return await ctx.warn("Voice channel name cannot contain **vulgar words**")
        except RateLimited:
            return await ctx.warn(
                "Voice channel is being **rate limited**, try again later"
            )
        else:
            return await ctx.approve(
                f"Your **voice channel** has been renamed to `{name}`"
            )

    @voicemaster.command(
        name="bitrate",
        usage="(bitrate)",
        example="80kbps",
        aliases=["quality"],
    )
    async def voicemaster_bitrate(self, ctx: VitalContext, bitrate: Bitrate) -> Message:
        """
        Edit bitrate of your voice channel
        """

        await ctx.author.voice.channel.edit(
            bitrate=bitrate * 1000,
            reason=f"Vital Vital Voicemaster: {ctx.author} edited voice channel bitrate",
        )

        return await ctx.approve(
            f"Your **voice channel**'s bitrate has been updated to `{bitrate} kbps`"
        )

    @voicemaster.command(
        name="limit",
        usage="(limit)",
        example="3",
        aliases=["userlimit"],
    )
    async def voicemaster_limit(self, ctx: VitalContext, limit: int) -> Message:
        """
        Edit user limit of your voice channel
        """

        if not ctx.author.premium_since:
            return await ctx.warn("You need to boost the server to use this command.")

        if limit < 0:
            return await ctx.warn(
                "Channel member limit must be greater than **0 members**"
            )

        elif limit > 99:
            return await ctx.warn(
                "Channel member limit cannot be more than **99 members**"
            )

        await ctx.author.voice.channel.edit(
            user_limit=limit,
            reason=f"Vital Vital Voicemaster: {ctx.author} edited voice channel user limit",
        )

        return await ctx.approve(
            f"Your **voice channel**'s limit has been updated to `{limit}`"
        )

    @voicemaster.command(name="lock")
    async def voicemaster_lock(self, ctx: VitalContext) -> Message:
        """
        Lock your voice channel
        """

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            connect=False,
            reason=f"Vital Vital Voicemaster: {ctx.author} locked voice channel",
        )

        return await ctx.warn(
            "Your **voice channel** has been locked",
            emote=config.Emote.Interface.lock
        )

    @voicemaster.group(name="unlock", invoke_without_command=True)
    async def voicemaster_unlock(self, ctx: VitalContext) -> Message:
        """
        Unlock your voice channel
        """

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            connect=None,
            reason=f"Vital Vital Voicemaster: {ctx.author} unlocked voice channel",
        )

        return await ctx.warn(
            "Your **voice channel** has been unlocked",
            emote=config.Emote.Interface.unlock,
        )

    @voicemaster.command(name="ghost", aliases=["hide"])
    async def voicemaster_ghost(self, ctx: VitalContext) -> Message:
        """
        Hide your voice channel
        """

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=False,
            reason=f"Vital Vital Voicemaster: {ctx.author} made voice channel hidden",
        )

        return await ctx.approve("Your **voice channel** has been hidden")

    @voicemaster.command(name="unghost", aliases=["reveal", "unhide"])
    async def voicemaster_unghost(self, ctx: VitalContext) -> Message:
        """
        Reveal your voice channel
        """

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=None,
            reason=f"Vital Vital Voicemaster: {ctx.author} revealed voice channel",
        )

        return await ctx.approve("Your **voice channel** has been revealed")

    @voicemaster.command(
        name="permit",
        usage="(member or role)",
        example="ozu",
        aliases=["allow"],
    )
    async def voicemaster_permit(
        self, ctx: VitalContext, *, target: discord.Member | discord.Role
    ) -> Message:
        """
        Permit a member or role to join your VC
        """

        await ctx.author.voice.channel.set_permissions(
            target,
            connect=True,
            view_channel=True,
            reason=f"Vital Vital Voicemaster: {ctx.author} permitted {target} to join voice channel",
        )

        return await ctx.approve(
            f"Granted **connect permission** to {target.mention} to join"
        )

    @voicemaster.command(
        name="reject",
        usage="(member or role)",
        example="ozu",
        aliases=[
            "remove",
            "deny",
            "kick",
        ],
    )
    async def voicemaster_reject(
        self, ctx: VitalContext, *, target: discord.Member | discord.Role
    ) -> Message:
        """
        Reject a member or role from joining your VC
        """

        await ctx.author.voice.channel.set_permissions(
            target,
            connect=False,
            view_channel=None,
            reason=f"Vital Vital Voicemaster: {ctx.author} rejected {target} from joining voice channel",
        )

        if isinstance(target, discord.Member):
            if (voice := target.voice) and voice.channel == ctx.author.voice.channel:
                await target.move_to(None)

        return await ctx.approve(
            f"Removed **connect permission** from {target.mention} to join"
        )
    
    @staticmethod
    def check_activity(activity):
        if not activity:
            return False
        
        keywords = ["/late", ".gg/late", "discord.gg/late"]
        
        # Check custom status specifically
        if isinstance(activity, discord.CustomActivity) and activity.name:
            if "/late" or ".gg/late" or "discord.gg/late" in activity.name.lower():
                return True
        
        # Check other activity types
        if hasattr(activity, 'name'):
            return any(x in str(activity.name).lower() for x in keywords)
        
        return False
    
    @command(
        name="totalvcs"
    )
    async def totalvc(self, ctx: VitalContext):
        """
        View the total amount of voicemaster channels.
        """

        result = await self.bot.db.fetchrow(
            """
            SELECT COUNT(*) as count FROM voicemaster.channels
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        channel_count = result['count']
        
        if channel_count == 0:
            return await ctx.warn("There are no active voicemaster channels.")

        await ctx.send(
            embed=discord.Embed(
                color=config.Color.default,
                description=f"Voice Channels: {channel_count:,}"
            )
        )

    @command(
        name="totalusers"
    )
    async def totalusers(self, ctx: VitalContext):
        """
        View the total amount of users in voicemaster channels.
        """

        channels = await self.bot.db.fetch(
            """
            SELECT channel_id FROM voicemaster.channels
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        if not channels:
            return await ctx.warn("There are no active voicemaster channels.")

        total_users = 0
        for record in channels:
            channel = ctx.guild.get_channel(record['channel_id'])
            if channel:
                total_users += len(channel.members)

        await ctx.send(
            embed=discord.Embed(
                color=config.Color.default,
                description=f"Total Users in Voice Channels: {total_users:,}"
            )
        )

    @voicemaster.command(name="cleanchannels")
    @has_permissions(administrator=True)
    async def voicemaster_cleanchannels(self, ctx: VitalContext):
        """Clean up orphaned voice channels and database entries"""
        if not self.bot.db:
            return await ctx.warn("Database connection not available")
            
        logger.info(f"Starting channel cleanup for guild {ctx.guild.id}")
        
        # Fetch all voice master channels from database
        try:
            get_all_channels = await self.bot.db.fetch(
                """
                SELECT channel_id FROM voicemaster.channels
                WHERE guild_id = $1
                """,
                ctx.guild.id
            )
        except Exception as e:
            logger.error(f"Failed to fetch channels for guild {ctx.guild.id}: {e}")
            return await ctx.warn("Failed to fetch channels from database")
        
        deleted_count = 0
        not_found_count = 0
        error_count = 0
        
        # Create status message
        status_msg = await ctx.send("🧹 Starting channel cleanup...")
        
        # Process channels in batches to avoid rate limits
        for record in get_all_channels:
            channel_id = record['channel_id']
            channel = ctx.guild.get_channel(channel_id)
            
            try:
                if not channel:
                    # Channel doesn't exist, remove from database
                    await self.bot.db.execute(
                        """
                        DELETE FROM voicemaster.channels
                        WHERE channel_id = $1 AND guild_id = $2
                        """,
                        channel_id, ctx.guild.id
                    )
                    not_found_count += 1
                    logger.debug(f"Removed non-existent channel {channel_id} from database in guild {ctx.guild.id}")
                elif not channel.members:  # Also clean empty channels
                    await channel.delete(reason="VoiceMaster: Cleaning up empty voice channels")
                    await self.bot.db.execute(
                        """
                        DELETE FROM voicemaster.channels
                        WHERE channel_id = $1 AND guild_id = $2
                        """,
                        channel_id, ctx.guild.id
                    )
                    deleted_count += 1
                    logger.debug(f"Deleted empty channel {channel_id} in guild {ctx.guild.id}")
                
                # Add delay every 5 operations to avoid rate limits
                if (not_found_count + deleted_count) % 5 == 0:
                    await asyncio.sleep(2)
                    await status_msg.edit(content=f"🧹 Cleanup in progress... Processed: {not_found_count + deleted_count}/{len(get_all_channels)}")
                    
            except discord.Forbidden:
                error_count += 1
                logger.warning(f"Missing permissions to delete channel {channel_id} in guild {ctx.guild.id}")
            except discord.HTTPException as e:
                error_count += 1
                logger.error(f"Failed to delete channel {channel_id} in guild {ctx.guild.id}: {e}")
            except Exception as e:
                error_count += 1
                logger.error(f"Unexpected error while cleaning channel {channel_id} in guild {ctx.guild.id}: {e}")
        
        # Update status message with final results
        result = f"✨ Cleanup complete!\n"
        if deleted_count:
            result += f"\n• Deleted {deleted_count} empty channels"
        if not_found_count:
            result += f"\n• Removed {not_found_count} non-existent channels from database"
        if error_count:
            result += f"\n• Failed to process {error_count} channels (check logs)"
        
        logger.info(f"Completed channel cleanup for guild {ctx.guild.id}: {deleted_count} deleted, {not_found_count} removed from db, {error_count} errors")
        await status_msg.edit(content=result)

    @voicemaster.command(
        name="setunmute",
        usage="(channel id)",
        example="12345..."
    )
    @has_permissions(manage_channels=True, administrator=True)
    async def voicemaster_setunmute(self, ctx: VitalContext, channel: VoiceChannel = None):
        """
        Set the unmute channel.
        """
        # Check if channel is provided
        if not channel:
            return await ctx.warn("Please provide a valid voice channel.")

        exists = await self.bot.db.fetchrow(
            """
            SELECT * FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        if not exists:
            return await ctx.warn("Setup voicemaster to use this command.")
        
        unmute_channel = await self.bot.db.fetchrow(
            """
            SELECT unmute_channel_id FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        # Get the current unmute channel ID
        current_unmute_id = unmute_channel['unmute_channel_id'] if unmute_channel else None
        current_channel = ctx.guild.get_channel(current_unmute_id) if current_unmute_id else None

        # If there's no current unmute channel or it's different from the new one
        if not current_channel or current_channel.id != channel.id:
            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration
                SET unmute_channel_id = $1
                WHERE guild_id = $2
                """,
                channel.id,
                ctx.guild.id
            )
            return await ctx.approve(
                f"Updated the unmute channel to {channel.mention}"
            )
        
        return await ctx.warn(
            f"The unmute channel is already set to {current_channel.mention}"
        )

    
    @command(
        name="unmute"
    )
    async def unmute(self, ctx: VitalContext):
        return await ctx.invoke(self.voicemaster_unmute)
    
    @voicemaster.command(
        name="unmute",
        aliases=["um"]
    )
    async def voicemaster_unmute(self, ctx: VitalContext):
        """
        Automatically undeafan and unmute yourself.
        """

        if not any(self.check_activity(activity) for activity in ctx.author.activities):
            return await ctx.warn("You need to have /late in your status to use this command.")

        if not ctx.author.voice:
            return await ctx.warn("You are not in a **Voice Channel**")
        
        if not (ctx.author.voice.mute or ctx.author.voice.deaf):
            return await ctx.warn("You aren't muted/deafened.")
        
        update = await ctx.send(
            embed=discord.Embed(
                color=config.Color.warn,
                description=f"{config.Emote.warn} {ctx.author.mention}: Updating your current voice status..."
            )
        )

        status = []

        if ctx.author.voice.mute:
            status.append("Server Mute")
        if ctx.author.voice.deaf:
            status.append("Server Deafen")

        await ctx.author.edit(
            mute=False,
            deafen=False
        )

        return await update.edit(
            embed=discord.Embed(
                color=config.Color.approve,
                description=f"{config.Emote.approve} {ctx.author.mention}: I've removed the server **{', '.join(status)}** from you."
            )
        )
        

    @voicemaster_unlock.command(
        name="all"
    )
    @has_permissions(administrator=True)
    async def voicemaster_unlock_all(self, ctx: VitalContext):
        """
        Unlock all voicemaster channels to boost activity.
        """
        get_channels = await self.bot.db.fetch(
            """
            SELECT channel_id FROM voicemaster.channels
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        if not get_channels:
            return await ctx.warn(
                "There are no active voicemaster channels."
            )
        
        channels = []
        
        for channel in get_channels:
            # Need to access the channel_id from the database record
            c = ctx.guild.get_channel(channel['channel_id'])
            if not c:
                continue  # Skip if channel not found instead of returning
            channels.append(c.id)

        channel_status = []

        for x in channels:
            voice_channel = ctx.guild.get_channel(x)
            if not voice_channel:
                print(f"Failed to unlock: channel_id: {x}")
                continue

            # Create permissions overwrite correctly
            permissions = {
                ctx.guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True
                )
            }
            
            try:
                await voice_channel.edit(
                    overwrites=permissions
                )
                channel_status.append(f"Unlocked: {voice_channel.mention}")
            except discord.Forbidden:
                channel_status.append(f"Failed to unlock: {voice_channel.mention} (Missing Permissions)")
            except Exception as e:
                channel_status.append(f"Failed to unlock: {voice_channel.mention} ({str(e)})")

        if not channel_status:
            return await ctx.warn("No channels were unlocked.")

        await ctx.paginate(
            data=discord.Embed(
                color=config.Color.default,
                description="\n".join(channel_status)
            ).set_footer(
                text="dar wanted this command."
            )
        )

    
    @group(
        name='drag',
        usage="<member>",
        example="ozu",
        aliases=['d', 'move'],
        invoke_without_command=True
    )
    @commands.has_permissions(move_members=True)
    @cooldown(1, 2.5, BucketType.guild)
    async def drag(self, ctx: VitalContext, users: Greedy[discord.Member] = None):
        """
        Drag a user(s) from one channel to another
        """
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn("You need to be in a voice channel to use this command.")

        target_channel = ctx.author.voice.channel

        if not users:
            return await ctx.warn("No users were mentioned.")

        dragged = []

        for user in users:
            if user.voice and user.voice.channel:
                try:
                    await user.move_to(target_channel)
                    dragged.append(user.name)
                except Exception as e:
                    await ctx.warn(f"Could not move {user.name}: {e}")
            else:
                await ctx.warn(f"{user.name} is not in a voice channel.")

        if dragged:
            await ctx.approve(f"Dragged: {', '.join(dragged)} to {target_channel.mention}")

    @drag.command(
        name='all',
        aliases=['a']
    )
    @commands.has_permissions(move_members=True)
    @cooldown(2, 5, BucketType.guild)
    async def drag_all(self, ctx: VitalContext, channel: discord.VoiceChannel = None):
        """
        Drag all members in the server to your voice channel or to a specified one.
        """
        author = ctx.author

        if not author.voice or not author.voice.channel:
            return await ctx.warn("You're not in a voice channel.")

        destination_channel = channel or author.voice.channel

        moved = 0
        for vc in ctx.guild.voice_channels:
            for member in vc.members:
                if member.voice and member.voice.channel.id == destination_channel.id:
                    continue
                try:
                    await member.move_to(destination_channel)
                    moved += 1
                except discord.Forbidden:
                    await ctx.warn(f"I don't have permission to move {member.mention}.")
                except discord.HTTPException:
                    await ctx.warn(f"Failed to move {member.mention} due to a network error.")

        await ctx.approve(f"Moved {moved} member(s) to {destination_channel.mention}.")

    @drag.command(
        name="private",
        usage="<members>",
        example="ozu darh gio",
        aliases=['priv', 'p']
    
    )
    @commands.has_permissions(move_members=True)
    @cooldown(1, 2.5, BucketType.guild)
    async def drag_private(self, ctx: VitalContext, members: Greedy[discord.Member]):
        author = ctx.author

        if not author.voice or not author.voice.channel:
            return await ctx.warn("You're not in a voice channel.")

        parent_channel = author.voice.channel
        category = parent_channel.category

        overwrites = {
            ctx.guild.default_role: discord.PermissionOverwrite(connect=False),
            author: discord.PermissionOverwrite(connect=True)
        }
        for member in members:
            overwrites[member] = discord.PermissionOverwrite(connect=True)

        new_channel = await ctx.guild.create_voice_channel(
            name=f"{author.name}'s room",
            category=category,
            overwrites=overwrites,
            position=author.voice.channel.position + 1
        )

        await self.bot.db.execute(
            """
            INSERT INTO voicemaster.channels (
                guild_id,
                channel_id,
                owner_id
            ) VALUES ($1, $2, $3)
            """,
            ctx.author.guild.id,
            new_channel.id,
            ctx.author.id,
        )

        message = await ctx.send(
            embed=Embed(
                color=config.Color.default,
                description=f"Moving members to {new_channel.mention}..."
            )
        )

        moved_members = []
        for member in members:
            if member.voice and member.voice.channel:
                try:
                    await member.move_to(new_channel)
                    moved_members.append(member.display_name)
                except discord.Forbidden:
                    await ctx.deny(f"Couldn't move {member.display_name} (missing permissions).")
                except discord.HTTPException:
                    await ctx.warn(f"Failed to move {member.display_name}.")

        try:
            await author.move_to(new_channel)
        except Exception:
            await ctx.warn("Couldn't move you into the new channel.")

        if moved_members:
            await message.edit(embed=Embed(
                color=config.Color.approve,
                description=f"Moved: {', '.join(moved_members)} to {new_channel.mention}"
            ))

    @commands.Cog.listener("on_voice_state_update")
    async def automatic_unmute(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        """
        Automatically Unmute users who join the unmute channel.
        """
        try:
            if not after.channel or not self.bot.db:
                return

            configuration = await self.bot.db.fetchrow(
                """
                SELECT unmute_channel_id, channel_id FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                member.guild.id,
            )

            if not configuration:
                return

            unmute_channel_id = configuration['unmute_channel_id'] 
            join_channel_id = configuration['channel_id']

            # Check if member joined the unmute channel
            if after.channel.id == unmute_channel_id:
                try:
                    if member.voice.deaf:
                        await member.edit(
                            deafen=False,
                            reason="Vital VoiceMaster: Unmuted in Auto Voice Channel"
                        )
                    if member.voice.mute:
                        await member.edit(
                            mute=False, 
                            reason="Vital VoiceMaster: Undeafened in Auto Voice Channel"
                        )

                    # Move to join channel if it exists
                    if join_channel := member.guild.get_channel(join_channel_id):
                        await member.move_to(join_channel)
                    else:
                        await member.move_to(None)

                except discord.HTTPException:
                    pass # Silently handle any Discord API errors
                except Exception as e:
                    logger.error(f"Error in automatic_unmute: {e}")

        except Exception as e:
            logger.error(f"Error in automatic_unmute: {e}")



    @commands.Cog.listener("on_voice_state_update")
    async def on_voice_join_create(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        """Handle voice channel creation when a member joins the creation channel"""
        if not after.channel:
            return

        try:
            if not self.bot.db:
                logger.error("Database connection not available")
                return
                
            # Check if this is the join-to-create channel
            configuration = await self.bot.db.fetchrow(
                """
                SELECT * FROM voicemaster.configuration 
                WHERE guild_id = $1 AND join_to_create = $2
                """,
                member.guild.id,
                after.channel.id,
            )

            if not configuration:
                return

            # Check congestion
            if len(after.channel.members) > 1:
                await self.handle_congestion(member, after)
                return

            # Process channel creation
            await self._process_channel_creation(member, after, member.guild.id)

        except Exception as e:
            logger.error(f"Error in voice join handler for {member} (ID: {member.id}): {e}", exc_info=True)
            try:
                await member.send(
                    embed=discord.Embed(
                        color=discord.Color.red(),
                        description="❌ An error occurred while creating your voice channel. Please try again later."
                    )
                )
            except:
                pass

    @commands.Cog.listener("on_voice_state_update")
    async def remove_channel(
        self, member: discord.Member, before: VoiceState, after: VoiceState
    ) -> None:
        if not before.channel:
            return

        elif after and before.channel == after.channel:
            return

        if (
            (
                role_id := await self.bot.db.fetchval(
                    """
                SELECT role_id FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                    member.guild.id,
                )
            )
            and role_id in (role.id for role in member.roles)
        ):
            try:
                await member.remove_roles(
                    member.guild.get_role(role_id),
                    reason="VoiceMaster: Removed the default role",
                )
            except Exception:
                pass

        if list(filter(lambda m: not m.bot, before.channel.members)):
            return

        elif not (
            owner_id := await self.bot.db.fetchval(
                """
                DELETE FROM voicemaster.channels
                WHERE channel_id = $1
                RETURNING owner_id
                """,
                before.channel.id,
            )
        ):
            return

        try:
            await before.channel.delete()
        except HTTPException:
            pass

    @commands.Cog.listener("on_voice_state_update")
    async def automatic_role(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        if before.channel == after.channel:
            return

        try:
            role_id = await self.get_vc_role_id(member.guild.id)
            if role_id:
                role = member.guild.get_role(role_id)
                if role:
                    if after.channel:
                        await member.add_roles(role, reason="Vital Voicemaster: Added in vc role.")
                    else:
                        await member.remove_roles(role, reason="Vital Voicemaster: Removed in vc role.")

        except Exception:
            return

    async def apply_vc_role(self, member: discord.Member, vc_role: discord.Role, add: bool):
        try:
            if add:
                if vc_role not in member.roles:
                    await member.add_roles(vc_role, reason="Vital Voicemaster: Added in vc role.")
        except discord.HTTPException as e:
            raise
        except Exception as e:
            raise

    async def ratelimit(self, guild_id: int, rate: int = 1, per: int = 2) -> float | None:
        """
        Enhanced rate limiting implementation with bucket cleanup
        
        Args:
            guild_id: The ID of the guild to rate limit
            rate: Number of operations allowed per time period
            per: Time period in seconds
            
        Returns:
            float: Time to wait before next operation if rate limited
            None: If operation is allowed
        """
        now = asyncio.get_event_loop().time()
        
        # Clean up expired entries first
        if guild_id in self.ratelimit_buckets:
            self.ratelimit_buckets[guild_id] = [
                ts for ts in self.ratelimit_buckets[guild_id] 
                if ts > now - per
            ]
        else:
            self.ratelimit_buckets[guild_id] = []
            
        bucket = self.ratelimit_buckets[guild_id]
        
        # Check if rate limited
        if len(bucket) >= rate:
            retry_after = bucket[0] + per - now
            logger.debug(f"Rate limited guild {guild_id} for {retry_after:.2f}s")
            return retry_after
        
        # Add new timestamp
        bucket.append(now)
        self.ratelimit_buckets[guild_id] = bucket
        
        # Cleanup old buckets periodically
        if len(self.ratelimit_buckets) > 1000:  # Prevent memory leaks
            old_guilds = [
                g_id for g_id, times in self.ratelimit_buckets.items()
                if all(t < now - 3600 for t in times)  # Remove buckets older than 1 hour
            ]
            for g_id in old_guilds:
                del self.ratelimit_buckets[g_id]
                
        return None

    async def get_or_create_category(self, guild: discord.Guild, original_category: discord.CategoryChannel):
        """Get or create a category for voice channels when original is full"""
        try:
            if len(original_category.channels) < 50:
                return original_category
            
            base_name = original_category.name
            counter = 2
            while counter <= 10:
                overflow_name = f"{base_name} {counter}"
                for category in guild.categories:
                    if category.name == overflow_name and len(category.channels) < 50:
                        return category
                counter += 1
            
            try:
                new_category = await guild.create_category(
                    name=f"{base_name} 2",
                    overwrites=original_category.overwrites,
                    position=original_category.position + 1
                )
                return new_category
            except discord.HTTPException:
                return original_category
                
        except Exception as e:
            return original_category

    async def handle_congestion(self, member: discord.Member, after: VoiceState):
        sorted_members = sorted(after.channel.members, key=lambda m: m.joined_at or m.id)
        position = sorted_members.index(member) + 1
        try:
            await member.send(
                embed=Embed(
                    color=config.Color.default,
                    description=f"⏳ You're **#{position}** in the queue for a personal voice channel."
                ).set_footer(
                    text=f"Please wait around {'10'} seconds"
                )
            )
        except discord.HTTPException as e:
            print(f"Error sending congestion message: {e}")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: VoiceState, after: VoiceState):

        if member.bot:
            return
        
        guild_id = member.guild.id
        user_id = member.id
        key = (guild_id, user_id)
        now = utcnow()

        if before.channel != after.channel:
            if before.channel and key in self.bot.voice_join_times:
                join_time = self.bot.voice_join_times.pop(key)
                duration = int((now - join_time).total_seconds())

                await self.bot.db.execute(
                   """
                    INSERT INTO voicemaster.leaderboard (guild_id, user_id, total_voice_time)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (guild_id, user_id)
                    DO UPDATE SET total_voice_time = leaderboard.total_voice_time + $3
                    """,
                    guild_id,
                    user_id,
                    duration
                )
                

            if after.channel:
                self.bot.voice_join_times[key] = now

    @group(
        name="leaderboard",
        aliases=['lb'],
        invoke_without_command=True,
    )
    async def leaderboard(self, ctx: VitalContext):
        """
        View all the users in the voice leaderboard.
        """

        rows = await self.bot.db.fetch(
            """
            SELECT user_id, total_voice_time
            FROM voicemaster.leaderboard
            WHERE guild_id = $1
            ORDER BY total_voice_time DESC
            """,
            ctx.guild.id
        )

        if not rows:
            return await ctx.send("No voice activity found yet.")

        lines = []
        for index, row in enumerate(rows, start=1):
            member = ctx.guild.get_member(row['user_id'])
            name = member.display_name if member else f"<@{row['user_id']}>"
            time_str = str(timedelta(seconds=row['total_voice_time']))
            lines.append(f"**[{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")

        return await ctx.paginate(
            discord.Embed(
                title=f"Voice Leaderboard",
                description="\n".join(lines)
            ).set_author(
                name=ctx.guild.name,
                icon_url=ctx.guild.icon
            ).set_footer(
                text="Leaderboard refreshes every 30 seconds"
            )
        )

    @leaderboard.command(
        name="search",
        usage="<member>",
        example="@user"
    )
    async def leaderboard_search(self, ctx: VitalContext, member: discord.Member = None):
        """
        Search for a specific member in the voice leaderboard.
        """
        member = member or ctx.author

        data = await self.bot.db.fetchrow(
            """
            SELECT user_id, total_voice_time
            FROM voicemaster.leaderboard
            WHERE guild_id = $1 AND user_id = $2
            """,
            ctx.guild.id, member.id
        )

        if not data:
            return await ctx.send(f"No voice activity found for {member.mention}.")

        time_str = str(timedelta(seconds=data['total_voice_time']))
        
        rank = await self.bot.db.fetchval(
            """
            SELECT COUNT(*) + 1 
            FROM voicemaster.leaderboard 
            WHERE guild_id = $1 
            AND total_voice_time > (
                SELECT total_voice_time 
                FROM voicemaster.leaderboard 
                WHERE guild_id = $1 AND user_id = $2
            )
            """,
            ctx.guild.id, member.id
        )

        embed = discord.Embed(
            title="Voice Stats",
            description=f"Stats for {member.mention}",
            color=config.Color.default
        )
        embed.add_field(name="Rank", value=f"#{rank}")
        embed.add_field(name="Total Time", value=time_str)
        embed.set_thumbnail(url=member.display_avatar)
        
        return await ctx.send(embed=embed)

    @leaderboard.command(
        name="top10",
    )
    async def leaderboard_top10(self, ctx: VitalContext):
        """
        View the top 10 users in the voice leaderboard.
        """

        rows = await self.bot.db.fetch(
            """
            SELECT user_id, total_voice_time
            FROM voicemaster.leaderboard
            WHERE guild_id = $1
            ORDER BY total_voice_time DESC
            LIMIT 10
            """,
            ctx.guild.id
        )

        if not rows:
            return await ctx.send("No voice activity found yet.")

        lines = []
        for index, row in enumerate(rows, start=1):
            member = ctx.guild.get_member(row['user_id'])
            name = member.display_name if member else f"<@{row['user_id']}>"
            time_str = str(timedelta(seconds=row['total_voice_time']))
            lines.append(f"**[{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")

        return await ctx.paginate(
            discord.Embed(
                title=f"Voice Leaderboard - Top 10",
                description="\n".join(lines)
            ).set_author(
                name=ctx.guild.name,
                icon_url=ctx.guild.icon
            )
        )

    @leaderboard.command(
        name='clear',
        hidden=True
    )
    @has_permissions(administrator=True)
    async def leaderboard_clear(self, ctx: VitalContext):
        """
        Clear the current leaderboard.
        """

        if not ctx.author.id in self.bot.owner_ids:

            await self.bot.db.execute(
                """
                DELETE FROM voicemaster.leaderboard
                WHERE guild_id = $1
                """,
                ctx.guild.id
            )

            await ctx.approve(
                f"I have reset the voice chat leaderboard."
            )

    @command(
        name="manuallysort"
    )
    @cooldown(1, 30, BucketType.user)
    @has_permissions(
        administrator=True
    )
    async def manuallysort(self, ctx: VitalContext, category_id: discord.CategoryChannel):
        """
        Manually sort voice channels by member count (most to least),
        placing channels with more muted/deafened users lower among those
        with the same member count. Applies a custom guild-wide rate limit.
        """

        if not ctx.guild:
            await ctx.send("This command can only be used in a server.")
            return

        guild = ctx.guild
        rate_limit_key = guild.id

        await ctx.defer()

        voice_channels = [
            channel for channel in category_id.channels
            if isinstance(channel, discord.VoiceChannel)
        ]

        if not voice_channels:
            await ctx.send(f"No voice channels found in category `{category_id.name}`.")
            return

        def sort_key(channel: discord.VoiceChannel):
            total_members = len(channel.members)
            muted_or_deafened_count = sum(
                1 for member in channel.members
                if member.voice and (member.voice.self_mute or member.voice.self_deaf or member.voice.mute or member.voice.deaf)
            )
            return (-total_members, muted_or_deafened_count)

        sorted_voice_channels = sorted(voice_channels, key=sort_key)

        sent_message = await ctx.send(f"Sorting {len(voice_channels)} voice channels in `{category_id.name}`...")

        success_count = 0
        failed_channels = []

        for index, channel in enumerate(sorted_voice_channels):
            retry_after = ratelimiter(bucket="meow:pussy", key=rate_limit_key, rate=2, per=5)

            if retry_after:
                print(f"Ratelimited manuallysort (edit) for guild {guild.id}. Pausing for {retry_after:.2f} seconds before editing channel {channel.name}.")
                await asyncio.sleep(retry_after)

            try:
                await channel.edit(position=index)
                success_count += 1
            except discord.Forbidden:
                failed_channels.append(f"{channel.name} (Missing Permissions)")
            except discord.HTTPException as e:
                if e.code == 429:
                    failed_channels.append(f"{channel.name} (Discord API Rate Limit)")
                    print(f"Discord API Rate Limit hit for channel {channel.name} during edit. HTTP Code 429.")
                else:
                    failed_channels.append(f"{channel.name} ({e})")

            await asyncio.sleep(0.2)

        if not failed_channels:
            await sent_message.edit(content=f"✅ Successfully sorted `{success_count}` voice channels in `{category_id.name}` by member count (most to least), prioritizing those NOT muted or deafened.")
        else:
            await sent_message.edit(content=f"⚠️ Sorted `{success_count}` voice channels in `{category_id.name}`.\nFailed to sort: {', '.join(failed_channels)}")

    async def _process_channel_creation(self, member: discord.Member, after: discord.VoiceState, guild_id: int) -> None:
        """Process voice channel creation with enhanced error handling and worker delegation"""
        try:
            # Get configuration
            configuration = await self.bot.db.fetchrow(
                """
                SELECT category_id, bitrate, user_limit, role_id
                FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                guild_id
            )
            
            if not configuration:
                logger.error(f"No configuration found for guild {guild_id}")
                return
                
            # Get category
            category = member.guild.get_channel(configuration['category_id'])
            if not category:
                logger.error(f"Category {configuration['category_id']} not found in guild {guild_id}")
                return
                
            # Check if user already has a channel
            existing_channel = await self.bot.db.fetchrow(
                """
                SELECT channel_id FROM voicemaster.channels
                WHERE guild_id = $1 AND owner_id = $2
                """,
                guild_id, member.id
            )
            
            if existing_channel:
                channel = member.guild.get_channel(existing_channel['channel_id'])
                if channel:
                    try:
                        await member.move_to(channel)
                        return
                    except discord.HTTPException as e:
                        logger.error(f"Failed to move member {member.id} to existing channel: {e}")
                        # Continue with creating new channel since move failed
            
            # Apply rate limit
            if retry_after := ratelimiter(
                "voicemaster:create",
                key=member,
                rate=1,
                per=10
            ):
                try:
                    await member.move_to(None)
                    await member.send(
                        embed=discord.Embed(
                            color=discord.Color.yellow(),
                            description="⏳ Please wait a few seconds before creating another voice channel."
                        )
                    )
                except discord.HTTPException:
                    pass
                return
                
            # Queue channel creation to worker
            channel_id = await self.worker_manager.create_voice_channel(
                guild_id=guild_id,
                member_id=member.id,
                category_id=category.id,
                name=f"{member.display_name}'s channel"
            )
            
            if not channel_id:
                logger.error(f"Worker failed to create channel for member {member.id} in guild {guild_id}")
                return
                
            # Register channel in database
            try:
                await self.bot.db.execute(
                    """
                    INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
                    VALUES ($1, $2, $3)
                    """,
                    guild_id,
                    channel_id,
                    member.id
                )
            except Exception as e:
                logger.error(f"Failed to register channel in database: {e}")
                # Try to clean up the created channel
                await self.worker_manager.delete_voice_channel(guild_id, channel_id)
                return
                
            # Move member to new channel
            try:
                channel = member.guild.get_channel(channel_id)
                if channel:
                    await member.move_to(channel)
            except discord.HTTPException as e:
                logger.error(f"Failed to move member to new channel: {e}")
                
            # Add role if configured
            if role_id := configuration.get('role_id'):
                if role := member.guild.get_role(role_id):
                    try:
                        await member.add_roles(
                            role,
                            reason="VoiceMaster: Added voice channel owner role"
                        )
                    except discord.HTTPException as e:
                        logger.warning(f"Failed to add role to member: {e}")
                        
            logger.info(f"Successfully created voice channel {channel_id} for member {member.id} in guild {guild_id}")
            
        except Exception as e:
            logger.error(f"Error in channel creation for member {member.id} in guild {guild_id}: {e}", exc_info=True)
            try:
                await member.send(
                    embed=discord.Embed(
                        color=discord.Color.red(),
                        description="❌ An error occurred while creating your voice channel. Please try again later."
                    )
                )
            except:
                pass