from __future__ import annotations

import asyncio
import logging
import contextlib
from datetime import timedelta
from typing import List, Optional, Union, Any, Dict, Set, TYPE_CHECKING, cast

import discord
from discord.ext import commands, tasks
from library.tools import ratelimiter, Bitrate, Region
from library import config
from library.tools.time import human_timedelta
from library.vital import VitalSuper
from library.utilities.context import VitalContext
from time import monotonic

from .interface import Interface
from .worker_manager import WorkerManager
from discord import (
    Embed, HTTPException, Message, RateLimited, VoiceState, Member, Role,
    Guild, VoiceChannel, CategoryChannel, TextChannel
)
from discord.ext.commands import (
    Greedy, BucketType, CommandError, CheckFailure, MissingPermissions,
    group, command, cooldown, has_permissions
)
from discord.utils import format_dt, utcnow
from asyncpg import Pool, Connection, Record

logger = logging.getLogger(__name__)

class VoiceMaster(commands.Cog):
    """Voice channel management cog"""
    
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.queue: asyncio.Queue = asyncio.Queue()
        self.locks: Dict[int, asyncio.Lock] = {}
        self.bot.add_view(Interface(bot))
        self.ratelimit_buckets: Dict[int, list] = {}
        self.moving_members: Dict[int, int] = {}
        self.automatic_role_bucket: Dict[int, float] = {}
        self.unmute_moves: Set[int] = set()
        
        # Initialize worker manager with tokens from config
        self.worker_manager = WorkerManager(bot, config.WORKER_TOKENS)

    async def cog_load(self) -> None:
        try:
            # Start worker manager
            await self.worker_manager.start()
            self.voicemaster_empty.start()
        except Exception as e:
            raise

    async def cog_unload(self) -> None:
        # Stop worker manager
        await self.worker_manager.stop()
        self.voicemaster_empty.cancel()

    @tasks.loop(seconds=10)
    async def voicemaster_empty(self):
        # This task is now handled by workers
        pass

    async def get_vc_role_id(self, guild_id: int) -> Optional[int]:
        """Get the voice channel role ID for a guild"""
        try:
            if not self.bot.db:
                return None
                
            result = await self.bot.db.fetchval(
                """
                SELECT in_vc_role FROM voicemaster.configuration WHERE guild_id = $1
                """,
                guild_id,
            )
            return cast(Optional[int], result)
        except Exception:
            return None

    async def _process_channel_creation(self, member: discord.Member, after: VoiceState, guild_id: int) -> None:
        try:
            if not self.bot.db:
                return
                
            configuration = await self.bot.db.fetchrow(
                """
                SELECT * FROM voicemaster.configuration 
                WHERE guild_id = $1
                """,
                guild_id,
            )

            if not configuration:
                return

            # Queue channel creation to worker
            channel_id = await self.worker_manager.create_voice_channel(
                guild_id=guild_id,
                member_id=member.id,
                category_id=configuration["category_id"],
                name=f"{member.display_name}'s channel"
            )

            # Store channel info in database if creation was successful
            if channel_id:
                await self.bot.db.execute(
                    """
                    INSERT INTO voicemaster.channels (
                        channel_id,
                        guild_id,
                        owner_id
                    ) VALUES ($1, $2, $3)
                    """,
                    channel_id,
                    guild_id,
                    member.id
                )

        except Exception as e:
            logger.error(f"Error in _process_channel_creation: {e}")
            return

    @commands.Cog.listener("on_voice_state_update")
    async def handle_voice_join_create(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        if not after.channel:
            return

        try:
            if not self.bot.db:
                return
                
            configuration = await self.bot.db.fetchrow(
                """
                SELECT * FROM voicemaster.configuration 
                WHERE guild_id = $1 AND join_to_create = $2
                """,
                member.guild.id,
                after.channel.id,
            )

            if configuration:
                await self._process_channel_creation(member, after, member.guild.id)

        except Exception:
            return

    @commands.Cog.listener("on_voice_state_update")
    async def handle_channel_removal(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        if not before.channel:
            return

        try:
            if not self.bot.db:
                return
                
            channel_info = await self.bot.db.fetchrow(
                """
                SELECT channel_id FROM voicemaster.channels 
                WHERE channel_id = $1
                """,
                before.channel.id,
            )

            if channel_info and before.channel and not before.channel.members:
                # First remove from database to prevent race conditions
                await self.bot.db.execute(
                    """
                    DELETE FROM voicemaster.channels 
                    WHERE channel_id = $1
                    """,
                    before.channel.id
                )
                
                # Then queue channel deletion to worker
                await self.worker_manager.delete_voice_channel(
                    guild_id=member.guild.id,
                    channel_id=before.channel.id
                )

        except Exception as e:
            logger.error(f"Error in remove_channel: {e}")
            return
        
    async def _process_channel_deletion(self, channel: discord.VoiceChannel) -> None:
        try:
            if not self.bot.db:
                return

            # Delete channel from database
            deleted = await self.bot.db.fetchval(
                """
                DELETE FROM voicemaster.channels
                WHERE channel_id = $1
                RETURNING owner_id
                """,
                channel.id
            )

            if deleted:
                # Queue channel deletion to worker
                await self.worker_manager.delete_voice_channel(
                    guild_id=channel.guild.id,
                    channel_id=channel.id
                )

        except Exception as e:
            logger.error(f"Error deleting channel {channel.id}: {e}", exc_info=True)
            return
        
    @command(name="setup")
    @has_permissions(manage_guild=True)
    @cooldown(1, 30, BucketType.guild)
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

        category = await ctx.guild.create_category("Voice Channels")
        interface = await category.create_text_channel("interface")
        channel = await category.create_voice_channel("Join to Create")

        embed = Embed(
            color=config.Color.default,
            title="VoiceMaster Interface",
            description="Click the buttons below to control your voice channel",
        )
        embed.set_author(
            name=ctx.guild.name,
            icon_url=ctx.guild.icon,
        )
        embed.set_thumbnail(url=self.bot.user.display_avatar)

        embed.add_field(
            name="**Button Usage**",
            value=(
                f"{config.Emote.Interface.lock} — [`Lock`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.unlock} — [`Unlock`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.ghost} — [`Ghost`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.reveal} — [`Reveal`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.claim} — [`Claim`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.disconnect} — [`Disconnect`]({config.support_server}) a member\n"
                f"{config.Emote.Interface.activity} — [`Start`]({config.support_server}) a new voice channel activity\n"
                f"{config.Emote.Interface.information} — [`View`]({config.support_server}) channel information\n"
                f"{config.Emote.Interface.increase} — [`Increase`]({config.support_server}) the user limit\n"
                f"{config.Emote.Interface.decrease} — [`Decrease`]({config.support_server}) the user limit\n"
            ),
        )

        await interface.send(
            embed=embed,
            view=Interface(self.bot),
        )

        await self.bot.db.execute(
            """
            INSERT INTO voicemaster.configuration (
                guild_id,
                category_id,
                interface_id,
                channel_id
            ) VALUES ($1, $2, $3, $4)
            """,
            ctx.guild.id,
            category.id,
            interface.id,
            channel.id,
        )

        return await ctx.approve(
            "Finished setting up the **VoiceMaster** channels. A category and two channels have been created, you can move the channels or rename them if you want."
        )
    

    @commands.Cog.listener("on_voice_state_update")
    async def on_voice_join_create(self, member: discord.Member, before: VoiceState, after: VoiceState) -> None:
        if not self.bot.db:
            return

        # Skip if not joining a channel or moving within same channel
        if not after.channel or (before and before.channel == after.channel):
            return

        try:
            # Check configuration
            configuration = await self.bot.db.fetchrow(
                """
                SELECT * FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                member.guild.id,
            )

            if not configuration or configuration.get("channel_id") != after.channel.id:
                return

            # Apply rate limit
            if retry_after := ratelimiter(
                "voicemaster:create",
                key=member,
                rate=1, 
                per=10,
            ):
                try:
                    await member.move_to(None)
                except discord.HTTPException:
                    pass
                return

            # Queue channel creation to worker
            await self._process_channel_creation(member, after, member.guild.id)

            # Handle role assignment if configured
            if role_id := configuration.get("role_id"):
                if role := member.guild.get_role(role_id):
                    if role not in member.roles:
                        try:
                            await member.add_roles(
                                role,
                                reason="VoiceMaster: Gave the owner the default role"
                            )
                        except Exception:
                            pass

        except Exception as e:
            logger.error(f"Error in voice join handler: {e}", exc_info=True)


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
        now = asyncio.get_event_loop().time()
        bucket = self.ratelimit_buckets.get(guild_id, [])

        bucket = [ts for ts in bucket if ts > now - per]

        if len(bucket) >= rate:
            retry_after = bucket[0] + per - now
            return retry_after
        
        bucket.append(now)
        self.ratelimit_buckets[guild_id] = bucket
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

    async def send_interface(self, channel: discord.VoiceChannel, member: discord.Member):
        embed = Embed(
            color=config.Color.default,
            title="Voice Controls",
            description="Click the buttons below to control your voice channel.",
        )
        embed.set_author(name=member.guild.name, icon_url=member.guild.icon)
        embed.set_thumbnail(url=self.bot.user.display_avatar)
        embed.add_field(
            name="**Button Usage**",
            value=(
                f"{config.Emote.Interface.lock} — [`Lock`]({config.support_server})\n"
                f"{config.Emote.Interface.unlock} — [`Unlock`]({config.support_server})\n"
                f"{config.Emote.Interface.ghost} — [`Ghost (Disabled)`]({config.support_server})\n"
                f"{config.Emote.Interface.reveal} — [`Reveal (Disabled)`]({config.support_server})\n"
                f"{config.Emote.Interface.claim} — [`Claim (Disabled)`]({config.support_server})\n"
                f"{config.Emote.Interface.disconnect} — [`Disconnect`]({config.support_server})\n"
                f"{config.Emote.Interface.activity} — [`Start`]({config.support_server})\n"
                f"{config.Emote.Interface.information} — [`View`]({config.support_server})\n"
                f"{config.Emote.Interface.increase} — [`Increase`]({config.support_server})\n"
                f"{config.Emote.Interface.decrease} — [`Decrease`]({config.support_server})"
            ),
        )
        embed.set_footer(
            text=f"Vital Music, providing High Quality music 24/7."
        )

        try:
            await channel.send(content=member.mention, embed=embed, view=Interface(self.bot))
        except discord.HTTPException as e:
            print(f"Error sending interface message: {e}")

    async def manage_role(self, member: discord.Member, role_id: int):
        if not role_id:
            return

        role = member.guild.get_role(role_id)
        if role and role not in member.roles:
            try:
                await member.add_roles(role, reason=f"Vital Voicemaster: Given owner role to {member.name} ({member.id})")
            except discord.HTTPException as e:
                print(f"Error adding role to member: {e}")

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

                # await self.bot.db.execute(
                #    """
                #    INSERT INTO voicemaster.leaderboard (guild_id, user_id, total_voice_time)
                #    VALUES ($1, $2, $3)
                #    ON CONFLICT (guild_id, user_id)
                #    DO UPDATE SET total_voice_time = leaderboard.total_voice_time + $3
                #    """,
                #    guild_id,
                #    user_id,
                #    duration
                #)
                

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