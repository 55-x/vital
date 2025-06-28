import discord
import logging
import asyncio
import random


from discord.ext import commands, tasks
from discord.ext.commands import Cog, command, group, has_permissions

from typing import Dict, List, Any, Optional, cast
from collections import defaultdict
from datetime import timedelta


from library import config
from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools import ratelimiter, Bitrate, Region
from .ui import BoosterControlsView, VoiceControlsView

from discord.utils import utcnow, format_dt

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
formatter = logging.Formatter(
    "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)


class VoiceMaster(commands.Cog):    
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.bot.add_view(VoiceControlsView(bot))
        self.bot.add_view(BoosterControlsView(bot))

    async def cog_load(self) -> None:
        try:
            self.voicemaster_leaderboard.start()
        except Exception as error:
            logger.error(
                f"Task Startup Error: {error}", exc_info=True
            )

    async def cog_unload(self) -> None:
        try:
            self.voicemaster_leaderboard.stop()
        except Exception as error:
            logger.error(
                f"Task Shutdown Error: {error}", exc_info=True
            )


    async def cog_check(self, ctx: VitalContext) -> bool:
        """
        Restrict commands to be used in voice channel only.
        """

        if ctx.command.qualified_name in (
            "voicemaster",
            "voicemaster setup",
            "voicemaster reset",
            "voicemaster category",
            "voicemaster defaultrole",
            "voicemaster defaultregion",
            "voicemaster defaultbitrate",
            "voicemaster leaderboard",
            "voicemaster leaderboard search",
            "voicemaster leaderboard top10",
            "voicemaster unlock all",
            "voicemaster resend interface",
            "voicemaster cache",
            "voicemaster cache add",
            "voicemaster cache remove",
            "voicemaster calls",
            "voicemaster calls add",
            "voicemaster calls remove",
            "voicemaster totalvcs",
            "voicemaster totalinvc",
            "drag", "drag all", "drag private",
            "totalvcs", "totalusers", "unmute",
        ):
            return True

        if not ctx.author.voice:
            raise commands.CommandError(
                "You're not connect to a **Voice Channel**."
            )

        elif not (
            owner_id := await ctx.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                ctx.author.voice.channel.id
            )
        ):
            raise commands.CommandError(
                "You're not in a **VoiceMaster** channel."
            )
        
        elif ctx.author.id != owner_id:
            raise commands.CommandError(
                "You do not own a **Voice Channel**."
            )
        
        return True
    
    @tasks.loop(seconds=15)
    async def voicemaster_leaderboard(self):
        """Sync the leaderboard in the leaderboard channels."""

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
                ).set_footer(
                    text="Updates every 15 seconds."
                )

                await message.edit(embed=embed)

            except Exception as e:
                logger.error(f"Error updating leaderboard for guild {config['guild_id']}: {e}")
                continue
    

    async def get_role(self, guild: int) -> Optional[int]:
        """
        Get the Voice Channel role ID for a guild.
        """

        try:

            result = await self.bot.db.fetchval(
                """
                SELECT role FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                guild
            )
            return cast(
                Optional[int], result
            )
        
        except Exception as error:
            logger.error(
                f"VoiceMaster Role Error: {error}", exc_info=True
            )

    async def channel_storage(
        self,
        before: discord.VoiceChannel,
        guild: int
    ) -> bool:
        """
        Process the channel storage operation for Voice Master.
        Returns True if successful, False otherwise.
        """

        try:
            result = await self.bot.db.fetchrow(
                """
                SELECT cache_category FROM voicemaster.configuration
                WHERE guild_id = $1
                """,
                guild
            )
            if not result or not result['cache_category']:
                logger.error("Failed to find cache categories for the server.")
                return False

            # Get all valid cache categories with space available
            valid_categories = []
            for cat_id in result['cache_category']:
                category = before.guild.get_channel(cat_id)
                if category and len(category.channels) < 50:
                    valid_categories.append(category)

            if not valid_categories:
                logger.error("No cache categories available with space")
                return False

            # Randomly select a category
            target_category = random.choice(valid_categories)

            # Set up permissions dict
            overwrites = {
                before.guild.default_role: discord.PermissionOverwrite(
                    view_channel=False,
                    connect=False
                )
            }

            try:
                # Add a small delay to avoid rate limits
                await asyncio.sleep(0.5)
                
                # Bulk edit the channel
                await before.edit(
                    category=target_category,
                    overwrites=overwrites,
                    sync_permissions=False,
                    reason="VoiceMaster: Channel Storage"
                )

            except discord.HTTPException as e:
                if e.code == 50013:
                    logger.error("Missing permissions to edit channel")
                    return False
                elif e.status == 429:
                    # Handle rate limit by waiting and retrying once
                    retry_after = e.retry_after if hasattr(e, 'retry_after') else 5
                    await asyncio.sleep(retry_after)
                    
                    try:
                        await before.edit(
                            category=target_category,
                            overwrites=overwrites,
                            sync_permissions=False,
                            reason="VoiceMaster: Channel Storage (Retry)"
                        )
                    except Exception as e:
                        logger.error(f"Failed to edit channel after rate limit: {e}")
                        return False
                else:
                    logger.error(f"Failed to edit channel: {e}")
                    return False

            # Update database
            await self.bot.db.execute(
                """
                DELETE FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                before.id
            )

            return True

        except Exception as error:
            logger.error(f"Channel storage failed: {error}", exc_info=True)
            return False


    async def channel_operation(
        self,
        member: discord.Member,
        after: discord.VoiceState,
        guild: int
    ) -> None:
        """
        Process the channel operation for Voice Master.
        """

        # First check if user already has a channel
        existing_channel = await self.bot.db.fetchrow(
            """
            SELECT channel_id FROM voicemaster.channels 
            WHERE guild_id = $1 AND owner_id = $2
            """,
            guild, member.id
        )

        if existing_channel:
            # If they have an existing channel, move them to it
            channel = member.guild.get_channel(existing_channel['channel_id'])
            if channel:
                try:
                    await member.move_to(channel)
                    return
                except:
                    # If move fails, continue with creating new channel
                    pass

        configuration = await self.bot.db.fetchrow(
            """
            SELECT cache_category, calls_category, category_id
            FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            guild
        )
        if not configuration:
            logger.error("Failed to find configuration for the server.")
            return

        # Clean up empty channels first
        if configuration['cache_category']:
            voice_channels = await self.bot.db.fetch(
                """
                SELECT channel_id FROM voicemaster.channels
                WHERE guild_id = $1
                """,
                guild
            )
            
            for vc in voice_channels:
                channel = member.guild.get_channel(vc['channel_id'])
                if channel and not channel.members:
                    # Channel is empty, move it to cache
                    try:
                        await self.channel_storage(channel, guild)
                    except Exception as e:
                        logger.error(f"Failed to store empty channel {channel.id}: {e}")

        # Get the voice calls category
        category = member.guild.get_channel(configuration['category_id'])
        if not category:
            logger.error("Failed to find the Channels Category")
            return

        # Get available channels from all cache categories
        available_channel = None
        if configuration['cache_category']:
            for cache_cat_id in configuration['cache_category']:
                cache_category = member.guild.get_channel(cache_cat_id)
                if not cache_category:
                    continue
                
                # Find first available channel in this cache category
                for channel in cache_category.channels:
                    available_channel = channel
                    break
                
                if available_channel:
                    break

        if not available_channel:
            logger.error("No available channels in cache categories")
            return

        try:
            # Step 1: Move to category first
            try:
                await available_channel.edit(
                    category=category,
                    reason="VoiceMaster: Moving channel to voice category"
                )
                await asyncio.sleep(2)  # Add delay between operations
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.retry_after
                    logger.warning(f"Rate limited while moving channel, waiting {retry_after}s")
                    await asyncio.sleep(retry_after)
                    await available_channel.edit(
                        category=category,
                        reason="VoiceMaster: Moving channel to voice category"
                    )
                else:
                    raise

            # Step 2: Update name
            try:
                await available_channel.edit(
                    name=f"{member.display_name}'s channel",
                    reason="VoiceMaster: Setting channel name"
                )
                await asyncio.sleep(2)  # Add delay between operations
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.retry_after
                    logger.warning(f"Rate limited while renaming channel, waiting {retry_after}s")
                    await asyncio.sleep(retry_after)
                    await available_channel.edit(
                        name=f"{member.display_name}'s channel",
                        reason="VoiceMaster: Setting channel name"
                    )
                else:
                    raise

            # Step 3: Set permissions
            overwrites = {
                member.guild.default_role: discord.PermissionOverwrite(
                    connect=True,
                    view_channel=True
                ),
                member: discord.PermissionOverwrite(
                    connect=True,
                    view_channel=True,
                    manage_channels=True
                )
            }

            try:
                await available_channel.edit(
                    overwrites=overwrites,
                    reason="VoiceMaster: Setting permissions"
                )
                await asyncio.sleep(2)  # Add delay between operations
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.retry_after
                    logger.warning(f"Rate limited while setting permissions, waiting {retry_after}s")
                    await asyncio.sleep(retry_after)
                    await available_channel.edit(
                        overwrites=overwrites,
                        reason="VoiceMaster: Setting permissions"
                    )
                else:
                    raise

            # Register the channel in database
            await self.bot.db.execute(
                """
                INSERT INTO voicemaster.channels (guild_id, channel_id, owner_id)
                VALUES ($1, $2, $3)
                """,
                member.guild.id,
                available_channel.id,
                member.id
            )

            # Send control messages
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

            await asyncio.sleep(1)  # Add small delay before sending messages
            controls_msg = await available_channel.send(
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
            
            await asyncio.sleep(1)  # Add small delay between messages
            await available_channel.send(
                embed=booster_embed,
                view=BoosterControlsView(self.bot)
            )

            await asyncio.sleep(1)  # Add small delay between messages
            await available_channel.send(
                content="# /late in status for screenshare & camera permissions"
            )

            # Move the member to their new channel
            try:
                await asyncio.sleep(1)  # Add small delay before moving member
                await member.move_to(available_channel)
            except discord.HTTPException as e:
                if e.status == 429:
                    retry_after = e.retry_after
                    logger.warning(f"Rate limited while moving member, waiting {retry_after}s")
                    await asyncio.sleep(retry_after)
                    await member.move_to(available_channel)
                else:
                    logger.error(f"Failed to move {member} to their new channel", exc_info=True)

        except Exception as error:
            logger.error(f"Failed Channel Operation: {error}", exc_info=True)
            try:
                # Attempt to clean up if something went wrong
                await available_channel.delete()
            except:
                pass


    @Cog.listener("on_voice_state_update")
    async def voicemaster_channel(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        """
        Manage the voice master channel operation.
        """

        if not after.channel:
            return

        configuration = await self.bot.db.fetchrow(
            """
            SELECT * FROM voicemaster.configuration
            WHERE guild_id = $1 AND channel_id = $2
            """,
            member.guild.id, after.channel.id
        )

        if configuration:
            await self.channel_operation(
                member, after, member.guild.id
            )

    @Cog.listener("on_voice_state_update")
    async def voicemaster_storage(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        """
        Manage the voice master channel storage operation.
        """

        channel_id = await self.bot.db.fetchrow(
            """
            SELECT channel_id FROM voicemaster.channels
            WHERE channel_id = $1
            """,
            before.channel.id
        )

        if channel_id and before.channel and not before.channel.members:

            success = await self.channel_storage(
                before.channel,
                member.guild.id
            )

            if not success:
                logger.error(
                    f"Failed to start the channel storage operation."
                )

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
    async def voicemaster(self, ctx: VitalContext) -> discord.Message:
        """
        Make temporary voice channels in your server!
        """

        return await ctx.send_help()

    @voicemaster.command(name="setup")
    @commands.cooldown(1, 30, commands.BucketType.guild)
    @commands.has_permissions(manage_guild=True)
    async def voicemaster_setup(self, ctx: VitalContext) -> discord.Message:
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
                channel_id
            ) VALUES ($1, $2, $3, $4, $5)
            """,
            ctx.guild.id,
            voice_calls.id,
            voice_controls.id,
            leaderboard_embed.id,
            channel.id,
        )

        return await ctx.approve(
            "Finished setting up the **VoiceMaster** channels. A category and two channels have been created, you can move the channels or rename them if you want."
        )
    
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
    @commands.cooldown(1, 60, commands.BucketType.guild)
    @has_permissions(manage_guild=True)
    async def voicemaster_reset(self, ctx: VitalContext) -> discord.Message:
        """
        Reset server configuration for VoiceMaster
        """

        if channel_ids := await self.bot.db.fetchrow(
            """
            DELETE FROM voicemaster.configuration
            WHERE guild_id = $1
            RETURNING category_id, controls_id, channel_id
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
    @has_permissions(manage_guild=True)
    async def voicemaster_category(
        self, ctx: VitalContext, *, channel: discord.CategoryChannel
    ) -> discord.Message:
        """
        Redirect voice channels to custom category
        """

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
    async def voicemaster_defaultrole(self, ctx: VitalContext, *, role: discord.Role) -> discord.Message:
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
    ) -> discord.Message:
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
    ) -> discord.Message:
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
    async def voicemaster_configuration(self, ctx: VitalContext) -> discord.Message:
        """
        See current configuration for current voice channel
        """

        channel = ctx.author.voice.channel

        embed = discord.Embed(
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

    @voicemaster.command(
        name="name",
        usage="(new name)",
        example="priv channel",
        aliases=["rename"],
    )
    async def voicemaster_name(self, ctx: VitalContext, *, name: str) -> discord.Message:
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
        except discord.HTTPException:
            return await ctx.warn("Voice channel name cannot contain **vulgar words**")
        except discord.RateLimited:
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
    async def voicemaster_bitrate(self, ctx: VitalContext, bitrate: Bitrate) -> discord.Message:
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
    async def voicemaster_limit(self, ctx: VitalContext, limit: int) -> discord.Message:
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
    async def voicemaster_lock(self, ctx: VitalContext) -> discord.Message:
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
    async def voicemaster_unlock(self, ctx: VitalContext) -> discord.Message:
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

    @voicemaster.command(
        name="permit",
        usage="(member or role)",
        example="ozu",
        aliases=["allow"],
    )
    async def voicemaster_permit(
        self, ctx: VitalContext, *, target: discord.Member | discord.Role
    ) -> discord.Message:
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
    ) -> discord.Message:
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
    @commands.cooldown(1, 2.5, commands.BucketType.guild)
    async def drag(self, ctx: VitalContext, users: commands.Greedy[discord.Member] = None):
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
    @has_permissions(move_members=True)
    async def drag_private(self, ctx: VitalContext, members: commands.Greedy[discord.Member]):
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
            embed=discord.Embed(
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
            await message.edit(embed=discord.Embed(
                color=config.Color.approve,
                description=f"Moved: {', '.join(moved_members)} to {new_channel.mention}"
            ))

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):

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

    @voicemaster.group(
        name="cache",
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_cache(self, ctx: VitalContext):
        """
        Manage cache categories for voice channels
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT cache_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result or not result['cache_category']:
            return await ctx.warn("No cache categories configured.")

        categories = []
        for cat_id in result['cache_category']:
            category = ctx.guild.get_channel(cat_id)
            if category:
                channel_count = len(category.channels)
                categories.append(f"{category.mention} (`{channel_count}/50` channels)")
            else:
                categories.append(f"Unknown Category (`{cat_id}`)")

        embed = discord.Embed(
            title="Cache Categories",
            description="\n".join(categories) or "No valid cache categories found.",
            color=config.Color.default
        )
        await ctx.send(embed=embed)

    @voicemaster_cache.command(
        name="add",
        usage="<category>",
        example="#Storage"
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_cache_add(self, ctx: VitalContext, *, category: discord.CategoryChannel):
        """
        Add a new cache category
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT cache_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result:
            return await ctx.warn("Server is not configured for VoiceMaster.")

        current_categories = result['cache_category'] or []
        
        if category.id in current_categories:
            return await ctx.warn(f"{category.mention} is already a cache category.")

        await self.bot.db.execute(
            """
            UPDATE voicemaster.configuration
            SET cache_category = array_append(cache_category, $2)
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            category.id
        )

        await ctx.approve(f"Added {category.mention} as a cache category.")

    @voicemaster_cache.command(
        name="remove",
        usage="<category>",
        example="#Storage"
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_cache_remove(self, ctx: VitalContext, *, category: discord.CategoryChannel):
        """
        Remove a cache category
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT cache_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result or not result['cache_category']:
            return await ctx.warn("No cache categories configured.")

        if category.id not in result['cache_category']:
            return await ctx.warn(f"{category.mention} is not a cache category.")

        await self.bot.db.execute(
            """
            UPDATE voicemaster.configuration
            SET cache_category = array_remove(cache_category, $2)
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            category.id
        )

        await ctx.approve(f"Removed {category.mention} from cache categories.")


    @voicemaster.group(
        name="calls",
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True) 
    async def voicemaster_calls(self, ctx: VitalContext):
        """
        Manage voice calls categories for voice channels
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT calls_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result or not result['calls_category']:
            return await ctx.warn("No calls categories configured.")

        categories = []
        for cat_id in result['calls_category']:
            category = ctx.guild.get_channel(cat_id)
            if category:
                channel_count = len(category.channels)
                categories.append(f"{category.mention} (`{channel_count}/50` channels)")
            else:
                categories.append(f"Unknown Category (`{cat_id}`)")

        embed = discord.Embed(
            title="Voice Calls Categories", 
            description="\n".join(categories) or "No valid calls categories found.",
            color=config.Color.default
        )
        await ctx.send(embed=embed)

    @voicemaster_calls.command(
        name="add",
        usage="<category>",
        example="#Voice Calls"
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_calls_add(self, ctx: VitalContext, *, category: discord.CategoryChannel):
        """
        Add a new calls category
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT calls_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result:
            return await ctx.warn("Server is not configured for VoiceMaster.")

        current_categories = result['calls_category'] or []
        
        if category.id in current_categories:
            return await ctx.warn(f"{category.mention} is already a calls category.")

        await self.bot.db.execute(
            """
            UPDATE voicemaster.configuration
            SET calls_category = array_append(calls_category, $2)
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            category.id
        )

        await ctx.approve(f"Added {category.mention} as a calls category.")

    @voicemaster_calls.command(
        name="remove",
        usage="<category>",
        example="#Voice Calls"
    )
    @commands.has_permissions(administrator=True)
    async def voicemaster_calls_remove(self, ctx: VitalContext, *, category: discord.CategoryChannel):
        """
        Remove a calls category
        """
        result = await self.bot.db.fetchrow(
            """
            SELECT calls_category FROM voicemaster.configuration
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not result or not result['calls_category']:
            return await ctx.warn("No calls categories configured.")

        if category.id not in result['calls_category']:
            return await ctx.warn(f"{category.mention} is not a calls category.")

        await self.bot.db.execute(
            """
            UPDATE voicemaster.configuration
            SET calls_category = array_remove(calls_category, $2)
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            category.id
        )

        await ctx.approve(f"Removed {category.mention} from calls categories.")



        




    