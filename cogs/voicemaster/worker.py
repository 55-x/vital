import discord
import asyncio
import logging
import time
import psutil
import gc
from typing import Optional, Dict, List, Set
from discord.ext import tasks
from library.vital import VitalSuper
from library import config
from .interface import BoosterControlsView, VoiceControlsView

# Enhanced logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class VoiceMasterWorker:
    def __init__(self, token: str, bot: VitalSuper) -> None:
        self.token = token
        self.bot: VitalSuper = bot
        self.client = discord.Client(intents=discord.Intents.all())
        self.is_ready = asyncio.Event()
        self.active_operations: Dict[int, asyncio.Task] = {}
        self.logger = logging.getLogger("voicemaster.worker")
        
        # Performance monitoring
        self.operation_times: Dict[str, List[float]] = {
            "channel_creation": [],
            "channel_deletion": [],
            "member_move": []
        }
        self.last_gc_collection = time.time()
        self.gc_interval = 300  # 5 minutes
        self.health_check_failures = 0
        self.MAX_HEALTH_CHECK_FAILURES = 3
        self.MAX_CHANNELS_PER_CATEGORY = 50
        
        # Cache cleanup
        self.category_cache: Dict[int, Dict[int, int]] = {}
        
        # Register events
        self.client.event(self.on_ready)
        self.client.event(self.on_error)

    async def on_ready(self):
        """Event handler for when the client is ready"""
        self.logger.info(f"Worker {self.client.user} is ready")
        self.is_ready.set()
        
        # Start background tasks
        self.check_channels.start()
        self.health_check.start()
        self.cache_cleanup.start()
        self.performance_monitor.start()

    async def on_error(self, event: str, *args, **kwargs):
        """Global error handler for all events"""
        self.logger.error(f"Error in event {event}: {args}", exc_info=True)

    def __del__(self):
        """Cleanup when worker is destroyed"""
        try:
            # Cancel all background tasks
            for task_name in ['check_channels', 'health_check', 'cache_cleanup', 'performance_monitor']:
                if hasattr(self, task_name):
                    task = getattr(self, task_name)
                    if task.is_running():
                        task.cancel()
            
            # Cleanup active operations
            for task in self.active_operations.values():
                if not task.done():
                    task.cancel()
            
            # Clear caches
            self.category_cache.clear()
            self.active_operations.clear()
            self.operation_times.clear()
            
        except Exception as e:
            self.logger.error(f"Error in worker cleanup: {e}", exc_info=True)

    async def start(self):
        """Start the worker with enhanced error handling"""
        try:
            if self.client.is_closed():
                self.client = discord.Client(intents=discord.Intents.all())
                self.client.event(self.on_ready)
                self.client.event(self.on_error)
            
            await self.client.start(self.token)
            
        except discord.LoginFailure as e:
            self.logger.error(f"Failed to login - invalid token: {e}", exc_info=True)
            raise
        except discord.HTTPException as e:
            self.logger.error(f"HTTP error during startup: {e}", exc_info=True)
            raise
        except Exception as e:
            self.logger.error(f"Failed to start worker: {e}", exc_info=True)
            raise

    async def stop(self):
        """Stop the worker with enhanced cleanup"""
        try:
            # Cancel background tasks first
            for task_name in ['check_channels', 'health_check', 'cache_cleanup', 'performance_monitor']:
                if hasattr(self, task_name):
                    task = getattr(self, task_name)
                    if task.is_running():
                        task.cancel()
            
            # Cancel active operations
            for task in self.active_operations.values():
                if not task.done():
                    task.cancel()
            
            # Clear caches
            self.category_cache.clear()
            self.active_operations.clear()
            self.operation_times.clear()
            
            # Close client connection
            if not self.client.is_closed():
                await self.client.close()
            
            self.logger.info("Worker stopped successfully")
            
        except Exception as e:
            self.logger.error(f"Error stopping worker: {e}", exc_info=True)
            # Still try to force close the client
            try:
                if not self.client.is_closed():
                    await self.client.close()
            except Exception:
                pass

    @tasks.loop(seconds=30)
    async def check_channels(self):
        try:
            for guild in self.client.guilds:
                await self.cleanup_empty_channels(guild)
        except Exception as e:
            self.logger.error(f"Error in channel check: {e}", exc_info=True)
            
    @tasks.loop(minutes=5)
    async def health_check(self):
        """Periodic health check to ensure worker is functioning properly"""
        try:
            # Check if client is connected
            if not self.client.is_ready():
                self.logger.warning("Worker client is not ready")
                self.health_check_failures += 1
            else:
                self.health_check_failures = 0
                
            # Check latency
            if self.client.latency > 1.0:  # Over 1 second latency
                self.logger.warning(f"High latency detected: {self.client.latency:.2f}s")
                
            # Check memory usage of caches
            if len(self.category_cache) > 10000:
                self.logger.warning("Category cache size is very large, consider cleanup")
                
            # If too many failures, attempt restart
            if self.health_check_failures >= self.MAX_HEALTH_CHECK_FAILURES:
                self.logger.error("Too many health check failures, attempting restart")
                await self.restart()
                
        except Exception as e:
            self.logger.error(f"Error in health check: {e}", exc_info=True)
            
    async def restart(self):
        """Attempt to restart the worker"""
        try:
            await self.stop()
            await asyncio.sleep(5)  # Wait a bit before restarting
            await self.start()
            self.logger.info("Worker restarted successfully")
        except Exception as e:
            self.logger.error(f"Failed to restart worker: {e}", exc_info=True)
            
    async def cleanup_empty_channels(self, guild: discord.Guild):
        """Clean up empty voice channels"""
        try:
            for channel in guild.voice_channels:
                if not channel.members:
                    try:
                        # Check if it's a voice master channel
                        if channel.id in self.active_operations:
                            await channel.delete()
                            self.logger.info(f"Deleted empty channel {channel.id} in guild {guild.id}")
                            if channel.id in self.active_operations:
                                del self.active_operations[channel.id]
                    except discord.NotFound:
                        # Channel was already deleted
                        if channel.id in self.active_operations:
                            del self.active_operations[channel.id]
                    except discord.Forbidden:
                        self.logger.warning(f"Missing permissions to delete channel {channel.id} in guild {guild.id}")
                    except Exception as e:
                        self.logger.error(f"Error deleting channel {channel.id} in guild {guild.id}: {e}")
                        
        except Exception as e:
            self.logger.error(f"Error in cleanup_empty_channels for guild {guild.id}: {e}", exc_info=True)

    async def update_category_cache(self, guild_id: int):
        """Update the cache for a specific guild"""
        guild = self.client.get_guild(guild_id)
        if not guild:
            return

        if guild_id not in self.category_cache:
            self.category_cache[guild_id] = {}

        for category in guild.categories:
            if category.name.startswith("Voice Calls"):
                self.category_cache[guild_id][category.id] = len(category.channels)

    async def get_or_create_suitable_category(self, guild: discord.Guild, join_to_create_category: discord.CategoryChannel) -> discord.CategoryChannel:
        """Get an existing category with space or create a new one"""
        await self.update_category_cache(guild.id)

        for category_id, channel_count in self.category_cache[guild.id].items():
            if channel_count < self.MAX_CHANNELS_PER_CATEGORY:
                category = guild.get_channel(category_id)
                if category:
                    return category

        new_category = await guild.create_category(
            name="Voice Calls",
            position=join_to_create_category.position + 1,
            reason="VoiceMaster: Created a new voice channel storage."
        )
        self.category_cache[guild.id][new_category.id] = 0
        return new_category

    @tasks.loop(minutes=5)
    async def performance_monitor(self):
        """Monitor memory usage and performance metrics"""
        try:
            process = psutil.Process()
            memory_info = process.memory_info()
            
            # Log memory usage
            logger.info(f"Memory Usage - RSS: {memory_info.rss / 1024 / 1024:.2f}MB, VMS: {memory_info.vms / 1024 / 1024:.2f}MB")
            
            # Log operation times
            for op_type, times in self.operation_times.items():
                if times:
                    avg_time = sum(times) / len(times)
                    max_time = max(times)
                    logger.info(f"{op_type} - Avg: {avg_time:.2f}s, Max: {max_time:.2f}s")
                    # Keep only last 100 measurements
                    self.operation_times[op_type] = times[-100:]

            # Check for memory leaks in caches
            cache_sizes = {
                "category_cache": sum(len(cats) for cats in self.category_cache.values()),
                "active_operations": len(self.active_operations)
            }
            logger.info(f"Cache sizes: {cache_sizes}")

            # Trigger garbage collection if needed
            if time.time() - self.last_gc_collection > self.gc_interval:
                collected = gc.collect()
                self.last_gc_collection = time.time()
                logger.info(f"Garbage collection: {collected} objects collected")

        except Exception as e:
            logger.error(f"Error in performance monitor: {e}", exc_info=True)

    @tasks.loop(minutes=15)
    async def cache_cleanup(self):
        """Clean up stale cache entries"""
        try:
            # Clean up category cache
            for guild_id in list(self.category_cache.keys()):
                guild = self.client.get_guild(guild_id)
                if not guild:
                    del self.category_cache[guild_id]
                    continue
                    
                # Remove invalid categories
                for cat_id in list(self.category_cache[guild_id].keys()):
                    if not guild.get_channel(cat_id):
                        del self.category_cache[guild_id][cat_id]

            # Clean up active operations
            current_time = time.time()
            stale_operations = []
            for channel_id, task in self.active_operations.items():
                if task.done() or task.cancelled():
                    stale_operations.append(channel_id)
                elif hasattr(task, 'start_time') and current_time - task.start_time > 300:  # 5 minutes timeout
                    task.cancel()
                    stale_operations.append(channel_id)
                    
            for channel_id in stale_operations:
                del self.active_operations[channel_id]

            logger.info(f"Cache cleanup completed - Removed {len(stale_operations)} stale operations")

        except Exception as e:
            logger.error(f"Error in cache cleanup: {e}", exc_info=True)

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[discord.VoiceChannel]:
        """Create a voice channel with performance tracking"""
        start_time = time.time()
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                return None

            member = guild.get_member(member_id)
            if not member:
                return None

            join_to_create_channel = await self.bot.db.fetchrow(
                "SELECT channel_id FROM voicemaster.configuration WHERE guild_id = $1",
                guild.id
            )
            if not join_to_create_channel:
                return None

            join_to_create_category = guild.get_channel(join_to_create_channel['channel_id']).category
            if not join_to_create_category:
                return None

            # Get or create suitable category using cache
            category = await self.get_or_create_suitable_category(guild, join_to_create_category)

            permission_overwrite = discord.PermissionOverwrite(
                view_channel=True,
                connect=True,
                manage_channels=True
            )

            channel = await category.create_voice_channel(
                name=name,
                reason=f"VoiceMaster: Created channel for {member}",
                position=category.channels[-1].position + 1 if category.channels else 0
            )

            # Update cache atomically
            if guild_id not in self.category_cache:
                self.category_cache[guild_id] = {}
            self.category_cache[guild_id][category_id] = len(category.channels)

            await channel.set_permissions(member, overwrite=permission_overwrite)

            if not channel:
                await member.move_to(None)
                return None

            # Store in database
            await self.bot.db.execute(
                """
                INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
                VALUES ($1, $2, $3)
                """,
                guild.id,
                channel.id,
                member_id
            )

            mainbot_send = self.bot.get_channel(channel.id)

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
            voice_embed.set_thumbnail(url=member.guild.icon)
            voice_embed.set_author(name=member.guild.name, icon_url=member.guild.icon)

            await mainbot_send.send(
                content=member.mention,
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
                value=f"{config.Emote.Interface.mute} — `Server Mute`",
                inline=False
            )
            booster_embed.set_thumbnail(url=member.guild.icon)
            booster_embed.set_author(name=member.guild.name, icon_url=member.guild.icon)
            
            await mainbot_send.send(
                embed=booster_embed,
                view=BoosterControlsView(self.bot)
            )

            await mainbot_send.send(
                content="# /late in status for screenshare & camera permissions"
            )

            # Move member to new channel
            if member.voice:
                try:
                    await member.move_to(channel)
                except Exception as e:
                    self.logger.error(f"Failed to move member to new channel: {e}")

            return channel

        except Exception as e:
            logger.error(f"Error creating voice channel: {e}", exc_info=True)
            return None
        finally:
            # Track operation time
            duration = time.time() - start_time
            self.operation_times["channel_creation"].append(duration)

    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
        """Delete a voice channel with performance tracking"""
        start_time = time.time()
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                self.logger.error(f"Could not find guild {guild_id} for channel deletion")
                return False

            channel = guild.get_channel(channel_id)
            if not channel or not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                self.logger.error(f"Could not find valid voice channel {channel_id} in guild {guild_id}")
                return False

            try:
                await channel.delete(reason="VoiceMaster: Channel deletion requested")
                self.logger.info(f"Successfully deleted channel {channel_id} in guild {guild_id}")
                
                # Update cache atomically
                if guild_id in self.category_cache and channel.category_id in self.category_cache[guild_id]:
                    self.category_cache[guild_id][channel.category_id] -= 1

                return True
            except discord.Forbidden:
                self.logger.error(f"Missing permissions to delete channel {channel_id} in guild {guild_id}")
                return False
            except discord.NotFound:
                self.logger.info(f"Channel {channel_id} in guild {guild_id} was already deleted")
                return True
            except Exception as e:
                self.logger.error(f"Failed to delete channel {channel_id} in guild {guild_id}: {e}")
                return False

        except Exception as e:
            self.logger.error(f"Error in delete_voice_channel for channel {channel_id} in guild {guild_id}: {e}")
            return False
        finally:
            # Track operation time
            duration = time.time() - start_time
            self.operation_times["channel_deletion"].append(duration)

    async def move_members(self, guild_id: int, source_channel_id: int, target_channel_id: Optional[int] = None, members: Optional[List[int]] = None) -> dict:
        """
        Move members between voice channels with enhanced error handling
        
        Args:
            guild_id: The guild ID
            source_channel_id: Source channel ID
            target_channel_id: Target channel ID (None to disconnect)
            members: List of member IDs to move (None to move all)
            
        Returns:
            dict: Results of the move operation
        """
        results = {
            "success": [],
            "failed": [],
            "not_found": [],
            "already_there": [],
            "no_permission": []
        }
        
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                self.logger.error(f"Guild {guild_id} not found")
                return results
                
            source_channel = guild.get_channel(source_channel_id)
            if not source_channel:
                self.logger.error(f"Source channel {source_channel_id} not found")
                return results
                
            target_channel = guild.get_channel(target_channel_id) if target_channel_id else None
            
            # Validate permissions
            if target_channel and not target_channel.permissions_for(guild.me).move_members:
                self.logger.warning(f"Missing move_members permission for target channel {target_channel_id}")
                results["no_permission"].append("target_channel")
                return results
                
            if not source_channel.permissions_for(guild.me).move_members:
                self.logger.warning(f"Missing move_members permission for source channel {source_channel_id}")
                results["no_permission"].append("source_channel")
                return results
            
            # Get members to move
            members_to_move = []
            if members:
                for member_id in members:
                    member = guild.get_member(member_id)
                    if not member:
                        results["not_found"].append(member_id)
                    elif member.voice and member.voice.channel == source_channel:
                        members_to_move.append(member)
                    elif member.voice and member.voice.channel == target_channel:
                        results["already_there"].append(member_id)
                    else:
                        results["not_found"].append(member_id)
            else:
                members_to_move = source_channel.members
            
            # Move members with rate limiting
            for member in members_to_move:
                try:
                    # Add small delay to prevent rate limits
                    await asyncio.sleep(0.5)
                    await member.move_to(target_channel)
                    results["success"].append(member.id)
                    
                    # Log successful move
                    self.logger.info(
                        f"Moved member {member.id} from {source_channel_id} to "
                        f"{target_channel_id if target_channel_id else 'disconnect'}"
                    )
                    
                except discord.Forbidden:
                    results["no_permission"].append(member.id)
                    self.logger.warning(f"Forbidden to move member {member.id}")
                except discord.HTTPException as e:
                    results["failed"].append(member.id)
                    self.logger.error(f"Failed to move member {member.id}: {e}")
                except Exception as e:
                    results["failed"].append(member.id)
                    self.logger.error(f"Unexpected error moving member {member.id}: {e}")
            
            return results
            
        except Exception as e:
            self.logger.error(f"Error in move_members: {e}", exc_info=True)
            return results

    async def cleanup_category_cache(self, guild_id: int, category_id: int):
        """Remove category from cache when it's deleted"""
        if guild_id in self.category_cache:
            self.category_cache[guild_id].pop(category_id, None)