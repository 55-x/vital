"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
import asyncio
from discord import Embed, HTTPException, Message, RateLimited, VoiceState
from discord.ext.commands import (
    Greedy,
    BucketType,
    Cog,
    CommandError,
    cooldown,
    group,
    has_permissions,
    command,
    CheckFailure,
    MissingPermissions
)
from discord.utils import format_dt, utcnow
from discord.ext import commands, tasks

from datetime import timedelta
from library.tools import ratelimiter, Bitrate, Region
from library import config
from library.vital import VitalSuper
from library.utilities.context import VitalContext
from typing import List
from time import monotonic

from .interface import Interface

class VoiceMaster(Cog):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.queue = asyncio.Queue()
        self.locks: dict[int, asyncio.Lock] = {}
        self.bot.loop.create_task(self.channel_creation_worker())
        self.bot.add_view(Interface(bot))
        self.moving_members = {}

    async def cog_load(self) -> None:
        self.leaderboard_sync.start()
        self.adjust_voice_calls.start()
        schedule_deletion: List[int] = []

        for row in await self.bot.db.fetch("SELECT channel_id FROM voicemaster.channels"):
            channel_id: int = row.get("channel_id")
            channel = self.bot.get_channel(channel_id)

            if not channel or not channel.members:
                try:
                    if channel:
                        await channel.delete(reason="Vital Voicemaster: Flushing empty voice channels")
                except HTTPException:
                    pass
                schedule_deletion.append(channel_id)

        if schedule_deletion:
            await self.bot.db.executemany(
                "DELETE FROM voicemaster.channels WHERE channel_id = $1",
                [(cid,) for cid in schedule_deletion]
            )

    @tasks.loop(seconds=10)
    async def adjust_voice_calls(self):
        """
        Adjust voice channels based on:
        - Member count (highest priority)
        - Streaming/camera activity
        - Active vs muted members
        - Private channels at bottom
        """
        
        guild = await self.bot.db.fetch(
            """SELECT guild_id, category_id FROM voicemaster.configuration"""
        )

        sorting = await self.bot.db.fetch(
            """
            SELECT guild_id, category_id FROM voicemaster.sorting
            """
        )

        voice_channels = await self.bot.db.fetch(
            """
            SELECT guild_id, channel_id FROM voicemaster.channels
            """
        )
        
        for record in guild:
            guild = self.bot.get_guild(record["guild_id"])
            if not guild:
                continue

            guild_sorting = next((s for s in sorting if s["guild_id"] == record["guild_id"]), None)
            if not guild_sorting:
                continue

            guild_channels = [
                channel for channel in voice_channels 
                if channel["guild_id"] == record["guild_id"]
            ]
            
            public_channels = []
            private_channels = []
            
            for channel_data in guild_channels:
                channel = self.bot.get_channel(channel_data["channel_id"])
                if not channel:
                    await self.bot.db.execute(
                        """DELETE FROM voicemaster.channels WHERE channel_id = $1""",
                        channel_data["channel_id"]
                    )
                    continue

                total_members = len(channel.members)
                active_members = sum(
                    1 for member in channel.members 
                    if not (member.voice.self_deaf or member.voice.self_mute)
                )
                streaming_members = sum(
                    1 for member in channel.members
                    if member.voice.self_stream or member.voice.self_video
                )
                
                activity_ratio = active_members / total_members if total_members > 0 else 0
                
                if total_members == 0:
                    score = 0
                elif activity_ratio < 0.3:
                    score = -1
                else:
                    score = (streaming_members * 5) + (active_members * 3) + total_members

                is_private = channel.user_limit > 0 or not channel.overwrites_for(guild.default_role).view_channel
                
                channel_info = {
                    'channel': channel,
                    'score': score,
                    'total_members': total_members,
                    'active_members': active_members,
                    'streaming_members': streaming_members,
                    'activity_ratio': activity_ratio
                }
                
                if is_private:
                    private_channels.append(channel_info)
                else:
                    public_channels.append(channel_info)

            # Sort public channels by member count first, then by score
            public_channels.sort(key=lambda x: (x['total_members'], x['score'], x['streaming_members']), reverse=True)
            # Sort private channels by member count
            private_channels.sort(key=lambda x: (x['total_members'], x['score'], x['streaming_members']), reverse=True)

            try:
                category = guild.get_channel(guild_sorting["category_id"])
                if not category:
                    continue

                position = category.position + 1
                
                # Position public channels first
                for channel_data in public_channels:
                    channel = channel_data['channel']
                    if channel.position != position:
                        try:
                            if retry_after := ratelimiter(bucket="voicemaster:sorting", key=guild, rate=2, per=3):
                                try:
                                    return
                                except HTTPException:
                                    pass
                                return

                            if retry_after:
                                print(f"Ratelimited sorting update for guild {guild.id}. Retrying in {retry_after:.2f} seconds.")
                                return
                            
                            print(f"Moved {channel} to {position}")
                            
                            await channel.edit(
                                position=position,
                                reason=f"🔓 Members: {channel_data['total_members']}, "
                                    f"Streaming: {channel_data['streaming_members']}, "
                                    f"Active: {channel_data['active_members']} "
                                    f"(Activity: {channel_data['activity_ratio']:.2%})"
                            )
                        except discord.HTTPException:
                            continue
                    position += 1

                # Position private channels at bottom
                for channel_data in private_channels:
                    channel = channel_data['channel']
                    if channel.position != position:
                        try:
                            await channel.edit(
                                position=position,
                                reason=f"🔒 Private | Members: {channel_data['total_members']}, "
                                    f"Streaming: {channel_data['streaming_members']}, "
                                    f"Active: {channel_data['active_members']}"
                            )
                        except discord.HTTPException:
                            continue
                    position += 1

            except discord.HTTPException:
                continue

    @tasks.loop(seconds=10)
    async def leaderboard_sync(self):
        """
        Automatically update the voice leaderboard.  Ratelimited to prevent spamming edits.
        """
        guilds = await self.bot.db.fetch(
            "SELECT guild_id, leaderboard_channel_id, leaderboard_message_id FROM voicemaster.configuration"
        )

        for record in guilds:
            guild = self.bot.get_guild(record["guild_id"])
            if not guild:
                continue

            leaderboard_channel = guild.get_channel(record["leaderboard_channel_id"])
            if not leaderboard_channel:
                continue

            try:
                message = await leaderboard_channel.fetch_message(record["leaderboard_message_id"])
            except (discord.NotFound, discord.Forbidden):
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
                description = "No voice activity found yet."
            else:
                lines = []
                row_id = 0
                for index, row in enumerate(rows, start=1):
                    member = guild.get_member(row["user_id"])
                    if member not in guild.members:
                        await self.bot.db.execute(
                            """
                            DELETE FROM voicemaster.leaderboard WHERE user_id = $1
                            """,
                            row["user_id"]
                        )
                        continue

                    row_id += 1
                    name = member.display_name if member else f"<@{row['user_id']}>"
                    time_str = str(timedelta(seconds=row["total_voice_time"]))
                    
                    if row_id == 1:
                        nt = f"`👑`: "
                    else:
                        nt = f"`#{row_id}`: "
                    lines.append(f"{nt}**[{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")
                
                description = "\n".join(lines)

            if not rows:
                bucket = f"voicemaster:leaderboard:no_rows"
            else:
                bucket = f"voicemaster:leaderboard"
            
            if retry_after := ratelimiter(bucket=bucket, key=guild, rate=2, per=10):
                try:
                    await member.move_to(member.voice.channel)
                except HTTPException:
                    pass
                return

            if retry_after:
                print(f"Ratelimited leaderboard update for guild {guild.id}. Retrying in {retry_after:.2f} seconds.")
                return

            embed = discord.Embed(
                title="Voice Leaderboard - Top 10",
                description=description,
                color=config.Color.default
            )

            if guild.icon:
                embed.set_author(
                    name=guild.name,
                    icon_url=guild.icon
                )

            try:
                await message.edit(embed=embed)
            except discord.HTTPException as e:
                print(f"Failed to edit message in guild {guild.id}: {e}")

    @Cog.listener("on_voice_state_update")
    async def create_channel(self, member: discord.Member, before: VoiceState, after: VoiceState):
        if after.channel and (not before or before.channel != after.channel):
            await self.queue.put((member, after))

    async def channel_creation_worker(self):
        while True:
            member, after = await self.queue.get()
            try:
                lock = self.locks.setdefault(member.id, asyncio.Lock())
                async with lock:
                    await self._handle_channel_creation(member, after)
            except Exception as e:
                print(f"[VoiceMaster] Channel creation error for {member}: {e}")
            await asyncio.sleep(1)

    async def _handle_channel_creation(self, member: discord.Member, after: VoiceState):
        if not after.channel:
            return

        configuration = await self.bot.db.fetchrow(
            "SELECT * FROM voicemaster.configuration WHERE guild_id = $1",
            member.guild.id,
        )
        if not configuration or configuration.get("channel_id") != after.channel.id:
            return
        
        if after.channel.id == configuration.get("unmute_channel_id"):
            return
        
        if retry_after := ratelimiter("voicemaster:create", key=member, rate=2, per=3):
            try:
                await member.move_to(member.voice.channel)
            except HTTPException:
                pass
            return
        
        if len(after.channel.members) > 25:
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
            except discord.HTTPException:
                pass

        bitrate = await self.bot.db.fetchval(
            """
            SELECT bitrate FROM voicemaster.configuration WHERE guild_id = $1
            """,
            member.guild.id
        )
        if not bitrate:
            bitrate = member.guild.bitrate_limit

        region = await self.bot.db.fetchval(
            """
            SELECT region FROM voicemaster.configuration WHERE guild_id = $1
            """,
            member.guild.id
        )
        if not region:
            region = "us-central"

        channel = await member.guild.create_voice_channel(
            name=f"{member.display_name}'s channel",
            category=member.guild.get_channel(configuration.get("category_id")) or after.channel.category,
            reason=f"Vital Voicemaster: Created a voice channel for {member}",
            bitrate=int(bitrate),
            rtc_region=region
        )

        await channel.set_permissions(
            member.guild.default_role,
            overwrite=discord.PermissionOverwrite(send_messages=False, add_reactions=False),
        )

        embed = Embed(
            color=config.Color.default,
            title="VoiceMaster Interface",
            description="Click the buttons below to control your voice channel",
        )
        embed.set_author(name=member.guild.name, icon_url=member.guild.icon)
        embed.set_thumbnail(url=self.bot.user.display_avatar)
        embed.add_field(
            name="**Button Usage**",
            value=(
                f"{config.Emote.Interface.lock} — [`Lock`]({config.support_server})\n"
                f"{config.Emote.Interface.unlock} — [`Unlock`]({config.support_server})\n"
                f"{config.Emote.Interface.ghost} — [`Ghost` (Disabled)]({config.support_server})\n"
                f"{config.Emote.Interface.reveal} — [`Reveal` (Disabled)]({config.support_server})\n"
                f"{config.Emote.Interface.claim} — [`Claim`]({config.support_server})\n"
                f"{config.Emote.Interface.disconnect} — [`Disconnect`]({config.support_server})\n"
                f"{config.Emote.Interface.activity} — [`Start`]({config.support_server})\n"
                f"{config.Emote.Interface.information} — [`View`]({config.support_server})\n"
                f"{config.Emote.Interface.increase} — [`Increase`]({config.support_server})\n"
                f"{config.Emote.Interface.decrease} — [`Decrease`]({config.support_server})"
            ),
        )

        try:
            await channel.send(content=member.mention, embed=embed, view=Interface(self.bot))
        except discord.HTTPException:
            pass

        try:
            await member.move_to(channel, reason="Vital Voicemaster: Created personal voice channel")
        except HTTPException:
            await channel.delete(reason="Vital Voicemaster: Failed to move member")
            return

        await channel.set_permissions(
            member,
            read_messages=True,
            connect=True,
            reason="Vital Voicemaster: Channel ownership granted",
        )

        await self.bot.db.execute(
            """
            INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
            VALUES ($1, $2, $3)
            """,
            member.guild.id,
            channel.id,
            member.id,
        )

        role_id = configuration.get("role_id")
        role = member.guild.get_role(role_id)
        if role and role not in member.roles:
            try:
                await member.add_roles(role, reason="Vital Voicemaster: Given owner role")
            except discord.HTTPException:
                pass

    @Cog.listener("on_voice_state_update")
    async def automatic_role(self, member: discord.Member, before: VoiceState, after: VoiceState):
        """
        Members get a role when joining a VC and lose it when leaving
        """
        if member.bot:
            return

        try:
            get_in_vc_role = await self.bot.db.fetchval(
                """
                SELECT in_vc_role FROM voicemaster.configuration WHERE guild_id = $1
                """,
                member.guild.id
            )
            
            if not get_in_vc_role:
                return

            vc_role = await member.guild.fetch_role(int(get_in_vc_role))
            if not vc_role:
                return
            
            if retry_after := ratelimiter(bucket="voicemaster:add_role", key=member.guild, rate=2, per=3):
                try:
                    return
                except HTTPException:
                    pass
                return

            if after.channel and not before.channel:
                if vc_role not in member.roles:
                    await member.add_roles(
                        vc_role, 
                        reason="Vital Voicemaster: Added in vc role."
                    )

        except Exception as e:
            # Add proper error logging here
            print(f"Error in automatic_role: {e}")

    @Cog.listener("on_voice_state_update")
    async def automatic_unmute(self, member: discord.Member, before: VoiceState, after: VoiceState):
        """
        Automatically unmute, undeafen, and move users to the join-to-create channel.
        """

        if before.channel == after.channel:
            return

        try:
            config = await self.bot.db.fetchrow(
                """
                SELECT unmute_channel_id_1, unmute_channel_id_2, channel_id
                FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                member.guild.id
            )

            if not config:
                return

            unmute_channel_id = config['unmute_channel_id_1']
            unmute_channel_id_2 = config["unmute_channel_id_2"]
            join_channel_id = config['channel_id']

            if after.channel and after.channel.id == unmute_channel_id:

                try:
                    await member.edit(mute=False, deafen=False)

                except discord.Forbidden:
                    return

                join_channel = member.guild.get_channel(join_channel_id)

                if join_channel:
                    if retry_after := ratelimiter("voicemaster:autounmute", key=member.id, rate=2, per=2):
                        print(f"Rate limited for {member.name}.  Trying to move in {retry_after} seconds")
                        try:
                            await member.move_to(None)
                        except HTTPException as e:
                            pass
                        return

                    try:
                        await member.move_to(join_channel)
                    except HTTPException as e:
                        pass
                    except discord.Forbidden:
                        pass

                else:
                    return
            elif after.channel and after.channel.id == unmute_channel_id_2:
                try:
                    await member.edit(mute=False, deafen=False)

                except discord.Forbidden:
                    return

                join_channel = member.guild.get_channel(join_channel_id)

                if join_channel:
                    if retry_after := ratelimiter("voicemaster:autounmute", key=member.id, rate=2, per=2):
                        print(f"Rate limited for {member.name}.  Trying to move in {retry_after} seconds")
                        try:
                            await member.move_to(None)
                        except HTTPException as e:
                            pass
                        return

                    try:
                        await member.move_to(join_channel)
                    except HTTPException as e:
                        pass
                    except discord.Forbidden:
                        pass

                else:
                    return
            else:
                return

        except Exception as e:
            print(f"An error occurred in automatic_unmute: {type(e).__name__} - {e}")

    @Cog.listener("on_voice_state_update")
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
                    reason="Vital Voicemaster: Removed the default role",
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

    async def cog_check(self, ctx: VitalContext) -> bool:
        if ctx.command.qualified_name in (
            "voicemaster",
            "voicemaster fixinterface",
            "voicemaster setup",
            "voicemaster reset",
            "voicemaster category",
            "voicemaster defaultrole",
            "voicemaster defaultregion",
            "voicemaster defaultbitrate",
            "voicemaster jointocreate",
            "drag",
            "drag private",
            "drag all",
            "voicemaster leaderboard",
            "voicemaster leaderboard top10",
            "voicemaster leaderboard clear",
            "enablesorting",
            "disablesorting"
        ):
            return True

        if not ctx.author.voice:
            raise CommandError("You're not connected to a **voice channel**")

        elif not (
            owner_id := await self.bot.db.fetchval(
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
    
    @voicemaster.command(
        name='jointocreate',
        usage="(channel)",
        example="join to create",
        aliases=['fixvoicemaster']
    )
    @cooldown(1, 30, BucketType.guild)
    @has_permissions(administrator=True)
    async def voicemaster_jointocreate(self, ctx: VitalContext, channel: discord.VoiceChannel = None):
        """
        Set a voicemaster voice channel, or make one using this command.
        """

        if not channel:
            category_id = await self.bot.db.fetchrow(
                """SELECT category_id FROM voicemaster.configuration WHERE guild_id = $1""",
                ctx.guild.id
            )
            if not category_id:
                return

            overwrite = discord.PermissionOverwrite(
                send_messages=False,
                read_message_history=True,
                view_channel=True,
                create_public_threads=False,
                create_private_threads=False,
                send_messages_in_threads=False,
            )

            channel = await ctx.guild.create_voice_channel(
                name="Join to Create",
                reason=f"Vital Voicemaster: {ctx.author.name} ({ctx.author.id}): Created a new join to create.",
                category=ctx.guild.get_channel(category_id)
            )
            if channel:
                await channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)

            get_current_voicemaster_channel = await self.bot.db.fetchrow(
                """SELECT channel_id FROM voicemaster.configuration WHERE guild_id = $1""",
                ctx.guild.id
            )
            if not get_current_voicemaster_channel:
                return await ctx.warn("Voicemaster isn't setup in this server.")

            await self.bot.db.execute(
                """
                UPDATE voicemaster.configuration 
                SET channel_id = $2
                WHERE guild_id = $1
                """,
                ctx.guild.id,
                channel.id
            )

            await ctx.approve("Fixed the voicemaster join to create channel.")
    
    @voicemaster.command(name='fixinterface')
    @cooldown(1, 30, BucketType.guild)
    @has_permissions(manage_guild=True)
    async def voicemaster_fixinterace(self, ctx: VitalContext):
        """
        Change the channel of the voicemaster interface.
        """

        try:

            embed = Embed(
                color=config.Color.default,
                title=f"Voice Controls",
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
                    f"{config.Emote.Interface.ghost} — [`Ghost` (Disabled)]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.reveal} — [`Reveal` (Disabled)]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.claim} — [`Claim`]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.disconnect} — [`Disconnect`]({config.support_server}) a member\n"
                    f"{config.Emote.Interface.activity} — [`Start`]({config.support_server}) a new voice channel activity\n"
                    f"{config.Emote.Interface.information} — [`View`]({config.support_server}) channel information\n"
                    f"{config.Emote.Interface.increase} — [`Increase`]({config.support_server}) the user limit\n"
                    f"{config.Emote.Interface.decrease} — [`Decrease`]({config.support_server}) the user limit\n"
                ),
            )

            interface_channel = await self.bot.db.fetchval(
                """
                SELECT interface_id FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                ctx.guild.id
            )

            if not interface_channel:
                return await ctx.warn("This server hasn't setup voicemaster.")

            x = await ctx.guild.fetch_channel(interface_channel)
            await x.send(
                embed=embed,
                view=Interface(self.bot),
            )

            await ctx.approve("Updated the current voicemaster interface.")

        except:
            raise CheckFailure("Failed to send to the interface channel.")

    @voicemaster.command(name="setup")
    @cooldown(1, 30, BucketType.guild)
    @has_permissions(manage_guild=True)
    async def voicemaster_setup(self, ctx: VitalContext) -> Message:
        """
        Begin Vital VoiceMaster server configuration setup.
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

        try:
            category = await ctx.guild.create_category("Voice Calls")
            leaderboard = await category.create_text_channel("Leaderboard")
            interface = await category.create_text_channel("Voice-Controls")
            unmute_1 = await category.create_voice_channel("Unmute Yourself")
            unmute_2 = await category.create_voice_channel("Unmute Yourself")
            channel = await category.create_voice_channel("Join To Create")
            
            bypass_role = await ctx.guild.create_role(
                name='vc bypass',
                reason="Vital Voicemaster: Created voice bypass role.",
                permissions=discord.Permissions.none()
            )
            
            in_vc_role = await ctx.guild.create_role(
                name="vc",
                reason="Vital Voicemaster: Created in-vc role.",
                permissions=discord.Permissions.none()
            )

            overwrite = discord.PermissionOverwrite(
                send_messages=False,
                read_message_history=True,
                view_channel=True,
                create_public_threads=False,
                create_private_threads=False,
                send_messages_in_threads=False,
            )

            overwrite2 = discord.PermissionOverwrite(
                connect=True,
                speak=True,
                view_channel=True
            )

            await leaderboard.set_permissions(ctx.guild.default_role, overwrite=overwrite)
            await category.set_permissions(bypass_role, overwrite=overwrite2)
            await interface.set_permissions(ctx.guild.default_role, overwrite=overwrite)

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

            lines = []
            for index, row in enumerate(rows, start=1):
                member = ctx.guild.get_member(row['user_id'])
                name = member.display_name if member else f"<@{row['user_id']}>"
                time_str = str(timedelta(seconds=row['total_voice_time']))
                lines.append(f"**{index}. [{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")

            leaderboard_message = await leaderboard.send(
                embed=discord.Embed(
                    title="Voice Leaderboard - Top 10",
                    description="\n".join(lines)
                ).set_author(
                    name=ctx.guild.name,
                    icon_url=ctx.guild.icon
                )
            )
        
            embed = Embed(
                color=config.Color.default, 
                title="Voice Controls",
                description="Click the buttons below to control your voice channel!",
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
                    f"{config.Emote.Interface.ghost} — [`Ghost (Disabled)`]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.reveal} — [`Reveal (Disabled)`]({config.support_server}) the voice channel\n"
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
                    channel_id,
                    leaderboard_channel_id,
                    leaderboard_message_id,
                    unmute_channel_id_1,
                    unmute_channel_id_2,
                    bypass_role,
                    in_vc_role
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                """,
                ctx.guild.id,
                category.id,
                interface.id,
                channel.id,
                leaderboard.id,
                leaderboard_message.id,
                unmute_1.id,
                unmute_2.id,
                bypass_role.id,
                in_vc_role.id
            )

            return await ctx.approve(
                "Finished setting up the **VoiceMaster** channels. A category and two channels have been created, you can move the channels or rename them if you want."
            )
            
        except discord.Forbidden:
            return await ctx.warn("I don't have the required permissions to set up VoiceMaster.")
        except Exception as e:
            return await ctx.warn(f"An error occurred while setting up VoiceMaster: {str(e)}")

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
            RETURNING category_id, interface_id, unmute_channel_id_1, unmute_channel_id_2, channel_id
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
            raise MissingPermissions(["manage_guild"])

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
            color=config.Color.neutral,
            title=channel.name,
            description=(
                f"**Owner:** {ctx.author} (`{ctx.author.id}`)"
                + f"\n**Locked:** "
                + (
                    config.Emoji.approve
                    if channel.permissions_for(ctx.guild.default_role).connect is False
                    else config.Emoji.deny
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
                reason=f"Vital Voicemaster: {ctx.author} renamed voice channel",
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
            reason=f"Vital Voicemaster: {ctx.author} edited voice channel bitrate",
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
            reason=f"Vital Voicemaster: {ctx.author} edited voice channel user limit",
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
            reason=f"Vital Voicemaster: {ctx.author} locked voice channel",
        )

        return await ctx.warn(
            "Your **voice channel** has been locked",
            emote=":lock:",
        )

    @voicemaster.command(name="unlock")
    async def voicemaster_unlock(self, ctx: VitalContext) -> Message:
        """
        Unlock your voice channel
        """

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            connect=None,
            reason=f"Vital Voicemaster: {ctx.author} unlocked voice channel",
        )

        return await ctx.warn(
            "Your **voice channel** has been unlocked",
            emote=":unlock:",
        )

    @voicemaster.command(name="ghost", aliases=["hide"])
    async def voicemaster_ghost(self, ctx: VitalContext) -> Message:
        """
        Hide your voice channel
        """

        if ctx.author.id not in config.admin_ids:
            return await ctx.warn("You aren't allowed to use this.")

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=False,
            reason=f"Vital Voicemaster: {ctx.author} made voice channel hidden",
        )

        return await ctx.approve("Your **voice channel** has been hidden")

    @voicemaster.command(name="unghost", aliases=["reveal", "unhide"])
    async def voicemaster_unghost(self, ctx: VitalContext) -> Message:
        """
        Reveal your voice channel
        """

        if ctx.author.id not in config.admin_ids:
            return await ctx.warn("You aren't allowed to use this.")

        await ctx.author.voice.channel.set_permissions(
            ctx.guild.default_role,
            view_channel=None,
            reason=f"Vital Voicemaster: {ctx.author} revealed voice channel",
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
            reason=f"Vital Voicemaster: {ctx.author} permitted {target} to join voice channel",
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
            "ban"
        ],
    )
    async def voicemaster_reject(
        self, ctx: VitalContext, *, target: discord.Member | discord.Role = None
    ) -> Message:
        """
        Reject a member or role from joining your VC
        """

        if not target:
            return await ctx.send_help()

        await ctx.author.voice.channel.set_permissions(
            target,
            connect=False,
            view_channel=None,
            reason=f"Vital Voicemaster: {ctx.author} rejected {target} from joining voice channel",
        )

        if isinstance(target, discord.Member):
            if (voice := target.voice) and voice.channel == ctx.author.voice.channel:
                await target.move_to(None)

        return await ctx.approve(
            f"Removed **connect permission** from {target.mention} to join"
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
            return await ctx.warn("You need to be in a **Voice Channel** to use this command.")

        target_channel = ctx.author.voice.channel

        if not users:
            return await ctx.send_help()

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
        elif not dragged:
            await ctx.warn("No users were mentioned.")

    @drag.command(
        name='all',
        aliases=['a']
    )
    @commands.has_permissions(manage_guild=True)
    @cooldown(2, 5, BucketType.guild)
    async def drag_all(self, ctx: VitalContext, channel: discord.VoiceChannel | discord.StageChannel = None):
        """
        Drag all members in the server to your voice channel or to a specified one.
        """
        author = ctx.author
        guild_id = ctx.guild.id

        if not author.voice or not author.voice.channel:
            return await ctx.warn("You're not in a voice channel.")

        destination_channel = channel or author.voice.channel

        moved = 0
        failed = 0
        total_members_to_move = 0

        # Iterate through voice channels and stage channels
        for vc in ctx.guild.voice_channels:
            for member in vc.members:
                if member.voice and member.voice.channel != destination_channel:
                    total_members_to_move += 1
        
        for sc in ctx.guild.stage_channels:
            for member in sc.members:
                if member.voice and member.voice.channel != destination_channel:
                    total_members_to_move += 1


        if total_members_to_move == 0:
            return await ctx.warn("No members to move.")

        start_time = monotonic()
        self.moving_members[guild_id] = 0

        try:
            # Move members from voice channels
            for vc in ctx.guild.voice_channels:
                for member in vc.members:
                    if member.voice and member.voice.channel == destination_channel:
                        continue

                    try:
                        await member.move_to(destination_channel, reason=f"Voicemaster: Dragged ALL users to {destination_channel.name} {ctx.author.name} ({ctx.author.id})")
                        moved += 1
                        self.moving_members[guild_id] = moved 
                    except discord.Forbidden:
                        await ctx.warn(f"I don't have permission to move {member.mention}.")
                        failed += 1
                    except discord.HTTPException as e:
                        await ctx.warn(f"Failed to move {member.mention} due to a network error: {e}")
                        failed += 1
                    await asyncio.sleep(0.1)

            for sc in ctx.guild.stage_channels:
                for member in sc.members:
                    if member.voice and member.voice.channel == destination_channel:
                        continue

                    try:
                        await member.move_to(destination_channel, reason=f"Voicemaster: Dragged ALL users to {destination_channel.name} {ctx.author.name} ({ctx.author.id})")
                        moved += 1
                        self.moving_members[guild_id] = moved 
                    except discord.Forbidden:
                        await ctx.warn(f"I don't have permission to move {member.mention}.")
                        failed += 1
                    except discord.HTTPException as e:
                        await ctx.warn(f"Failed to move {member.mention} due to a network error: {e}")
                        failed += 1
                    await asyncio.sleep(0.1)  # Ratelimit (adjust as needed)
        finally:
            end_time = monotonic()
            elapsed_time = end_time - start_time
            moves_per_second = moved / elapsed_time if elapsed_time > 0 else 0
            remaining_members = total_members_to_move - moved - failed # subtracting failed moved as well
            estimated_time_remaining = remaining_members / moves_per_second if moves_per_second > 0 else float('inf')

            # Clean up the moving_members entry
            if guild_id in self.moving_members:
                del self.moving_members[guild_id]

            if estimated_time_remaining == float('inf'):
                 eta_string = "Calculating..."
            elif estimated_time_remaining < 60:
                eta_string = f"{estimated_time_remaining:.2f} seconds"
            elif estimated_time_remaining < 3600:
                eta_string = f"{estimated_time_remaining // 60:.0f} minutes {estimated_time_remaining % 60:.0f} seconds"
            else:
                eta_string = f"{estimated_time_remaining // 3600:.0f} hours { (estimated_time_remaining % 3600) // 60:.0f} minutes"


            await ctx.approve(f"Moved {moved} member(s) to {destination_channel.mention}.\nFailed to move {failed} member(s).\nEstimated time remaining: {eta_string}")

    @drag.command(
        name="private",
        usage="<members>",
        example="ozu darh gio",
        aliases=['priv', 'p']
    
    )
    @commands.has_permissions(manage_guild=True)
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

        embed = Embed(
            color=config.Color.default,
            title="VoiceMaster Interface",
            description="Click the buttons below to control your voice channel",
        )

        embed.set_author(
            name=member.guild.name,
            icon_url=member.guild.icon,
        )
        embed.set_thumbnail(url=self.bot.user.display_avatar)

        embed.add_field(
            name="**Button Usage**",
            value=(
                f"{config.Emote.Interface.lock} — [`Lock`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.unlock} — [`Unlock`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.ghost} — [`Ghost` (Disabled)]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.reveal} — [`Reveal` (Disabled)]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.claim} — [`Claim`]({config.support_server}) the voice channel\n"
                f"{config.Emote.Interface.disconnect} — [`Disconnect`]({config.support_server}) a member\n"
                f"{config.Emote.Interface.activity} — [`Start`]({config.support_server}) a new voice channel activity\n"
                f"{config.Emote.Interface.information} — [`View`]({config.support_server}) channel information\n"
                f"{config.Emote.Interface.increase} — [`Increase`]({config.support_server}) the user limit\n"
                f"{config.Emote.Interface.decrease} — [`Decrease`]({config.support_server}) the user limit\n"
            ),
        )

        await new_channel.send(
            content=ctx.author.mention,
            embed=embed,
            view=Interface(self.bot),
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


    @Cog.listener()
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

    @voicemaster.group(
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
        name='enablesorting',
        aliases=['es']
    )
    @has_permissions(administrator=True)
    @cooldown(1, 30, BucketType.guild)
    async def voicemaster_enablesorting(self, ctx: VitalContext):
        """
        Enable the voicemaster sorting module.
        """

        existing = await self.bot.db.fetchrow(
            """
            SELECT category_id FROM voicemaster.sorting 
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if existing:
            return await ctx.send("Voice channel sorting is already enabled!")

        config = await self.bot.db.fetchrow(
            """
            SELECT category_id FROM voicemaster.configuration 
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        category = None
        if config and config['category_id']:
            category = ctx.guild.get_channel(config['category_id'])

        if not category:
            try:
                category = await ctx.guild.create_category(
                    name="Voice Channels",
                    reason="VoiceMaster sorting enabled"
                )
            except discord.HTTPException:
                return await ctx.send("Failed to create category. Please check my permissions.")

        try:
            await self.bot.db.execute(
                """
                INSERT INTO voicemaster.sorting (guild_id, category_id)
                VALUES ($1, $2)
                """,
                ctx.guild.id, category.id
            )
        except Exception:
            return await ctx.warn("Failed to enable sorting. Please try again.")

        await ctx.approve(
            f"Voice channel sorting enabled! Voice channels will be sorted in the {category.mention} category."
        )

        voice_channels = await self.bot.db.fetch(
            """
            SELECT channel_id FROM voicemaster.channels
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        moved = 0
        for channel_data in voice_channels:
            channel = ctx.guild.get_channel(channel_data['channel_id'])
            if channel:
                try:
                    await channel.edit(
                        category=category,
                        reason="Moving to sorted category"
                    )
                    moved += 1
                except discord.HTTPException:
                    continue

        if moved > 0:
            await ctx.send(f"Moved {moved} existing voice channels to the sorting category.")

    @command(
        name='disablesorting',
        aliases=["ds"]
    )
    @has_permissions(administrator=True)
    @cooldown(1, 30, BucketType.guild)
    async def voicemaster_disablesorting(self, ctx: VitalContext):
        """
        Disable the voicemaster sorting module.
        """

        existing = await self.bot.db.fetchrow(
            """
            SELECT category_id FROM voicemaster.sorting 
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not existing:
            return await ctx.send("Voice channel sorting is not enabled!")


        voice_channels = await self.bot.db.fetch(
            """
            SELECT channel_id FROM voicemaster.channels
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        category = ctx.guild.get_channel(existing['category_id'])
        if category:
            moved = 0
            for channel_data in voice_channels:
                channel = ctx.guild.get_channel(channel_data['channel_id'])
                if channel and channel.category_id == category.id:
                    try:
                        moved += 1
                    except discord.HTTPException:
                        continue

        try:
            await self.bot.db.execute(
                """
                DELETE FROM voicemaster.sorting
                WHERE guild_id = $1
                """,
                ctx.guild.id
            )
        except Exception:
            return await ctx.send("Failed to disable sorting. Please try again.")

        response = "Voice channel sorting has been disabled!"
        if moved > 0:
            response += f"\nMoved {moved} voice channels out of the sorting category."
        
        await ctx.approve(response)

        if category and not category.channels:
            try:
                await ctx.approve("Deleted empty sorting category.")
            except discord.HTTPException:
                pass