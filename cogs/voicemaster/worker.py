import discord
import asyncio
import logging
import time
import psutil
import gc
import sys
import traceback
from typing import Optional, Dict, List, Set
from discord.ext import tasks
from library.vital import VitalSuper
from library import config
from .interface import BoosterControlsView, VoiceControlsView
from collections import defaultdict

# Enhanced logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class VoiceMasterWorker:
    def __init__(self, token: str, bot) -> None:
        self.token = token
        self.bot = bot
        self.client = discord.Client(intents=discord.Intents.all())
        self.is_ready = asyncio.Event()
        self.active_operations: Dict[int, asyncio.Task] = {}
        self.logger = logging.getLogger("voicemaster.worker")
        self.lock = asyncio.Lock()
        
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
        
        # Enhanced error tracking
        self.error_counts: Dict[str, int] = defaultdict(int)
        self.last_errors: Dict[str, List[tuple]] = defaultdict(list)
        self.error_threshold = 10
        self.error_window = 300  # 5 minutes
        
        # Cache cleanup
        self.category_cache: Dict[int, Dict[int, int]] = {}
        
        # Setup logging
        self._setup_logging()
        
        @self.client.event
        async def on_ready():
            self.is_ready.set()
            self.logger.info(f"Worker {self.client.user} is ready")
            
            # Start background tasks
            self.cache_cleanup.start()

    def _setup_logging(self):
        """Setup enhanced logging for the worker"""
        # Create formatters and handlers
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s'
        )
        
        # File handler for debug+ logs
        debug_handler = logging.FileHandler('logs/voicemaster_worker_debug.log')
        debug_handler.setLevel(logging.DEBUG)
        debug_handler.setFormatter(formatter)
        
        # File handler for errors
        error_handler = logging.FileHandler('logs/voicemaster_worker_error.log')
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(formatter)
        
        # Add handlers to logger
        self.logger.addHandler(debug_handler)
        self.logger.addHandler(error_handler)
        
    def track_error(self, error_type: str, error: Exception, context: dict = None):
        """Track error occurrences with context"""
        try:
            current_time = time.time()
            
            # Clean up old errors
            self.last_errors[error_type] = [
                (t, e, c) for t, e, c in self.last_errors[error_type]
                if current_time - t < self.error_window
            ]
            
            # Add new error
            self.last_errors[error_type].append((current_time, error, context or {}))
            self.error_counts[error_type] += 1
            
            # Check if threshold exceeded
            if len(self.last_errors[error_type]) >= self.error_threshold:
                self.logger.critical(
                    f"Error threshold exceeded for {error_type}. "
                    f"Last error: {error}. Context: {context}"
                )
                
                # Trigger health check
                self.health_check_failures += 1
                
        except Exception as e:
            self.logger.error(f"Error in error tracking: {e}", exc_info=True)
            
    @tasks.loop(minutes=5)
    async def cache_cleanup(self):
        """Clean up old cache entries and optimize memory usage"""
        try:
            # Clean up category cache
            for guild_id in list(self.category_cache.keys()):
                guild = self.client.get_guild(guild_id)
                if not guild:
                    del self.category_cache[guild_id]
                    continue
                    
                for cat_id in list(self.category_cache[guild_id].keys()):
                    if not guild.get_channel(cat_id):
                        del self.category_cache[guild_id][cat_id]
                        
                # Remove empty guild entries
                if not self.category_cache[guild_id]:
                    del self.category_cache[guild_id]

            # Clean up active operations
            current_time = time.time()
            stale_operations = []
            for channel_id, task in self.active_operations.items():
                if task.done() or task.cancelled():
                    stale_operations.append(channel_id)
                elif hasattr(task, 'created_at') and current_time - task.created_at > 300:  # 5 minutes timeout
                    task.cancel()
                    stale_operations.append(channel_id)
                    logger.warning(f"Operation timed out for channel {channel_id}")
                    
            for channel_id in stale_operations:
                del self.active_operations[channel_id]

            # Perform garbage collection if memory usage is high
            process = psutil.Process()
            memory_info = process.memory_info()
            memory_percent = process.memory_percent()
            
            if memory_percent > 80:  # High memory usage
                gc.collect()
                logger.warning(f"High memory usage detected ({memory_percent:.1f}%), performed garbage collection")
                
            # Log cache stats
            logger.info(
                f"Cache cleanup completed - "
                f"Removed {len(stale_operations)} stale operations, "
                f"Categories cached: {sum(len(cats) for cats in self.category_cache.values())}, "
                f"Memory usage: {memory_info.rss / 1024 / 1024:.1f}MB"
            )

        except Exception as e:
            logger.error(f"Error in cache cleanup: {e}", exc_info=True)

    async def on_ready(self):
        """Handle client ready event"""
        try:
            self.is_ready.set()
            logger.info(f"Worker {self.client.user} is ready")
            
            # Start background tasks
            self.cache_cleanup.start()
            self.clean_empty_channels.start()
            
        except Exception as e:
            logger.error(f"Error in on_ready: {e}", exc_info=True)

    async def on_error(self, event: str, *args, **kwargs):
        """Enhanced global error handler for all events"""
        try:
            error = sys.exc_info()[1]
            if not error:
                return
                
            context = {
                "event": event,
                "args": args,
                "kwargs": kwargs,
                "guild_id": getattr(args[0], "guild_id", None) if args else None
            }
            
            # Track error
            if isinstance(error, Exception):
                self.track_error(f"event_{event}", error, context)
            
            # Log error with context
            self.logger.error(
                f"Error in event {event}: {error}\n"
                f"Context: {context}\n"
                f"Traceback: {''.join(traceback.format_tb(sys.exc_info()[2]))}"
            )
            
            # Handle specific error types
            if isinstance(error, discord.Forbidden):
                self.logger.warning(f"Missing permissions in guild {context.get('guild_id')}")
            elif isinstance(error, discord.NotFound):
                self.logger.info(f"Resource not found in guild {context.get('guild_id')}")
            elif isinstance(error, discord.HTTPException):
                if error.code == 429:  # Rate limited
                    self.logger.warning(f"Rate limited in guild {context.get('guild_id')}")
                else:
                    self.logger.error(f"HTTP error in guild {context.get('guild_id')}: {error.text}")
                    
        except Exception as e:
            self.logger.error(f"Error in error handler: {e}", exc_info=True)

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
            self.clean_empty_channels.cancel()
            self.active_operations.clear()
            self.operation_times.clear()
            
        except Exception as e:
            self.logger.error(f"Error in worker cleanup: {e}", exc_info=True)

    async def start(self):
        """Start the worker client"""
        try:
            await self.client.start(self.token)
        except Exception as e:
            logger.error(f"Failed to start worker: {e}", exc_info=True)
            raise

    async def stop(self):
        """Stop the worker client"""
        try:
            await self.client.close()
        except Exception as e:
            logger.error(f"Error stopping worker: {e}", exc_info=True)
            
    async def check_channels(self):
        try:
            for guild in self.client.guilds:
                await self.cleanup_empty_channels(guild)
        except Exception as e:
            self.logger.error(f"Error in channel check: {e}", exc_info=True)
            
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

    @tasks.loop(seconds=15)
    async def clean_empty_channels(self):
        """Clean up empty voice channels every 15 seconds"""
        try:
            for guild in self.client.guilds:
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
            self.logger.error(f"Error in cleanup_empty_channels: {e}", exc_info=True)
            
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
        """Update the cache for a specific guild with optimizations"""
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                return

            if guild_id not in self.category_cache:
                self.category_cache[guild_id] = {}

            # Update cache with current state
            current_categories = {}
            for category in guild.categories:
                if category.name.startswith("Voice Calls"):
                    current_categories[category.id] = len(category.channels)
                    
            # Update cache efficiently
            self.category_cache[guild_id] = current_categories
            
            # Log cache update
            logger.debug(f"Updated category cache for guild {guild_id}: {len(current_categories)} categories")
            
        except Exception as e:
            logger.error(f"Error updating category cache: {e}", exc_info=True)
            
    async def get_or_create_suitable_category(self, guild: discord.Guild, join_to_create_category: discord.CategoryChannel) -> discord.CategoryChannel:
        """Get an existing category with space or create a new one with optimizations"""
        try:
            await self.update_category_cache(guild.id)
            
            # First try to find a category with space
            for category_id, channel_count in self.category_cache[guild.id].items():
                if channel_count < self.MAX_CHANNELS_PER_CATEGORY:
                    if category := guild.get_channel(category_id):
                        # Verify actual channel count
                        actual_count = len(category.channels)
                        if actual_count < self.MAX_CHANNELS_PER_CATEGORY:
                            # Update cache with actual count
                            self.category_cache[guild.id][category_id] = actual_count
                            return category
                        else:
                            # Update cache with actual count
                            self.category_cache[guild.id][category_id] = actual_count

            # Create new category if needed
            try:
                new_category = await guild.create_category(
                    name="Voice Calls",
                    position=join_to_create_category.position + 1,
                    reason="VoiceMaster: Created new voice channel category"
                )
                
                # Update cache
                self.category_cache[guild.id][new_category.id] = 0
                
                # Copy permissions from original category
                await new_category.edit(
                    overwrites=join_to_create_category.overwrites,
                    reason="VoiceMaster: Copying permissions from original category"
                )
                
                return new_category
                
            except discord.Forbidden:
                logger.error(f"Missing permissions to create category in guild {guild.id}")
                return join_to_create_category
            except discord.HTTPException as e:
                logger.error(f"Failed to create category in guild {guild.id}: {e}")
                return join_to_create_category
                
        except Exception as e:
            logger.error(f"Error in get_or_create_suitable_category: {e}", exc_info=True)
            return join_to_create_category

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

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[discord.VoiceChannel]:
        """Create a voice channel in the specified guild and category"""
        try:
            # Use cached guild if available
            guild = self.client.get_guild(guild_id)
            if not guild:
                logger.error(f"Guild {guild_id} not found")
                return None
                
            # Use cached category if available
            category = guild.get_channel(category_id)
            if not category:
                logger.error(f"Category {category_id} not found in guild {guild_id}")
                return None
                
            # Use cached member if available
            member = guild.get_member(member_id)
            if not member:
                # Try fetching member if not in cache
                try:
                    member = await guild.fetch_member(member_id)
                except discord.NotFound:
                    logger.error(f"Member {member_id} not found in guild {guild_id}")
                    return None
                except Exception as e:
                    logger.error(f"Error fetching member {member_id}: {e}")
                    return None
                    
            # Set up permissions with optimized overwrites
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    connect=True,
                    view_channel=True,
                    speak=True
                ),
                member: discord.PermissionOverwrite(
                    connect=True,
                    view_channel=True,
                    manage_channels=True,
                    manage_permissions=True,
                    move_members=True,
                    mute_members=True,
                    stream=True,
                    speak=True
                ),
                guild.me: discord.PermissionOverwrite(
                    connect=True,
                    view_channel=True,
                    manage_channels=True,
                    move_members=True
                )
            }
            
            # Create channel with optimized settings
            try:
                async with self.lock:  # Use lock for channel creation
                    channel = await guild.create_voice_channel(
                        name=name,
                        category=category,
                        overwrites=overwrites,
                        bitrate=guild.bitrate_limit,
                        user_limit=0,
                        position=category.channels[-1].position + 1 if category.channels else 0,
                        reason=f"VoiceMaster: Created voice channel for {member.display_name}"
                    )
                    
                    # Update category cache
                    if guild_id in self.category_cache:
                        if category_id in self.category_cache[guild_id]:
                            self.category_cache[guild_id][category_id] += 1
                            
                    logger.info(f"Created voice channel {channel.id} in guild {guild_id} for {member_id}")
                    return channel
                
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

                await channel.send(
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
                booster_embed.add_field(
                    name="Note",
                    value="/late in status for screenshare & camera permissions",
                    inline=False
                )
                booster_embed.set_thumbnail(url=ctx.guild.icon)
                booster_embed.set_author(name=ctx.guild.name, icon_url=ctx.guild.icon)
                
                # Send booster controls
                await channel.send(
                    embed=booster_embed,
                    view=BoosterControlsView(self.bot)
                )
                    
            except discord.Forbidden:
                logger.error(f"Missing permissions to create channel in guild {guild_id}")
                return None
            except discord.HTTPException as e:
                if e.code == 30013:  # Max channels in category
                    logger.warning(f"Category {category_id} is full")
                    return None
                logger.error(f"Failed to create channel in guild {guild_id}: {e}")
                return None
                
        except Exception as e:
            logger.error(f"Error creating voice channel: {e}", exc_info=True)
            return None
            
    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
        """Delete a voice channel in the specified guild with enhanced cleanup"""
        try:
            # Use cached guild if available
            guild = self.client.get_guild(guild_id)
            if not guild:
                logger.error(f"Guild {guild_id} not found")
                return False
                
            # Use cached channel if available
            channel = guild.get_channel(channel_id)
            if not channel:
                logger.info(f"Channel {channel_id} already deleted from guild {guild_id}")
                return True  # Consider it a success if channel is already gone
                
            # Move members to AFK channel if available
            if channel.members and guild.afk_channel and guild.afk_channel != channel:
                try:
                    move_tasks = []
                    for member in channel.members:
                        move_tasks.append(member.move_to(guild.afk_channel))
                    if move_tasks:
                        await asyncio.gather(*move_tasks, return_exceptions=True)
                except Exception as e:
                    logger.warning(f"Failed to move members to AFK channel: {e}")
            
            # Delete the channel
            try:
                async with self.lock:
                    await channel.delete(reason="VoiceMaster: Channel cleanup")
                    
                    # Update category cache
                    if guild_id in self.category_cache:
                        category_id = channel.category_id if channel.category else None
                        if category_id and category_id in self.category_cache[guild_id]:
                            self.category_cache[guild_id][category_id] = max(0, self.category_cache[guild_id][category_id] - 1)
                    
                    # Remove from active operations
                    self.active_operations.pop(channel_id, None)
                    
                    logger.info(f"Deleted voice channel {channel_id} in guild {guild_id}")
                    return True
                    
            except discord.NotFound:
                logger.info(f"Channel {channel_id} was already deleted")
                return True
            except discord.Forbidden:
                logger.error(f"Missing permissions to delete channel {channel_id}")
                return False
            except discord.HTTPException as e:
                if e.code == 429:  # Rate limited
                    logger.warning(f"Rate limited while deleting channel {channel_id}")
                    await asyncio.sleep(2)  # Add delay before retry
                    return await self.delete_voice_channel(guild_id, channel_id)
                logger.error(f"Failed to delete channel {channel_id}: {e}")
                return False
                
        except Exception as e:
            logger.error(f"Error deleting voice channel: {e}", exc_info=True)
            return False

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
                logger.error(f"Guild {guild_id} not found")
                return results
                
            source_channel = guild.get_channel(source_channel_id)
            if not source_channel:
                logger.error(f"Source channel {source_channel_id} not found")
                return results
                
            target_channel = guild.get_channel(target_channel_id) if target_channel_id else None
            
            # Validate permissions
            if target_channel and not target_channel.permissions_for(guild.me).move_members:
                logger.warning(f"Missing move_members permission for target channel {target_channel_id}")
                results["no_permission"].append("target_channel")
                return results
                
            if not source_channel.permissions_for(guild.me).move_members:
                logger.warning(f"Missing move_members permission for source channel {source_channel_id}")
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
                    logger.info(
                        f"Moved member {member.id} from {source_channel_id} to "
                        f"{target_channel_id if target_channel_id else 'disconnect'}"
                    )
                    
                except discord.Forbidden:
                    results["no_permission"].append(member.id)
                    logger.warning(f"Forbidden to move member {member.id}")
                except discord.HTTPException as e:
                    results["failed"].append(member.id)
                    logger.error(f"Failed to move member {member.id}: {e}")
                except Exception as e:
                    results["failed"].append(member.id)
                    logger.error(f"Unexpected error moving member {member.id}: {e}")
            
            return results
            
        except Exception as e:
            logger.error(f"Error in move_members: {e}", exc_info=True)
            return results

    async def cleanup_category_cache(self, guild_id: int, category_id: int):
        """Remove category from cache when it's deleted"""
        if guild_id in self.category_cache:
            self.category_cache[guild_id].pop(category_id, None)