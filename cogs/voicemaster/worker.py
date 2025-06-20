import discord
import asyncio
import logging
from typing import Optional, Dict, List
from discord.ext import tasks
from library.vital import VitalSuper

class VoiceMasterWorker:
    def __init__(self, token: str, bot: VitalSuper) -> None:
        self.token = token
        self.main_bot: VitalSuper = bot
        self.client = discord.Client(intents=discord.Intents.all())
        self.is_ready = asyncio.Event()
        self.active_operations: Dict[int, asyncio.Task] = {}
        self.logger = logging.getLogger("voicemaster.worker")
        
        @self.client.event
        async def on_ready():
            self.logger.info(f"Worker {self.client.user} is ready")
            self.is_ready.set()
            self.check_channels.start()

    async def start(self):
        try:
            await self.client.start(self.token)
        except Exception as e:
            self.logger.error(f"Failed to start worker: {e}")
            raise

    async def stop(self):
        try:
            self.check_channels.cancel()
            await self.client.close()
        except Exception as e:
            self.logger.error(f"Error stopping worker: {e}")

    @tasks.loop(seconds=30)
    async def check_channels(self):
        try:
            for guild in self.client.guilds:
                await self.cleanup_empty_channels(guild)
        except Exception as e:
            self.logger.error(f"Error in channel check: {e}")

    async def cleanup_empty_channels(self, guild: discord.Guild):
        try:
            channels = await self.main_bot.db.fetch(
                "SELECT channel_id FROM voicemaster.channels WHERE guild_id = $1",
                guild.id
            )
            
            for record in channels:
                channel_id = record['channel_id']
                channel = guild.get_channel(channel_id)
                
                if channel and isinstance(channel, (discord.VoiceChannel, discord.StageChannel)) and not channel.members:
                    try:
                        await channel.delete(reason="VoiceMaster: Channel cleanup - Empty channel")
                        await self.main_bot.db.execute(
                            "DELETE FROM voicemaster.channels WHERE channel_id = $1",
                            channel_id
                        )
                    except Exception as e:
                        self.logger.error(f"Failed to delete channel {channel_id}: {e}")

        except Exception as e:
            self.logger.error(f"Error in cleanup: {e}")

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[discord.VoiceChannel]:
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                return None

            category = guild.get_channel(category_id)
            if not category or not isinstance(category, discord.CategoryChannel):
                return None

            member = guild.get_member(member_id)
            if not member:
                return None
            
            if len(category.channels) == 0:
                await category.delete(
                    reason="Zero channels in the category."
                )

            # Check if category is full (Discord limit is 50 channels per category)
            if len(category.channels) >= 50:
                # Create new category with similar name
                new_category = await guild.create_category(
                    name=f"{category.name} 2",
                    position=category.position + 1,
                    reason="VoiceMaster: Created new category due to channel limit"
                )
                # Use the new category for channel creation
                category = new_category

                await self.main_bot.db.execute(
                    """
                    UPDATE voicemaster.configuration
                    SET category_id = $2
                    WHERE guild_id = $1
                    """,
                    guild.id,
                    new_category.id,
                )

            channel = await category.create_voice_channel(
                name=name,
                reason=f"VoiceMaster: Created channel for {member}"
            )

            # Move member to new channel
            if member.voice:
                try:
                    await member.move_to(channel)
                except Exception as e:
                    self.logger.error(f"Failed to move member to new channel: {e}")

            return channel

        except Exception as e:
            self.logger.error(f"Error creating voice channel: {e}")
            return None

    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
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

    async def move_member(self, guild_id: int, member_id: int, channel_id: Optional[int] = None) -> bool:
        try:
            guild = self.client.get_guild(guild_id)
            if not guild:
                return False

            member = guild.get_member(member_id)
            if not member or not member.voice:
                return False

            target_channel = None
            if channel_id is not None:
                channel = guild.get_channel(channel_id)
                if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                    target_channel = channel

            await member.move_to(target_channel)
            return True

        except Exception as e:
            self.logger.error(f"Error moving member: {e}")
            return False 