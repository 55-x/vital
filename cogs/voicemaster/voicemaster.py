import discord
import asyncio
import logging
import contextlib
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
from library.tools.time import human_timedelta
from library.vital import VitalSuper
from library.utilities.context import VitalContext
from typing import List
from time import monotonic

from .interface import Interface

logger = logging.getLogger(__name__)

class VoiceMaster(Cog, name="Voicemaster"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.queue = asyncio.Queue()
        self.locks: dict[int, asyncio.Lock] = {}
        self.bot.add_view(Interface(bot))
        self.ratelimit_buckets = {}
        self.moving_members = {}
        self.automatic_role_bucket = {}

    async def cog_load(self) -> None:
        try:
            self.leaderboard_sync.start()
            self.voicemaster_empty.start()
            schedule_deletion: List[int] = []
        except Exception as e:
            logger.error(f"Error starting tasks: {e}")
            raise
        schedule_deletion: List[int] = []

        try:
            # Get all VoiceMaster channels from database
            voicemaster_channels = await self.bot.db.fetch(
                """
                SELECT vc.channel_id, vc.guild_id, conf.category_id 
                FROM voicemaster.channels vc
                JOIN voicemaster.configuration conf ON vc.guild_id = conf.guild_id
                """
            )

            # Process each VoiceMaster channel
            for record in voicemaster_channels:
                guild = self.bot.get_guild(record["guild_id"])
                if not guild:
                    continue

                channel = guild.get_channel(record["channel_id"])
                if not channel:
                    # Channel doesn't exist anymore, schedule for deletion
                    schedule_deletion.append(record["channel_id"])
                    continue

                # Delete empty channels
                if not channel.members:
                    try:
                        await channel.delete(reason="Vital Voicemaster: Removing empty voice channel")
                        schedule_deletion.append(channel.id)
                        logger.info(f"Deleted empty channel {channel.id} in guild {guild.name}")
                    except discord.HTTPException as e:
                        logger.error(f"Failed to delete channel {channel.id}: {e}")
                    except Exception as e:
                        logger.error(f"Unexpected error deleting channel {channel.id}: {e}")

            # Clean up deleted channels from database
            if schedule_deletion:
                try:
                    await self.bot.db.executemany(
                        """
                        DELETE FROM voicemaster.channels 
                        WHERE channel_id = $1
                        """,
                        [(cid,) for cid in schedule_deletion]
                    )
                    logger.info(f"Cleaned up {len(schedule_deletion)} channels from database")
                except Exception as e:
                    logger.error(f"Failed to clean up channels from database: {e}")

        except Exception as e:
            logger.error(f"Error during voice channel cleanup: {e}")

    async def get_vc_role_id(self, guild_id: int) -> int | None:
        try:
            return await self.bot.db.fetchval(
                """
                SELECT in_vc_role FROM voicemaster.configuration WHERE guild_id = $1
                """,
                guild_id,
            )
        except Exception as e:
            logger.exception(f"Error fetching in_vc_role for guild {guild_id}: {e}")
            return None

    async def apply_vc_role(self, member: discord.Member, vc_role: discord.Role, add: bool):
        try:
            if add:
                if vc_role not in member.roles:
                    await member.add_roles(vc_role, reason="Vital Voicemaster: Added in vc role.")
                    logger.info(f"Added VC role {vc_role.name} to {member.name} in {member.guild.name}")
        except discord.HTTPException as e:
            logger.error(f"Error adding/removing role for {member.name} in {member.guild.name}: {e}")
        except Exception as e:
            logger.exception(f"Unexpected error adding/removing role for {member.name} in {member.guild.name}: {e}")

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

    @tasks.loop(seconds=10)
    async def voicemaster_empty(self):
        schedule_deletion: List[int] = []

        guild_configs = await self.bot.db.fetch("SELECT guild_id, category_id FROM voicemaster.configuration")
        
        for config in guild_configs:
            guild_id = config.get("guild_id")
            category_id = config.get("category_id")

            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue

            original_category = guild.get_channel(category_id) 
            if not original_category:
                continue

            # Get all categories that start with the same name as the original category
            voice_categories = [c for c in guild.categories 
                              if c.name.startswith(original_category.name)]

            # Fetch all voicemaster channels for the guild at once
            voicemaster_channels = await self.bot.db.fetch(
                "SELECT channel_id FROM voicemaster.channels WHERE guild_id = $1",
                guild_id
            )
            voicemaster_channel_ids = {record["channel_id"] for record in voicemaster_channels}

            # Check all voice channels in matching categories
            for category in voice_categories:
                for channel in category.voice_channels:
                    if not channel.members and channel.id in voicemaster_channel_ids:
                        try:
                            await channel.delete(reason="Vital Voicemaster: Flushing empty voice channels")
                            schedule_deletion.append(channel.id)
                        except discord.HTTPException as e:
                            print(f"Failed to delete channel {channel.id}: {e}")
                        except Exception as e:
                            print(f"Unexpected error deleting channel {channel.id}: {e}")

        if schedule_deletion:
            try:
                await self.bot.db.executemany(
                    "DELETE FROM voicemaster.channels WHERE channel_id = $1",
                    [(cid,) for cid in schedule_deletion]
                )
            except Exception as e:
                print(f"Failed to clean up channels from database: {e}")

    @voicemaster_empty.before_loop
    async def before_voicemaster_empty(self):
        await self.bot.wait_until_ready()

    @tasks.loop(minutes=1)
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
                        nt = f"`🥇` "
                    elif row_id == 2:
                        nt = f"`🥈` "
                    elif row_id == 3:
                        nt = f"`🥉` "
                    else:
                        nt = f"`#{row_id}` "
                    lines.append(f"{nt}**[{name}](https://discord.com/users/{row['user_id']})** — `{time_str}`")
                
                description = "\n".join(lines)

            embed = discord.Embed(
                title="Voice Leaderboard - Top 10",
                description=description,
                color=config.Color.default,
                timestamp=utcnow()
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
    async def on_voice_join_create(self, member: discord.Member, before: VoiceState, after: VoiceState):
        # Skip if no channel change or member is a bot
        if not after.channel or before.channel == after.channel or member.bot:
            return
            
        try:
            # Cache configuration to reduce DB calls
            guild_id = member.guild.id
            configuration = await self.bot.db.fetchrow(
                """
                SELECT channel_id, unmute_channel_id_1, unmute_channel_id_2 
                FROM voicemaster.configuration 
                WHERE guild_id = $1 AND channel_id IS NOT NULL
                """,
                guild_id,
            )
            
            if not configuration:
                return

            # Only proceed if joining the join-to-create channel
            if after.channel.id != configuration["channel_id"]:
                return
                
            # Skip if joining unmute channels
            unmute_channel_ids = {configuration["unmute_channel_id_1"], configuration["unmute_channel_id_2"]} 
            if after.channel.id in (id for id in unmute_channel_ids if id):
                return
            
            # Use lock to prevent race conditions
            lock = self.locks.setdefault(guild_id, asyncio.Lock())
            async with lock:
                retry_after = await self.ratelimit(guild_id, rate=1, per=2)
                if retry_after:
                    try:
                        await member.move_to(after.channel)
                        return
                    except discord.HTTPException:
                        return
                        
                await self._handle_channel_creation(member, after)

        except:
            return

    async def _handle_channel_creation(self, member: discord.Member, after: VoiceState):
        guild = member.guild
        guild_id = guild.id

        try:
            # Get all needed configuration in one query
            configuration = await self.bot.db.fetchrow(
                """
                SELECT 
                    bitrate, region, category_id, role_id, channel_id,
                    COALESCE(bitrate, $2) as final_bitrate,
                    COALESCE(region, 'us-central') as final_region
                FROM voicemaster.configuration 
                WHERE guild_id = $1
                """,
                guild_id,
                guild.bitrate_limit
            )
            
            if not configuration:
                return
                
            # Check for congestion early
            member_count = len(after.channel.members)
            if member_count > 25:
                asyncio.create_task(self.handle_congestion(member, after))
                if member_count > 50:  # Hard limit
                    return

            # Get category more efficiently
            original_category = guild.get_channel(configuration["category_id"])
            if not original_category:
                original_category = after.channel.category
                if not original_category:
                    return

            target_category = await self.get_or_create_category(guild, original_category)
            if not target_category:
                return

            # Pre-define permission overwrites
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True,
                    stream=True
                ),
                member: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True,
                    stream=True,
                    move_members=True,
                    manage_channels=True
                )
            }

            # Create channel with optimized settings
            channel = await guild.create_voice_channel(
                name=f"{member.display_name}'s channel",
                category=target_category,
                reason=f"Vital Voicemaster: Created for {member} ({member.id})",
                bitrate=int(configuration["final_bitrate"]),
                rtc_region=configuration["final_region"],
                overwrites=overwrites,
                user_limit=99  # Set a reasonable limit
            )

            # Start tasks concurrently
            tasks = [
                self.send_interface(channel, member),
                self.bot.db.execute(
                    """
                    INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
                    VALUES ($1, $2, $3)
                    """,
                    guild_id, channel.id, member.id
                )
            ]

            if configuration["role_id"]:
                tasks.append(self.manage_role(member, configuration["role_id"]))

            # Move member first to ensure channel isn't deleted
            await member.move_to(channel, reason="Vital Voicemaster: Created personal channel")
            
            # Then execute other tasks
            await asyncio.gather(*tasks, return_exceptions=True)

        except Exception as e:
            logger.error(f"Error in channel creation: {e}")
            if 'channel' in locals():
                try:
                    await channel.delete()
                except:
                    pass

        if len(after.channel.members) > 25:
            await self.handle_congestion(member, after)

        bitrate = configuration.get("bitrate") or guild.bitrate_limit
        region = configuration.get("region") or "us-central"

        original_category = guild.get_channel(configuration.get("category_id")) or after.channel.category
        target_category = await self.get_or_create_category(guild, original_category)

        try:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True,
                    stream=True
                ),
                member: discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True,
                    stream=True,
                    move_members=True,
                    mute_members=True
                )
            }
            
            channel = await guild.create_voice_channel(
                name=f"{member.display_name}'s channel",
                category=target_category,
                reason=f"Vital Voicemaster: Created a voice channel for {member}",
                bitrate=int(bitrate),
                rtc_region=region,
                overwrites=overwrites
            )
        except discord.HTTPException as e:
            print(f"Error creating voice channel or setting permissions: {e}")
            return
        except Exception as e:
            print(f"Unexpected error during channel creation: {e}")
            return

        try:
            asyncio.create_task(self.send_interface(channel, member))
        except Exception as e:
            print(f"Error sending interface: {e}")

        try:
            await member.move_to(channel, reason="Vital Voicemaster: Created personal voice channel.")
        except HTTPException as e:
            print(f"Error moving member to the channel: {e}")
            try:
                await channel.delete(reason=f"Unable to move {member.name} ({member.id})")
            except Exception as del_error:
                print(f"Error deleting channel after failed move: {del_error}")
            return

        try:
            await self.bot.db.execute(
                """
                INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
                VALUES ($1, $2, $3)
                """,
                guild.id,
                channel.id,
                member.id,
            )
        except Exception as db_error:
            print(f"Database error: {db_error}")

        try:
            asyncio.create_task(self.manage_role(member, configuration.get("role_id")))
        except Exception as e:
            print(f"Error managing role: {e}")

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

    @Cog.listener("on_voice_state_update")
    async def automatic_role(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        if member.bot:
            return

        guild_id = member.guild.id
        user_id = member.id
        now = asyncio.get_event_loop().time()
        
        # Quick check to prevent spamming role updates
        if user_id in self.automatic_role_bucket and now - self.automatic_role_bucket[user_id] < 2:
            return

        vc_role_id = await self.get_vc_role_id(guild_id)
        if not vc_role_id:
            return

        vc_role = member.guild.get_role(vc_role_id)
        if vc_role is None:
            try:
                vc_role = await member.guild.fetch_role(vc_role_id)
                logger.warning(f"VC Role {vc_role_id} not found in cache, fetching from API.")
            except discord.NotFound:
                logger.error(f"VC Role {vc_role_id} not found in guild {guild_id}.")
                return
            except Exception as e:
                logger.exception(f"Error fetching VC role {vc_role_id} for guild {guild_id}: {e}")
                return

        add_role = after.channel and not before.channel
        
        try:
            if add_role:
                if vc_role not in member.roles:
                    await member.add_roles(vc_role, reason="Vital Voicemaster: Added in vc role.")
                    logger.info(f"Added VC role {vc_role.name} to {member.name} in {member.guild.name}")
            elif before.channel and not after.channel and vc_role in member.roles:
                await member.remove_roles(vc_role, reason="Vital Voicemaster: Removed in vc role.")
                logger.info(f"Removed VC role {vc_role.name} from {member.name} in {member.guild.name}")
        except discord.HTTPException as e:
            logger.error(f"Error adding/removing role for {member.name} in {member.guild.name}: {e}")
        except Exception as e:
            logger.exception(f"Unexpected error adding/removing role for {member.name} in {member.guild.name}: {e}")
        finally:
            self.automatic_role_bucket[user_id] = now

    @Cog.listener("on_voice_state_update")
    async def automatic_unmute(self, member: discord.Member, before: VoiceState, after: VoiceState):
        """
        Automatically unmute, undeafen, and move users to the join-to-create channel.
        """
        if before.channel == after.channel or not after.channel:
            return

        guild_id = member.guild.id
        after_channel_id = after.channel.id

        try:
            config = await self.bot.db.fetchrow(
                """
                SELECT unmute_channel_id_1, unmute_channel_id_2, channel_id
                FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                guild_id
            )

            if not config:
                return

            unmute_channel_id_1 = config['unmute_channel_id_1']
            unmute_channel_id_2 = config["unmute_channel_id_2"]
            join_channel_id = config['channel_id']

            if after_channel_id in (unmute_channel_id_1, unmute_channel_id_2):
                try:
                    await member.edit(mute=False, deafen=False)
                except discord.Forbidden:
                    return

                join_channel = member.guild.get_channel(join_channel_id)
                if not join_channel:
                    return

                if retry_after := ratelimiter("voicemaster:autounmute", key=member.id, rate=2, per=2):
                    print(f"Rate limited for {member.name}.  Trying to move in {retry_after} seconds")
                    try:
                        await member.move_to(None)
                    except HTTPException:
                        pass
                    return

                try:
                    await member.move_to(join_channel)
                except (HTTPException, discord.Forbidden):
                    pass

        except Exception as e:
            print(f"An error occurred in automatic_unmute: {type(e).__name__} - {e}")

    @Cog.listener("on_voice_state_update")
    async def remove_channel(
        self, member: discord.Member, before: VoiceState, after: VoiceState
    ) -> None:
        if not before.channel or (after and before.channel == after.channel):
            return

        guild_id = member.guild.id
        channel_id = before.channel.id

        # Use a single database query to fetch role_id and category_id
        config = await self.bot.db.fetchrow(
            """
            SELECT role_id, category_id FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            guild_id,
        )

        if not config:
            return

        role_id = config["role_id"]
        category_id = config["category_id"]

        if role_id and role_id in (role.id for role in member.roles):
            try:
                role = member.guild.get_role(role_id)
                if role:
                    await member.remove_roles(
                        role, reason="Vital Voicemaster: Removed the default role"
                    )
            except Exception:
                pass

        if list(filter(lambda m: not m.bot, before.channel.members)):
            return

        original_category = member.guild.get_channel(category_id)
        if not original_category or not before.channel.category or not before.channel.category.name.startswith(original_category.name):
            return

        deleted_owner_id = await self.bot.db.fetchval(
            """
            DELETE FROM voicemaster.channels
            WHERE channel_id = $1
            RETURNING owner_id
            """,
            channel_id,
        )

        if not deleted_owner_id:
            return

    async def cog_check(self, ctx: VitalContext) -> bool:
        allowed_commands = {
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
            "voicemaster leaderboard search",
            "voicemaster unlockall",
            "manuallysort"
        }
        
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
                    f"{config.Emote.Interface.ghost} — [`Ghost (Disabled)`]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.reveal} — [`Reveal (Disabled)`]({config.support_server}) the voice channel\n"
                    f"{config.Emote.Interface.claim} — [`Claim (Disabled)`]({config.support_server}) the voice channel\n"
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
            # Add rate limit check before creating channels
            retry_after = await self.ratelimit(ctx.guild.id, rate=1, per=60)
            if retry_after:
                return await ctx.warn(f"Rate limited. Please try again in {retry_after:.0f} seconds.")

            progress_msg = await ctx.send("Setting up VoiceMaster channels... (0/6)")
            
            # Create channels
            try:
                category = await ctx.guild.create_category("Voice Calls")
                await asyncio.sleep(2)
                await progress_msg.edit(content="Setting up VoiceMaster channels... (1/6)")
                
                leaderboard = await category.create_text_channel("Leaderboard")
                await asyncio.sleep(2)
                await progress_msg.edit(content="Setting up VoiceMaster channels... (2/6)")
                
                interface = await category.create_text_channel("Voice-Controls")
                await asyncio.sleep(2)
                await progress_msg.edit(content="Setting up VoiceMaster channels... (3/6)")
                
                unmute_1 = await category.create_voice_channel("Unmute Yourself")
                await asyncio.sleep(2)
                await progress_msg.edit(content="Setting up VoiceMaster channels... (4/6)")
                
                unmute_2 = await category.create_voice_channel("Join to Create")
                await asyncio.sleep(2)
                await progress_msg.edit(content="Setting up VoiceMaster channels... (5/6)")
                
            except discord.Forbidden:
                await ctx.warn("I don't have permission to create channels.")
                return
            except discord.HTTPException as e:
                await ctx.warn(f"Failed to create channels: {str(e)}")
                return

            # Create roles
            try:
                await progress_msg.edit(content="Creating roles...")
                bypass_role = await ctx.guild.create_role(
                    name='vc bypass',
                    reason="Vital Voicemaster: Created voice bypass role.",
                    permissions=discord.Permissions.none()
                )
                await asyncio.sleep(2)

                in_vc_role = await ctx.guild.create_role(
                    name="vc",
                    reason="Vital Voicemaster: Created in-vc role.", 
                    permissions=discord.Permissions.none()
                )
                await asyncio.sleep(2)
            except discord.Forbidden:
                await ctx.warn("I don't have permission to create roles.")
                return
            except discord.HTTPException as e:
                await ctx.warn(f"Failed to create roles: {str(e)}")
                return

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

            # Set up permissions
            try:
                await progress_msg.edit(content="Setting up permissions...")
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
                await unmute_1.set_permissions(ctx.guild.default_role, connect=True)
                await unmute_2.set_permissions(ctx.guild.default_role, connect=True)
            except discord.Forbidden:
                await ctx.warn("I don't have permission to set channel permissions.")
                return
            except discord.HTTPException as e:
                await ctx.warn(f"Failed to set permissions: {str(e)}")
                return
            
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
                    f"{config.Emote.Interface.claim} — [`Claim (Disabled)`]({config.support_server}) the voice channel\n"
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
                    description="\n".join(lines),
                    timestamp=utcnow()                    
                ).set_author(
                    name=ctx.guild.name,
                    icon_url=ctx.guild.icon
                ).set_footer(
                    text="Last Updated:"
                )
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
                unmute_2.id,
                leaderboard.id,
                leaderboard_message.id,
                unmute_1.id,
                unmute_2.id,
                bypass_role.id,
                in_vc_role.id if in_vc_role else None
            )

            return await ctx.approve(
                "Finished setting up the **VoiceMaster** channels. A category and two channels have been created, you can move the channels or rename them if you want."
            )
            
        except discord.Forbidden:
            await ctx.warn("I don't have the required permissions to set up VoiceMaster.")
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
            RETURNING category_id, interface_id, unmute_channel_id_1, unmute_channel_id_2, channel_id, leaderboard_channel_id
            """,
            ctx.guild.id,
        ):
            for channel_id in channel_ids.values():
                if (channel := ctx.guild.get_channel(channel_id)):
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

        return await ctx.warn("This command is disabled due to abuse.")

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
        
    @voicemaster.command(name="unlockall")
    @cooldown(1, 30, BucketType.user)
    @has_permissions(administrator=True)
    async def voicemaster_unlockall(self, ctx: VitalContext) -> discord.Message:
        config = await self.bot.db.fetchrow(
            """
            SELECT category_id FROM voicemaster.configuration WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        if not config:
            return await ctx.send("No voice master configuration found.")
            
        category = ctx.guild.get_channel(config['category_id'])
        if not category:
            return await ctx.send("Could not find the voice master category.")
        
        unlocked_count = 0
        for voice_channel in category.voice_channels:
            try:
                overwrites = {
                    ctx.guild.default_role: discord.PermissionOverwrite(connect=True)
                }
                
                await voice_channel.edit(overwrites=overwrites)
                unlocked_count += 1
            except discord.Forbidden:
                continue
            except discord.HTTPException:
                continue
        
        return await ctx.approve(f"Unlocked {unlocked_count} channels in the voice master category")

    
    @voicemaster.command(name="invcrole")
    @cooldown(1, 30, BucketType.user)
    @has_permissions(administrator=True)
    async def voicemaster_invcrole(self, ctx: VitalContext, role: discord.Role = None):
        """
        Change the in vc role.
        """
        
        await self.bot.db.execute(
            """
            UPDATE voicemaster.configuration 
            SET in_vc_role = $2
            WHERE guild_id = $1
            """,
            ctx.guild.id, role.id if role else None
        )
        
        if role:
            await ctx.send(f"Successfully set the in VC role to {role.mention}")
        else:
            await ctx.send("Successfully removed the in VC role")
    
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
                    await asyncio.sleep(0.1)
        finally:
            end_time = monotonic()
            elapsed_time = end_time - start_time
            moves_per_second = moved / elapsed_time if elapsed_time > 0 else 0
            remaining_members = total_members_to_move - moved - failed
            estimated_time_remaining = remaining_members / moves_per_second if moves_per_second > 0 else float('inf')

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
        
        # Get member's rank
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