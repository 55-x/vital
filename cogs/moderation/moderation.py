"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import asyncio
import discord
import typing

from discord.ext import commands
from discord import Embed, Message, Member, HTTPException
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType, CheckFailure, BotMissingPermissions
from typing import Union, Optional, Literal
from discord.utils import utcnow

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext
from library.tools import human_timedelta, parse_eta, ratelimiter
from library.utilities.convertors.role import Role

from datetime import timedelta

async def strip_dangerous_roles(member: discord.Member, reason):
    """
    Removes all roles with dangerous permissions from a member.
    """

    DANGEROUS_PERMISSIONS = {
        'administrator',
        'manage_guild',
        'manage_roles',
        'manage_channels',
        'manage_messages',
        'manage_webhooks',
        'manage_nicknames',
        'moderate_members',
        'kick_members',
        'ban_members',
        'mention_everyone',
        'move_members',
        'deafen_members',
        'mute_members',
        'priority_speaker',
    }
    
    removed_roles = []
    kept_roles = []
    
    for role in member.roles:
        if role.is_default() or (role.managed and role == member.top_role):
            kept_roles.append(role)
            continue
            
        has_dangerous = any(
            getattr(role.permissions, perm, False)
            for perm in DANGEROUS_PERMISSIONS
        )
        
        if has_dangerous:
            removed_roles.append(role)
        else:
            kept_roles.append(role)
    
    if removed_roles:
        try:
            await member.remove_roles(*removed_roles, reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["manage_roles"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to remove roles for: {member.name} ({member.id})")
    
    return removed_roles, kept_roles

class Moderation(Cog, name="Moderation"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self._case_id_counter = None

    async def get_next_case_id(self, guild_id: int) -> int:
        """Get the next available case ID for a guild"""
        query = """
        INSERT INTO mod_case_counter (guild_id, last_case_id)
        VALUES ($1, 1)
        ON CONFLICT (guild_id) 
        DO UPDATE SET last_case_id = mod_case_counter.last_case_id + 1
        RETURNING last_case_id;
        """
        return await self.bot.db.fetchval(query, guild_id)

    async def log_mod_action(
        self,
        guild_id: int,
        user_id: int,
        moderator_id: int,
        action_type: str,
        reason: Optional[str] = None,
        message_link: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> int:
        """Log a moderation action and return the case ID"""
        
        case_id = await self.get_next_case_id(guild_id)
        
        query = """
        INSERT INTO mod_actions (
            case_id,
            guild_id, 
            user_id,
            moderator_id,
            action_type,
            reason,
            message_link,
            duration,
            created_at
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW())
        RETURNING case_id
        """
        await self.bot.db.execute(
            query,
            case_id,
            guild_id,
            user_id,
            moderator_id,
            action_type,
            reason,
            message_link,
            duration
        )
        
        return case_id

    def parse_vital_reason(self, reason: str) -> tuple[Optional[str], str]:
        """Helper function to parse Vital Moderation reason format"""
        try:
            if reason and reason.startswith("Vital Moderation:"):
                parts = reason.split(":", 2)
                if len(parts) >= 3:
                    mod_info = parts[1].strip()
                    actual_reason = parts[2].strip()
                    moderator = mod_info.split(" ")[0]
                    return moderator, actual_reason
        except Exception as e:
            print(f"Error parsing reason: {e}")
        return None, reason if reason else "No reason provided"

    async def _update_mod_stats(self, guild_id: int, user_id: int, action: str) -> None:
        """Helper method to update moderation stats"""
        try:
            await self.bot.db.execute("""
                INSERT INTO moderation_stats (guild_id, user_id, action_type, action_count, last_action) 
                VALUES ($1, $2, $3, 1, NOW()) 
                ON CONFLICT (guild_id, user_id, action_type) 
                DO UPDATE SET 
                action_count = moderation_stats.action_count + 1,
                last_action = NOW()
                """, guild_id, user_id, action)
        except Exception as error:
            print(f"Database error in _update_mod_stats: {error}")
            raise commands.CommandError(f"Unable to increment the value of the total actions: {error}")

    async def update_command_stats(self, ctx: commands.Context, action: str):
        """Update stats when using bot commands"""
        if ctx.guild is None:
            return
        await self._update_mod_stats(ctx.guild.id, ctx.author.id, action)

    async def _handle_audit_log(self, guild: discord.Guild, user_id: int, action_type: discord.AuditLogAction, stat_type: str):
        """Helper method to handle audit log checks"""
        try:
            async for entry in guild.audit_logs(limit=5, action=action_type):
                if entry.target and entry.target.id == user_id:
                    # Check if the entry is recent (within last 5 seconds)
                    if (discord.utils.utcnow() - entry.created_at).total_seconds() <= 5:
                        await self.log_mod_action(
                            guild_id=guild.id,
                            user_id=user_id,  # This should be the target's ID, not the moderator
                            moderator_id=entry.user.id,
                            action_type=stat_type,  # Use the stat_type parameter instead of entry.action
                            reason=entry.reason
                        )
                        await self._update_mod_stats(guild.id, entry.user.id, stat_type)
                        break
        except discord.Forbidden:
            print(f"Missing audit log permissions in guild {guild.id}")
        except Exception as error:
            print(f"Error checking audit logs: {error}")

    @Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        await self._handle_audit_log(guild, user.id, discord.AuditLogAction.ban, "ban")

    @Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self._handle_audit_log(guild, user.id, discord.AuditLogAction.unban, "unban")

    @Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self._handle_audit_log(member.guild, member.id, discord.AuditLogAction.kick, "kick")

    @Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if not before.is_timed_out() and after.is_timed_out():
            await self._handle_audit_log(after.guild, after.id, discord.AuditLogAction.member_update, "timeout")

    @Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        """Send DM notification when a user is banned"""
        try:
            async for entry in guild.audit_logs(action=discord.AuditLogAction.ban, limit=1):
                if entry.target.id == user.id:
                    try:
                        reason = entry.reason or "No reason provided"
                        moderator_name, parsed_reason = self.parse_vital_reason(reason)
                        moderator = moderator_name or entry.user

                        embed = discord.Embed(
                            color=config.Color.deny,
                            title="Banned",
                            timestamp=discord.utils.utcnow()
                        ).add_field(
                            name="You have been banned in",
                            value=f"{guild.name}",
                            inline=True
                        ).add_field(
                            name="Moderator",
                            value=f"{moderator}",
                            inline=True
                        ).add_field(
                            name="Reason",
                            value=f"{parsed_reason}",
                            inline=True
                        ).set_footer(
                            text="If you would like to dispute this punishment, contact a staff member."
                        )
                        
                        if guild.icon:
                            embed.set_thumbnail(url=guild.icon.url)

                        try:
                            await user.send(embed=embed)
                            print(f"Successfully sent ban DM to {user}")
                        except discord.Forbidden:
                            print(f"Could not DM user {user} - DMs closed")
                        except Exception as e:
                            print(f"Error sending ban DM: {e}")
                        break
                    except Exception as e:
                        print(f"Error processing ban entry: {e}")
        except Exception as e:
            print(f"Error checking audit logs: {e}")

    @Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Send DM notification when a user is kicked"""
        try:
            async for entry in member.guild.audit_logs(action=discord.AuditLogAction.kick, limit=1):
                if entry.target.id == member.id:
                    try:
                        reason = entry.reason or "No reason provided"
                        moderator_name, parsed_reason = self.parse_vital_reason(reason)
                        moderator = moderator_name or entry.user

                        embed = discord.Embed(
                            color=config.Color.deny,
                            title="Kicked",
                            timestamp=discord.utils.utcnow()
                        ).add_field(
                            name="You have been kicked from",
                            value=f"{member.guild.name}",
                            inline=True
                        ).add_field(
                            name="Moderator",
                            value=f"{moderator}",
                            inline=True
                        ).add_field(
                            name="Reason",
                            value=f"{parsed_reason}",
                            inline=True
                        ).set_footer(
                            text="If you would like to dispute this punishment, contact a staff member."
                        )
                        
                        if member.guild.icon:
                            embed.set_thumbnail(url=member.guild.icon.url)

                        try:
                            await member.send(embed=embed)
                            print(f"Successfully sent kick DM to {member}")
                        except discord.Forbidden:
                            print(f"Could not DM user {member} - DMs closed")
                        except Exception as e:
                            print(f"Error sending kick DM: {e}")
                        break
                    except Exception as e:
                        print(f"Error processing kick entry: {e}")
        except Exception as e:
            print(f"Error checking audit logs: {e}")

    @Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """Send DM notification when a user is timed out"""
        try:
            if not before.is_timed_out() and after.is_timed_out():
                async for entry in after.guild.audit_logs(action=discord.AuditLogAction.member_update, limit=1):
                    if entry.target.id == after.id:
                        try:
                            reason = entry.reason or "No reason provided"
                            moderator_name, parsed_reason = self.parse_vital_reason(reason)
                            moderator = moderator_name or entry.user

                            timeout_duration = after.timed_out_until - discord.utils.utcnow()
                            hours = timeout_duration.total_seconds() / 3600
                            duration_text = f"{hours:.1f} hours" if hours >= 1 else f"{timeout_duration.total_seconds() / 60:.0f} minutes"

                            embed = discord.Embed(
                                color=config.Color.deny,
                                title="Timed Out",
                                timestamp=discord.utils.utcnow()
                            ).add_field(
                                name="You have been timed out in",
                                value=f"{after.guild.name}",
                                inline=True
                            ).add_field(
                                name="Moderator",
                                value=f"{moderator}",
                                inline=True
                            ).add_field(
                                name="Duration",
                                value=duration_text,
                                inline=True
                            ).add_field(
                                name="Reason",
                                value=f"{parsed_reason}",
                                inline=False
                            ).set_footer(
                                text="If you would like to dispute this punishment, contact a staff member."
                            )
                            
                            if after.guild.icon:
                                embed.set_thumbnail(url=after.guild.icon.url)

                            try:
                                await after.send(embed=embed)
                                print(f"Successfully sent timeout DM to {after}")
                            except discord.Forbidden:
                                print(f"Could not DM user {after} - DMs closed")
                            except Exception as e:
                                print(f"Error sending timeout DM: {e}")
                            break
                        except Exception as e:
                            print(f"Error processing timeout entry: {e}")
        except Exception as e:
            print(f"Error checking audit logs: {e}")

    @Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        """Send DM notification when a user is unbanned"""
        try:
            async for entry in guild.audit_logs(action=discord.AuditLogAction.unban, limit=1):
                if entry.target.id == user.id:
                    try:
                        reason = entry.reason or "No reason provided"
                        moderator_name, parsed_reason = self.parse_vital_reason(reason)
                        moderator = moderator_name or entry.user

                        embed = discord.Embed(
                            color=config.Color.approve,
                            title="Unbanned",
                            timestamp=discord.utils.utcnow()
                        ).add_field(
                            name="You have been unbanned from",
                            value=f"{guild.name}",
                            inline=True
                        ).add_field(
                            name="Moderator",
                            value=f"{moderator}",
                            inline=True
                        ).add_field(
                            name="Reason",
                            value=f"{parsed_reason}",
                            inline=True
                        ).set_footer(
                            text="You can now rejoin the server."
                        )
                        
                        if guild.icon:
                            embed.set_thumbnail(url=guild.icon.url)

                        try:
                            await user.send(embed=embed)
                            print(f"Successfully sent unban DM to {user}")
                        except discord.Forbidden:
                            print(f"Could not DM user {user} - DMs closed")
                        except Exception as e:
                            print(f"Error sending unban DM: {e}")
                        break
                    except Exception as e:
                        print(f"Error processing unban entry: {e}")
        except Exception as e:
            print(f"Error checking audit logs: {e}")

    @Cog.listener("on_member_join")
    async def auto_hardban(self, member: discord.Member):

        try:
            user = await self.bot.db.fetchrow(
                """
                SELECT user_id FROM hardbans
                WHERE guild_id = $1 AND user_id = $2
                """,
                member.guild.id, member.id
            )
            if not user:
                return
            
            await member.ban(
                reason=(
                    f"Banned due to Hardban Issued by an Antinuke Admin."
                )
            )

        except Exception as error:
            return


    @Cog.listener("on_member_join")
    async def autorole_add(self, member: discord.Member):
        """
        Automatically adds configured roles to new members when they join.
        """
        try:
            # Skip bots if configured
            if member.bot:
                return

            # Fetch autorole configuration for this guild
            query = "SELECT role_id FROM autorole WHERE guild_id = $1;"
            roles = await self.bot.db.fetchval(query, member.guild.id)
            
            if not roles:
                return
                
            roles_to_add = []
            for role_id in roles:
                role = member.guild.get_role(role_id)
                if not role or role in member.roles:
                    continue
                roles_to_add.append(role)
            
            if not roles_to_add:
                return

            # Check ratelimit - 5 role adds per 10 seconds per guild
            bucket_key = f"autorole:{member.guild.id}"
            if retry_after := ratelimiter(bucket=bucket_key, key=member.guild.id, rate=5, per=10):
                print(f"Autorole ratelimited in guild {member.guild.id} for {retry_after:.2f}s")
                # Queue the role add for later if needed
                await asyncio.sleep(retry_after)
            
            try:
                await member.add_roles(
                    *roles_to_add, 
                    reason=f"Vital Moderation: Autorole for {member} ({member.id})",
                    atomic=True
                )
            except discord.Forbidden:
                print(f"Missing permissions to add roles in guild {member.guild.id}")
            except discord.HTTPException as e:
                if e.code == 429:  # Hit Discord's ratelimit
                    print(f"Discord ratelimit hit in guild {member.guild.id}")
                    await asyncio.sleep(e.retry_after)
                    # Retry once after ratelimit
                    try:
                        await member.add_roles(
                            *roles_to_add,
                            reason=f"Vital Moderation: Autorole for {member} ({member.id})",
                            atomic=True
                        )
                    except Exception as e:
                        print(f"Failed to add roles after retry: {e}")
                else:
                    print(f"HTTP error adding roles: {e}")

        except Exception as e:
            print(f"Error in autorole: {e}")
        
    @command(
        name="history",
        usage="(user) (type) (days)",
        example="@ozu ban 30"
    )
    @commands.has_permissions(view_audit_log=True)
    async def history(
        self, 
        ctx: VitalContext, 
        user: discord.Member = None,
        action_type: Optional[Literal["ban", "kick", "timeout"]] = None,
        days: Optional[int] = None
    ) -> discord.Message:
        """
        Check moderation history for a user
        """

        if not user:
            user = ctx.author
        
        # Build the query based on filters
        query = """
        SELECT 
            case_id,
            action_type,
            reason,
            moderator_id,
            message_link,
            duration,
            created_at
        FROM mod_actions
        WHERE user_id = $1 
        AND guild_id = $2
        """
        params = [user.id, ctx.guild.id]
        
        if action_type:
            query += " AND LOWER(action_type) = LOWER($3)"
            params.append(action_type)
            
        if days:
            query += " AND created_at > NOW() - ($4 || ' days')::INTERVAL"
            params.append(str(days))
            
        query += " ORDER BY created_at DESC"
        
        records = await self.bot.db.fetch(query, *params)
        
        if not records:
            return await ctx.warn(
                f"No moderation history found for {user.mention}" +
                (f" in the last {days} days" if days else "") +
                (f" for action type: {action_type}" if action_type else "")
            )

        # Get action type counts
        action_counts = {}
        for record in records:
            action_type = record['action_type']
            action_counts[action_type] = action_counts.get(action_type, 0) + 1

        description = [f"History for {user.mention}\n\n**Action Summary:**"]
        description.extend(f"`{action}`: {count}" for action, count in action_counts.items())
        description.append("\n**Recent Actions:**")

        # Add all actions to description
        for record in records:
            moderator = ctx.guild.get_member(record['moderator_id']) or f"Unknown ({record['moderator_id']})"
            
            case_info = [
                f"**Case #{record['case_id']}** • {record['action_type']} • {discord.utils.format_dt(record['created_at'], 'R')}",
                f"**Moderator:** {moderator}",
                f"**Reason:** {record['reason'] or 'No reason provided'}"
            ]
            
            if record['duration']:
                case_info.append(f"**Duration:** {timedelta(seconds=record['duration'])}")
                
            if record['message_link']:
                case_info.append(f"**[Jump to Message]({record['message_link']})**")
                
            description.append("\n".join(case_info) + "\n")

        embed = discord.Embed(
            title="Moderation History",
            description="\n".join(description),
            color=ctx.color
        )
        
        footer_text = []
        if days:
            footer_text.append(f"Showing last {days} days")
        if action_type:
            footer_text.append(f"Filtered by {action_type}")
            
        if footer_text:
            embed.set_footer(text=" • ".join(footer_text))

        return await ctx.paginate(embed)
            
    @command(
        name="moderationmetrics",
        aliases=["modstats"]
    )
    async def moderation_metrics(self, ctx: VitalContext):
        """View your moderation action metrics"""
        
        # Get current stats for the user
        today = await self.bot.db.fetch("""
            SELECT action_type, SUM(action_count) as count 
            FROM moderation_stats
            WHERE guild_id = $1 AND user_id = $2
            AND last_action >= CURRENT_DATE
            GROUP BY action_type
        """, ctx.guild.id, ctx.author.id)

        week = await self.bot.db.fetch("""
            SELECT action_type, SUM(action_count) as count
            FROM moderation_stats 
            WHERE guild_id = $1 AND user_id = $2
            AND last_action >= CURRENT_DATE - INTERVAL '7 days'
            GROUP BY action_type
        """, ctx.guild.id, ctx.author.id)

        all_time = await self.bot.db.fetch("""
            SELECT action_type, SUM(action_count) as count
            FROM moderation_stats
            WHERE guild_id = $1 AND user_id = $2
            GROUP BY action_type
        """, ctx.guild.id, ctx.author.id)

        embed = discord.Embed(
            title=f"Moderation Metrics for {ctx.author}",
            color=config.Color.info,
            timestamp=discord.utils.utcnow()
        )

        def format_stats(stats):
            if not stats:
                return "No actions"
            
            formatted = []
            for row in stats:
                action = str(row['action_type']).capitalize()
                count = int(row['count'])  # Convert to int to remove decimal places
                formatted.append(f"**{action}**: `{count:,}`")
            
            return "\n".join(formatted) if formatted else "No actions"

        embed.add_field(
            name="Today",
            value=format_stats(today),
            inline=True
        )

        embed.add_field(
            name="Last 7 Days", 
            value=format_stats(week),
            inline=True
        )

        embed.add_field(
            name="All Time",
            value=format_stats(all_time),
            inline=True
        )

        await ctx.send(embed=embed)

    @group(
        name="hardban",
        usage="(member) (reason)", 
        example="@ozu loser ah",
        aliases=["hb"],
        invoke_without_command=True
    )
    async def hardban(self, ctx: VitalContext, member: discord.Member | discord.User = None, *, reason: str = "Hardban Issued by Antinuke Admin") -> discord.Message:
        """
        Hardban a user from the server.
        """

        # Check if user is antinuke admin
        admins = set(
            await self.bot.db.fetchval(
                """
                SELECT admins FROM antinuke 
                WHERE guild_id = $1
                """,
                ctx.guild.id,
            )
            or []
        )
        admins.add(ctx.guild.owner_id)

        if not ctx.author.id in admins:
            return await ctx.warn("You must be an **antinuke admin** to run this command.")
        
        if not member:
            return await ctx.send_help()
        
        try:
            # Check if already hardbanned
            check = await self.bot.db.fetchrow(
                """
                SELECT user_id FROM hardbans
                WHERE guild_id = $1 AND user_id = $2
                """, 
                ctx.guild.id, member.id
            )
            if check:
                return await ctx.warn(f"That user is already hard banned.")
        except:
            raise commands.CommandError("The provided member is invalid.")
        
        # Ban member and add to hardbans
        await ctx.guild.ban(
            member,
            delete_message_days=7,
            reason=reason
        )

        await self.update_command_stats(ctx, "hardban")

        await self.bot.db.execute(
            """
            INSERT INTO hardbans (guild_id, user_id)
            VALUES ($1, $2)
            """,
            ctx.guild.id, member.id
        )

        return await ctx.approve(f"Successfully hardbanned {member} (`{member.id}`)")
    
    @hardban.command(
        name="unbanall",
        aliases=["removeall", "clearall"]
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def hardban_unbanall(self, ctx: VitalContext) -> None:
        """
        Unban all hardbanned users from the server and remove their hardbans.
        """
        # Check if user is antinuke admin
        admins = set(
            await self.bot.db.fetchval(
                """
                SELECT admins FROM antinuke 
                WHERE guild_id = $1
                """,
                ctx.guild.id,
            )
            or []
        )
        admins.add(ctx.guild.owner_id)

        if not ctx.author.id in admins:
            return await ctx.warn("You must be an **antinuke admin** to run this command.")

        # Get all hardbanned users
        hardbanned = await self.bot.db.fetch(
            """
            SELECT user_id FROM hardbans
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )

        if not hardbanned:
            return await ctx.warn("There are no hardbanned users in this server.")

        class UnbanAllView(discord.ui.View):
            def __init__(self):
                super().__init__(timeout=60)
                self.value = None

            @discord.ui.button(label="Approve", style=discord.ButtonStyle.green)
            async def approve(self, interaction: discord.Interaction, _: discord.ui.Button):
                if interaction.user.id != ctx.author.id:
                    return await interaction.response.send_message(
                        embed=discord.Embed(
                            color=config.Color.warn,
                            description=f"{config.Emote.warn} {interaction.user.mention}: You cannot interact with this!"
                        ), ephemeral=True)
                
                status_embed = discord.Embed(
                    description=f"{config.Emote.warn} {interaction.user.mention}: Unbanning {len(hardbanned):,} users...",
                    color=config.Color.warn
                )
                await interaction.response.edit_message(embed=status_embed, view=None)

                success = 0
                failed = 0

                for record in hardbanned:
                    try:
                        user_id = record['user_id']
                        user = discord.Object(id=user_id)
                        await ctx.guild.unban(
                            user,
                            reason=f"Mass hardban removal by {ctx.author} ({ctx.author.id})"
                        )
                        await self.update_command_stats(ctx, "unban")
                        success += 1
                    except:
                        failed += 1

                try:
                    # Remove all hardbans
                    await ctx.bot.db.execute(
                        """
                        DELETE FROM hardbans
                        WHERE guild_id = $1
                        """,
                        ctx.guild.id
                    )

                    result = f"Successfully unbanned {success:,} user{'s' if success != 1 else ''}"
                    if failed > 0:
                        result += f" ({failed:,} failed)"

                    final_embed = discord.Embed(
                        description=result,
                        color=config.Color.approve
                    )
                    await interaction.message.edit(embed=final_embed)

                except Exception as e:
                    error_embed = discord.Embed(
                        description=f"{config.Emote.warn} {interaction.user.mention}: Contact the developer: {e}",
                        color=config.Color.warn
                    )

                    await interaction.message.edit(embed=error_embed)

            @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
            async def decline(self, interaction: discord.Interaction, _: discord.ui.Button):
                if interaction.user.id != ctx.author.id:
                    return await interaction.response.send_message(
                        embed=discord.Embed(
                            color=config.Color.warn,
                            description=f"{config.Emote.deny} {interaction.user.mention}: You cannot interact with this!"
                        ), ephemeral=True)
                
                cancel_embed = discord.Embed(
                    description="Mass unban cancelled.",
                    color=config.Color.deny
                )
                await interaction.response.edit_message(embed=cancel_embed, view=None)

        initial_embed = discord.Embed(
            description=f"Are you sure you want to unban {len(hardbanned):,} hardbanned user{'s' if len(hardbanned) != 1 else ''}?",
            color=discord.Color.yellow()
        )
        
        await ctx.send(embed=initial_embed, view=UnbanAllView())
    
    @hardban.command(
        name="list",
    )
    async def hardban_list(self, ctx: VitalContext) -> discord.Message:
        """
        View the hardbanned users of the server.
        """

        # Check if user is antinuke admin
        admins = set(
            await self.bot.db.fetchval(
                """
                SELECT admins FROM antinuke 
                WHERE guild_id = $1
                """,
                ctx.guild.id,
            )
            or []
        )
        admins.add(ctx.guild.owner_id)

        if not ctx.author.id in admins:
            return await ctx.warn("You must be an **antinuke admin** to run this command.")
        
        await ctx.message.add_reaction("✅")

        users = await self.bot.db.fetch(
            """
            SELECT user_id FROM hardbans
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        if not users:
            return await ctx.warn("There are no members that are hardbanned.")
        
        description = []
        for record in users:
            try:
                user = await self.bot.fetch_user(record['user_id'])
                description.append(f"{user.name} ({user.id})")
            except discord.NotFound:
                description.append(f"Unknown User ({record['user_id']})")
            
        embed = discord.Embed(
            color=config.Color.default,
            description="\n".join(description),
            title="Hardbanned Users"
        )
        
        return await ctx.paginate(embed)

    @command(
        name='kick',
        usage='<member> (reason)',
        example='@ozu spamming images',
        aliases=["k"]
    )
    @commands.has_permissions(kick_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def kick(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> None:
        """
        Kick a member from the server
        """

        if not member:
            return await ctx.send_help()

        if member.id == ctx.author.id:
            return await ctx.deny("You can't kick yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't kick me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't kick someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot kick **vital** developers.")
        
        if member.id in config.admin_ids:
            return await ctx.deny("You cannot kick **vital** staff.")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't kick a member that is pending.")
            
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await member.kick(reason=x)
            await self.update_command_stats(ctx, "kick")
            await ctx.send(embed=Embed(description=f"**{member}** has been kicked."))

    @command(
        name='ban',
        usage='<member> (reason)',
        example='@ozu spamming',
        aliases=['b']
    )
    @has_permissions(ban_members=True)
    @cooldown(1, 5, BucketType.user)
    async def ban(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> None:
        """
        Ban a member from the server
        """
        if not member:
            return await ctx.send_help()

        # Standard permission checks 
        if member.id == ctx.author.id:
            return await ctx.deny("You can't ban yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't ban me.")
        
        if member.top_role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't ban someone with a higher or equal role.")

        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot ban vital developers.")
        
        if member.id in config.admin_ids:
            return await ctx.deny("You cannot ban vital staff members.")

        # Check if member is in guild and not pending
        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't ban a member that is pending verification.")
            
            try:
                x = f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}"
                await member.ban(reason=x, delete_message_days=0)
                await self.update_command_stats(ctx, "ban")
                
                embed = Embed(
                    color=config.Color.approve,
                    description=f"{config.Emote.approve} Successfully banned {member.mention}"
                )
                embed.set_footer(text=f"User ID: {member.id}")
                
                return await ctx.send(embed=embed)
                
            except discord.Forbidden:
                return await ctx.deny("I don't have permission to ban that member.")
            except discord.HTTPException as e:
                return await ctx.deny(f"Failed to ban member: {e}")

    @command(
        name='unban',
        usage='<user_id> (reason)',
        example='123456789012345678 no reason', 
        aliases=['ub']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unban(self, ctx: VitalContext, user_id: int = None, *, reason: str = "No reason provided.") -> None:
        """
        Unban a member from the server
        """

        if not user_id:
            return await ctx.send_help()

        if user_id == ctx.author.id:
            return await ctx.deny("You can't unban yourself.")
        
        if user_id == self.bot.user.id:
            return await ctx.deny("You can't unban me.")
        
        if user_id in self.bot.owner_ids:
            return await ctx.deny("🙍‍♂️")

        try:
            user = await self.bot.fetch_user(user_id)
        except discord.NotFound:
            return await ctx.deny("User not found.")

        # Check if user is hardbanned
        check = await self.bot.db.fetchrow(
            """
            SELECT user_id FROM hardbans
            WHERE guild_id = $1 AND user_id = $2
            """, 
            ctx.guild.id, user_id
        )

        if check:

        # Check if user is antinuke admin
            admins = set(
                await self.bot.db.fetchval(
                    """
                    SELECT admins FROM antinuke 
                    WHERE guild_id = $1
                    """,
                    ctx.guild.id,
                )
                or []
            )
            admins.add(ctx.guild.owner_id)

            if not ctx.author.id in admins:
                return await ctx.warn("You must be an **antinuke admin** to run this command.")
            # Create buttons
            class UnbanView(discord.ui.View):
                def __init__(self):
                    super().__init__(timeout=60)
                
                @discord.ui.button(label="Approve", style=discord.ButtonStyle.green)
                async def approve(self, interaction: discord.Interaction, _: discord.ui.Button):
                    if interaction.user.id != ctx.author.id:
                        return await interaction.response.send_message("This is not your button!", ephemeral=True)
                    
                    try:
                        # Remove hardban
                        await ctx.bot.db.execute(
                            """
                            DELETE FROM hardbans 
                            WHERE guild_id = $1 AND user_id = $2
                            """,
                            ctx.guild.id, user_id
                        )
                        
                        # Unban user
                        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
                        await ctx.guild.unban(user, reason=x)
                        await Moderation.update_command_stats(ctx, "unban")
                        
                        await interaction.response.edit_message(
                            embed=discord.Embed(description=f"Successfully unbanned and removed hardban for **{user}**"),
                            view=None
                        )
                    except Exception as e:
                        await interaction.response.edit_message(
                            embed=discord.Embed(description=f"Failed to unban user: {e}"),
                            view=None
                        )

                @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
                async def decline(self, interaction: discord.Interaction, _: discord.ui.Button):
                    if interaction.user.id != ctx.author.id:
                        return await interaction.response.send_message("This is not your button!", ephemeral=True)
                    
                    await interaction.response.edit_message(
                        embed=discord.Embed(description="Unban cancelled."),
                        view=None
                    )

            embed = discord.Embed(description=f"This user is hardbanned. Would you like to remove their hardban and unban them?")
            return await ctx.send(embed=embed, view=UnbanView())

        try:
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await ctx.guild.unban(user, reason=x)
            await self.update_command_stats(ctx, "unban")
            await ctx.send(embed=Embed(description=f"**{user}** has been unbanned."))
        except discord.NotFound:
            return await ctx.deny("User not found in the ban list.")

    @command(
        name='massunban',
        usage='(reason)',
        example='feeling generous',
        aliases=['mub', 'unbanall']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 30, commands.BucketType.guild)
    async def massunban(self, ctx: VitalContext, *, reason: str = "No reason provided.") -> discord.Message:
        """
        Unbans everyone currently banned from the server.
        """

        bans = [ban async for ban in ctx.guild.bans()]
        if not bans:
            return await ctx.warn("There are no banned members.")

        estimated_seconds = round(len(bans) * 1.5)
        estimated_time = f"{estimated_seconds // 60}m {estimated_seconds % 60}s" if estimated_seconds >= 60 else f"{estimated_seconds}s"

        message = await ctx.send(embed=Embed(
            description=f"🔄 Starting to unban {len(bans)} user(s)...\nEstimated time to complete: **{estimated_time}**"
        ))

        successful = []
        failed = []

        for ban_entry in bans:
            user = ban_entry.user

            if user.id in (ctx.author.id, self.bot.user.id, *self.bot.owner_ids):
                failed.append((user.id, "Skipped protected user."))
                continue

            try:
                x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
                await ctx.guild.unban(user, reason=x)
                await self.update_command_stats(ctx, "unban")
                successful.append(str(user))
            except discord.Forbidden:
                failed.append((user.id, "Missing permissions."))
            except Exception as e:
                failed.append((user.id, f"Error: {e}"))

            await asyncio.sleep(1.5)

        summary = f"{config.Emote.approve} Unbanned {len(successful)} user(s).\n"
        if failed:
            summary += f"\n{config.Emote.deny} Failed to unban {len(failed)}:\n" + "\n".join(f"- `{uid}`: {error}" for uid, error in failed)

        await message.edit(embed=Embed(description=summary))

    
    @command(
        name='timeout',
        usage='<member> <duration> (reason)',
        example='@ozu 1h spamming',
        aliases=['tm', "to"]
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def timeout(self, ctx: VitalContext, member: Member = None, duration: str  = None, *, reason: str = "No reason provided") -> discord.Message:
        """
        Timeout a member from the server.
        """

        if not member:
            return await ctx.send_help()

        if member.id == ctx.author.id:
            return await ctx.deny("You can't timeout yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't timeout me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't timeout someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot timeout vital developers.")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't timeout a member that is pending.")
            
            if not duration:
                duration = "10m"
            
            try:
                eta = parse_eta(duration)
            except ValueError:
                return await ctx.deny("Invalid duration.")

            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await member.timeout(eta, reason=x)
            await self.update_command_stats(ctx, "timeout")
            await ctx.send(embed=Embed(description=f"**{member}** has been timed out for {duration}."))

    @command(
        name='untimeout',
        usage='<member> (reason)',
        example='@ozu feeling generous',
        aliases=['ut', 'uto']
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def untimeout(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> discord.Message:
        """
        Untimeout a member from the server
        """

        if not member:
            return await ctx.send_help()

        if member.id == ctx.author.id:
            return await ctx.deny("You can't untimeout yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't untimeout me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't untimeout someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("🙍‍♂️")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't untimeout a member that is pending.")
            
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            
            await member.timeout(None, reason=x)
            await self.update_command_stats(ctx, "untimeout")
            await ctx.send(embed=Embed(description=f"**{member}** has been untimed out."))

    @group(
        name='purge',
        usage='<amount> (reason)',
        example='100 meow',
        invoke_without_command=True
    )
    @has_permissions(manage_messages=True)
    @cooldown(1, 5, commands.BucketType.channel)
    async def purge(self, ctx: VitalContext, amount: int, *, reason: str = "No reason provided.") -> None:
        """
        Purge messages from the channel
        """

        if not amount:
            return await ctx.send_help()
        
        if amount > 100:
            return await ctx.deny("You can only purge up to **100** messages at a time.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        deleted = await ctx.channel.purge(limit=amount + 1, reason=x)
        await self.update_command_stats(ctx, "purge")
        await ctx.send(embed=Embed(description=f"Purged {len(deleted)} messages."), delete_after=5)

    @purge.command(
        name="member",
        usage="<member> (amount) (reason)",
        example="@ozu 10 meow",
        aliases=["m"]
    )
    @commands.has_permissions(manage_messages=True)
    async def purge_member(
        self,
        ctx: VitalContext,
        member: discord.Member | Member = None,
        amount: int = 10,
        *,
        reason: str = "No reason provided."
    ):
        """
        Purge messages from a specified member.
        """

        if not member:
            return await ctx.send_help()

        if amount < 1:
            return await ctx.deny("Please provide a valid amount greater than 0.")

        if amount > 100:
            return await ctx.deny("You can only purge up to **100** messages at a time.")

        reason = f"Vital Moderation: {ctx.author} ({ctx.author.id}) — {reason}"

        def is_target_user(msg: discord.Message):
            return msg.author.id == member.id

        try:
            await ctx.message.delete()
            deleted = await ctx.channel.purge(limit=amount + 100, check=is_target_user, reason=reason, before=ctx.message)
            deleted = deleted[:amount]
            count = len(deleted)

            await self.update_command_stats(ctx, "purge")
            message = await ctx.approve(
                f"Successfully purged **{count}** messages from {member.mention}.",
                delete_after=5
            )

        except discord.Forbidden:
            await ctx.deny("I don't have permission to delete messages in this channel.")
        except discord.HTTPException as e:
            await ctx.deny(f"An error occurred while purging: `{e}`")

    @command(
        name='lock',
        usage='<channel> (reason)',
        example='#general too much spam',
        aliases=['l']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def lock(self, ctx: VitalContext, channel: discord.TextChannel = None, reason: str = "No reason provided.") -> None:
        """
        Lock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=False, reason=x)
        await ctx.send(embed=Embed(description=f"**{channel}** has been locked."))

    @command(
        name='unlock',
        usage='<channel> (reason)',
        example='#general no more spam',
        aliases=['ul']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unlock(self, ctx: VitalContext, channel: discord.TextChannel = None, *, reason: str = "No reason provided.") -> None:
        """
        Unlock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=True, reason=x)
        await ctx.send(embed=Embed(description=f"**{channel}** has been unlocked."))

    @Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Save member's roles when they leave."""
        try:
            role_ids = [r.id for r in member.roles if not r.is_default()]
            if role_ids:
                await self.bot.db.execute(
                    """
                    INSERT INTO role_history (guild_id, user_id, role_ids)
                    VALUES ($1, $2, $3)
                    """,
                    member.guild.id, member.id, role_ids
                )
        except Exception as e:
            print(f"Failed to save role history: {e}")
    
    @group(
        name='role',
        usage='<member> <role(s)> (reason)',
        example='@ozu owners @developers',
        aliases=['r'],
        invoke_without_command=True,
        information={
            "note": "Multiple Roles Allowed"
        }
    )
    @has_permissions(manage_roles=True)
    @cooldown(1, 2.5, commands.BucketType.user)
    async def role(self, ctx: VitalContext, member: discord.Member = None, roles: Greedy[Union[discord.Role | Role]] = None, *, reason: str = "No reason provided.") -> None:
        """
        Add or remove roles from a member.
        """
        if not member:
            return await ctx.send_help()
            
        if not roles:
            return await ctx.warn("Please provide at least one role to add/remove.")

        resolved_roles = []
        invalid_roles = []

        # Validate and resolve roles
        for role in roles:
            if isinstance(role, str):
                resolved = ctx.find_role(role)
                if not resolved:
                    invalid_roles.append(role)
                    continue
                role = resolved
                
            if role.position >= ctx.author.top_role.position:
                return await ctx.deny(f"You cannot manage {role.mention} as it is above your highest role.")
                
            if role.position >= ctx.guild.me.top_role.position:
                return await ctx.deny(f"I cannot manage {role.mention} as it is above my highest role.")
                
            if role.is_default():
                return await ctx.deny("You cannot manage the @everyone role.")
                
            resolved_roles.append(role)

        if not resolved_roles:
            if invalid_roles:
                return await ctx.warn(f"No valid roles found. Invalid roles: `{', '.join(invalid_roles)}`")
            return await ctx.warn("No valid roles were provided.")

        added = []
        removed = []
        failed = []

        # Process role changes
        for role in resolved_roles:
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason=f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}")
                    removed.append(role)
                else:
                    await member.add_roles(role, reason=f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}")
                    added.append(role)
            except discord.Forbidden:
                failed.append(role)
            except discord.HTTPException:
                failed.append(role)

        # Build response message
        messages = []
        if added:
            messages.append(f"{config.Emote.approve} Added: {', '.join(r.mention for r in added)}")
        if removed:
            messages.append(f"{config.Emote.approve} Removed: {', '.join(r.mention for r in removed)}")
        if failed:
            messages.append(f"{config.Emote.deny} Failed: {', '.join(r.mention for r in failed)}")

        if not messages:
            return await ctx.warn("No role changes were made.")

        return await ctx.send(embed=Embed(
            colour=config.Color.approve if not failed else config.Color.warn,
            description=f"Role changes for {member.mention}:\n" + "\n".join(messages)
        ))

    @role.command(
        name='add',
        usage='<member> <role> (reason)',
        example='@ozu @admin being cool'
    )
    @has_permissions(manage_roles=True)
    async def role_add(self, ctx: VitalContext, member: discord.Member, role: discord.Role, *, reason: str = "No reason provided"):
        """Add a role to a member."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")
            
        if role in member.roles:
            return await ctx.deny(f"{member.mention} already has {role.mention}")
            
        try:
            await member.add_roles(role, reason=f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}")
            await ctx.approve(f"Added {role.mention} to {member.mention}")
        except Exception as e:
            await ctx.error(f"Failed to add role: {e}")

    @role.group(
        name='all',
        usage='<role> (reason)',
        example='@member new role for everyone'
    )
    @has_permissions(manage_roles=True)
    @commands.max_concurrency(1, per=commands.BucketType.guild)
    async def role_all(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Add a role to all members."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Adding {role.mention} to all members...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in ctx.guild.members:
                if role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"Vital Moderation: Mass role add by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)  # Rate limit prevention
                    except:
                        failed += 1

        await msg.edit(content=f"Added {role.mention} to {success} members" + (f" ({failed} failed)" if failed else ""))

    @role.group(
        name='bots',
        usage='<role> (reason)',
        example='@bots bot role'
    )
    @has_permissions(manage_roles=True)
    async def role_bots(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Add a role to all bots."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Adding {role.mention} to all bots...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in ctx.guild.members:
                if member.bot and role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"Vital Moderation: Bot role add by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Added {role.mention} to {success} bots" + (f" ({failed} failed)" if failed else ""))

    @role.group(
        name='humans',
        usage='<role> (reason)', 
        example='@humans human role'
    )
    @has_permissions(manage_roles=True)
    async def role_humans(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Add a role to all human members."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Adding {role.mention} to all humans...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in ctx.guild.members:
                if not member.bot and role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"Vital Moderation: Human role add by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Added {role.mention} to {success} humans" + (f" ({failed} failed)" if failed else ""))
        

    @role.group(
        name='has',
        usage='<target_role> <role_to_add> (reason)',
        example='@members @active has been active'
    )
    @has_permissions(manage_roles=True)
    async def role_has(self, ctx: VitalContext, target_role: discord.Role, role_to_add: discord.Role, *, reason: str = "No reason provided"):
        """Add a role to everyone who has a specific role."""
        
        if any(r >= ctx.author.top_role for r in (target_role, role_to_add)) and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Adding {role_to_add.mention} to members with {target_role.mention}...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in target_role.members:
                if role_to_add not in member.roles:
                    try:
                        await member.add_roles(role_to_add, reason=f"Vital Moderation: Role has by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Added {role_to_add.mention} to {success} members with {target_role.mention}" + (f" ({failed} failed)" if failed else ""))

    @role.command(
        name='restore',
        usage='<member>',
        example='@ozu'
    )
    @has_permissions(manage_roles=True)
    async def role_restore(self, ctx: VitalContext, member: discord.Member):
        """Restore a member's previous roles."""
        
        # Fetch previous roles from database
        roles = await self.bot.db.fetch(
            """
            SELECT role_ids FROM role_history 
            WHERE guild_id = $1 AND user_id = $2 
            ORDER BY timestamp DESC LIMIT 1
            """,
            ctx.guild.id, member.id
        )
        
        if not roles:
            return await ctx.warn("No role history found for this member")
            
        role_ids = roles[0]['role_ids']
        roles_to_add = []
        invalid_roles = []
        
        for role_id in role_ids:
            role = ctx.guild.get_role(role_id)
            if role and role < ctx.author.top_role:
                roles_to_add.append(role)
            elif role:
                invalid_roles.append(role)
                
        if not roles_to_add:
            return await ctx.warn("No valid roles to restore")
            
        try:
            await member.add_roles(*roles_to_add, reason=f"Vital Moderation: Role restore by {ctx.author} ({ctx.author.id})")
            msg = f"Restored {len(roles_to_add)} roles to {member.mention}"
            if invalid_roles:
                msg += f"\nCouldn't restore {len(invalid_roles)} roles due to hierarchy"
            await ctx.approve(msg)
        except Exception as e:
            await ctx.error(f"Failed to restore roles: {e}")

    @role.command(
        name='mentionable',
        usage='<role> <true/false>',
        example='@role true',
        aliases=['mention']
    )
    @has_permissions(manage_roles=True)
    async def role_mentionable(self, ctx: VitalContext, role: discord.Role, mentionable: bool):
        """Toggle whether a role is mentionable."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")
            
        try:
            await role.edit(mentionable=mentionable, reason=f"Vital Moderation: Mentionable toggle by {ctx.author} ({ctx.author.id})")
            await ctx.approve(f"Made {role.mention} {'mentionable' if mentionable else 'unmentionable'}")
        except Exception as e:
            await ctx.error(f"Failed to update role: {e}")

    # Remove variants for mass commands
    @role.command(
        name='remove',
        usage='<member> <role> (reason)',
        example='@ozu @admin no longer admin'
    )
    @has_permissions(manage_roles=True)
    async def role_remove(self, ctx: VitalContext, member: discord.Member, role: discord.Role, *, reason: str = "No reason provided"):
        """Remove a role from a member."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")
            
        if role not in member.roles:
            return await ctx.deny(f"{member.mention} doesn't have {role.mention}")
            
        try:
            await member.remove_roles(role, reason=f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}")
            await ctx.approve(f"Removed {role.mention} from {member.mention}")
        except Exception as e:
            await ctx.error(f"Failed to remove role: {e}")

    @role_all.command(name='remove')
    @has_permissions(manage_roles=True)
    @commands.max_concurrency(1, per=commands.BucketType.guild)
    async def role_all_remove(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Remove a role from all members."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Removing {role.mention} from all members...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in role.members:
                try:
                    await member.remove_roles(role, reason=f"Vital Moderation: Mass role remove by {ctx.author} ({ctx.author.id}): {reason}")
                    success += 1
                    await asyncio.sleep(0.5)
                except:
                    failed += 1

        await msg.edit(content=f"Removed {role.mention} from {success} members" + (f" ({failed} failed)" if failed else ""))

    @role_bots.command(name='remove')
    @has_permissions(manage_roles=True)
    async def role_bots_remove(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Remove a role from all bots."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Removing {role.mention} from all bots...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in role.members:
                if member.bot:
                    try:
                        await member.remove_roles(role, reason=f"Vital Moderation: Bot role remove by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Removed {role.mention} from {success} bots" + (f" ({failed} failed)" if failed else ""))

    @role_humans.command(name='remove')
    @has_permissions(manage_roles=True)
    async def role_humans_remove(self, ctx: VitalContext, role: discord.Role, *, reason: str = "No reason provided"):
        """Remove a role from all humans."""
        
        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Removing {role.mention} from all humans...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in role.members:
                if not member.bot:
                    try:
                        await member.remove_roles(role, reason=f"Vital Moderation: Human role remove by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Removed {role.mention} from {success} humans" + (f" ({failed} failed)" if failed else ""))

    @role_has.command(name='remove')
    @has_permissions(manage_roles=True)
    async def role_has_remove(self, ctx: VitalContext, target_role: discord.Role, role_to_remove: discord.Role, *, reason: str = "No reason provided"):
        """Remove a role from everyone who has a specific role."""
        
        if any(r >= ctx.author.top_role for r in (target_role, role_to_remove)) and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't manage roles higher than your top role")

        msg = await ctx.send(f"Removing {role_to_remove.mention} from members with {target_role.mention}...")
        
        success = 0
        failed = 0
        
        async with ctx.typing():
            for member in target_role.members:
                if role_to_remove in member.roles:
                    try:
                        await member.remove_roles(role_to_remove, reason=f"Vital Moderation: Role has remove by {ctx.author} ({ctx.author.id}): {reason}")
                        success += 1
                        await asyncio.sleep(0.5)
                    except:
                        failed += 1

        await msg.edit(content=f"Removed {role_to_remove.mention} from {success} members with {target_role.mention}" + (f" ({failed} failed)" if failed else ""))
    @command(
        name='nuke',
        usage='<channel>',
        example='general',
        aliases=['n']
    )
    @has_permissions(manage_channels=True)
    @cooldown(1, 5, commands.BucketType.user)
    async def nuke(self, ctx: VitalContext, channel: discord.TextChannel = None) -> None:
        """
        Nuke a channel by deleting and recreating it.
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        get_category = channel.category
        
        await channel.delete(reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).")
        channel = await channel.clone(category=get_category or None, reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).")
        await asyncio.sleep(0.01)
        await channel.send("first")

    @group(
        name='fakepermissions',
        usage='(subcommand) (args)',
        example='grant @ozu ban_members',
        aliases=['fp', 'fakepermission', 'fakeperms'],
        invoke_without_command=True
    )
    async def fakepermissions(self, ctx: VitalContext):
        """
        Set up fake permissions for role through the bot!
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        return await ctx.send_help()

    @fakepermissions.command(
        name='grant',
        usage="<role/member> <permission>",
        example="@ozu ban_members",
        aliases=['create', 'add']
    )
    async def fakepermissions_grant(self, ctx: VitalContext, target: Role, permission: str):
        """
        Grant a fake permission to a role
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission:
            perm = permission.replace(" ", "_")
            permission = perm.lower()

        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        if permission == 'administrator':
            return await ctx.warn('Cannot bind `administrator` permission to a role.')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, target.id, permission
        )
        
        if existing:
            if existing[0]['granted']:
                return await ctx.warn(f'The role **already has** the fake permission `{permission}`')
            else:
                await self.bot.db.execute(
                    'UPDATE fake_permissions SET granted = true WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
                    ctx.guild.id, target.id, permission
                )
        else:
            await self.bot.db.execute(
                'INSERT INTO fake_permissions (guild_id, role_id, permission, granted) VALUES ($1, $2, $3, true)',
                ctx.guild.id, target.id, permission
            )

        self.bot.cache.fakepermissions.setdefault(ctx.guild.id, {}).setdefault(target.id, set()).add(permission)

        return await ctx.approve(f'Successfully **granted** the fake permission `{permission}` to {target.mention}')

    @fakepermissions.command(
        name='deny',
        usage="<role> <permission>",
        example="@mod administrator",
        aliases=['forbid']
    )
    async def fakepermissions_deny(self, ctx: VitalContext, role: typing.Union[discord.Role, discord.Member], permission: str):
        """
        Deny a permission to a role
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission:
            perm = permission.replace(" ", "_")
            permission = perm.lower()

        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )
        
        if existing:
            if not existing[0]['granted']:
                return await ctx.warn(f'The role is **already denied** the permission `{permission}`')
            else:
                await self.bot.db.execute(
                    'UPDATE fake_permissions SET granted = false WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
                    ctx.guild.id, role.id, permission
                )
        else:
            await self.bot.db.execute(
                'INSERT INTO fake_permissions (guild_id, role_id, permission, granted) VALUES ($1, $2, $3, false)',
                ctx.guild.id, role.id, permission
            )

        self.bot.cache.fakepermissions.setdefault(ctx.guild.id, {}).setdefault(role.id, {}).add(f"deny_{permission}")

        return await ctx.approve(f'Successfully **denied** the permission `{permission}` to {role.mention}')

    @fakepermissions.command(
        name='remove',
        usage='(role) (permission)',
        example='@mod ban_members',
        aliases=['delete', 'del']
    )
    async def fakepermissions_remove(self, ctx: VitalContext, role: typing.Union[discord.Role, str], permission: str):
        """
        Remove a fake permission from a role (both granted and denied)
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )
        
        if not existing:
            return await ctx.warn(f'That role **has no settings** for the permission `{permission}`')

        await self.bot.db.execute(
            'DELETE FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )

        if ctx.guild.id in self.bot.cache.fakepermissions and role.id in self.bot.cache.fakepermissions[ctx.guild.id]:
            self.bot.cache.fakepermissions[ctx.guild.id][role.id].discard(permission)
            self.bot.cache.fakepermissions[ctx.guild.id][role.id].discard(f"deny_{permission}")

        return await ctx.approve(f'Successfully **removed** all settings for the `{permission}` permission from {role.mention}')

    @fakepermissions.command(
        name='clear'
    )
    async def fakepermissions_clear(self, ctx: VitalContext):
        """
        Clear all fake permissions in the server
        """
        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        await self.bot.db.execute('DELETE FROM fake_permissions WHERE guild_id = $1', ctx.guild.id)
        self.bot.cache.fakepermissions.pop(ctx.guild.id, None)
        return await ctx.approve('Successfully **cleared** all fake permissions in this server')
    
    @fakepermissions.command(
        name='list',
        aliases=['show']
    )
    async def fakepermissions_list(self, ctx: VitalContext):
        """
        View the list of roles/users with fake permissions in the server
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        permissions_data = await self.bot.db.fetch(
            'SELECT role_id, permission, granted FROM fake_permissions WHERE guild_id = $1',
            ctx.guild.id
        )

        if not permissions_data:
            return await ctx.warn("There aren't any **fake permissions** in this server")

        roles_permissions = {}
        for row in permissions_data:
            status = "granted" if row['granted'] else "denied"
            roles_permissions.setdefault(row['role_id'], {"granted": [], "denied": []})
            roles_permissions[row['role_id']][status].append(row['permission'])

        lines = []
        for role_id, perms in roles_permissions.items():
            role = ctx.guild.get_role(role_id)
            if role:
                granted_perms = f"{config.Emote.approve} `{', '.join(perms['granted'])}`" if perms['granted'] else ""
                denied_perms = f"{config.Emote.deny} `{', '.join(perms['denied'])}`" if perms['denied'] else ""
                perm_text = "\n".join(filter(None, [granted_perms, denied_perms]))
                lines.append(f"{role.mention} (`{role.id}`)\n{perm_text}")

        if not lines:
            return await ctx.warn("No **fake permissions** are set")

        embed = discord.Embed(
            color=config.Color.info,
            title=f'Fake Permissions in {ctx.guild.name}',
            description="\n\n".join(lines)
        )

        return await ctx.paginate([embed])
    
    @Cog.listener()
    async def on_member_join(self, member: discord.Member):
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            member.guild.id,
        )
        
        if not row or not row["role_id"]:
            return
            
        role_ids = row["role_id"]
        roles_to_add = []

        for role_id in role_ids:
            role = member.guild.get_role(role_id)
            if role:
                roles_to_add.append(role)

        if not roles_to_add:
            return
            
        try:
            await member.add_roles(*roles_to_add, reason=f"Vital Moderation: Autorole added to {member} ({member.id})")
        except discord.Forbidden:
            pass
        except discord.HTTPException:
            pass
    
    @group(
        name="autorole",
        usage="(subcommand) <args>",
        example="add @mod",
        invoke_without_command=True,
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole(self, ctx: VitalContext) -> Message:
        """
        Set up autoroles for the server
        """
        return await ctx.send_help()

    @autorole.command(
        name="add",
        usage="(roles...)",
        example="@mod @member @newbie",
        aliases=["create", "set"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_add(self, ctx: VitalContext, roles: commands.Greedy[typing.Union[discord.Role, str]]) -> Message:
        """
        Add roles to the autorole list
        """
        if not roles:
            return await ctx.warn("Please provide at least one role")

        resolved_roles = []
        for role in roles:
            if isinstance(role, str):
                role = ctx.find_role(role)
                if not role:
                    continue
            resolved_roles.append(role)

        if not resolved_roles:
            return await ctx.warn("No valid roles were provided")

        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )
        current_ids = row["role_id"] if row and row["role_id"] else []

        new_ids = list(set(current_ids + [r.id for r in resolved_roles if r.id not in current_ids]))
        added_roles = [r for r in resolved_roles if r.id not in current_ids]

        if not added_roles:
            return await ctx.warn("All provided roles are **already** in the autorole list")

        await self.bot.db.execute(
            """
            INSERT INTO autorole (guild_id, role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id)
            DO UPDATE SET role_id = $2;
            """,
            ctx.guild.id,
            new_ids,
        )

        roles_text = ", ".join(role.mention for role in added_roles)
        return await ctx.approve(f"Added {roles_text} to the **autorole** list")


    @autorole.command(
        name="remove",
        usage="(roles...)",
        example="@mod @member @newbie",
        aliases=["delete", "del"],
    )
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_remove(self, ctx: VitalContext, roles: commands.Greedy[typing.Union[discord.Role, str]]) -> Message:
        """
        Remove roles from the autorole list
        """
        if not roles:
            return await ctx.warn("Please provide at least one role")

        removed_roles = []
        for role in roles:
            if isinstance(role, str):
                role = ctx.find_role(role)
                if role is None:
                    continue

            result = await self.bot.db.fetchval(
                """
                UPDATE autorole
                SET role_id = array_remove(role_id, $2)
                WHERE guild_id = $1 AND $2 = ANY(role_id)
                RETURNING $2;
                """,
                ctx.guild.id,
                role.id
            )

            if result:
                removed_roles.append(role)

        if not removed_roles:
            return await ctx.warn("No valid roles were provided or they weren't autoroles")

        roles_text = ", ".join(role.mention for role in removed_roles)
        return await ctx.approve(f"Removed {roles_text} from the **autorole** list")

    @autorole.command(
        name="list",
        aliases=["view", "show"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_list(self, ctx: VitalContext) -> Message:
        """
        View all autoroles in the server
        """
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )

        if not row or not row["role_id"]:
            return await ctx.warn("No **autoroles** are set")

        roles = []
        for role_id in row["role_id"]:
            role = ctx.guild.get_role(role_id)
            if role:
                roles.append(f"{role.mention} (`{role.id}`)")

        if not roles:
            return await ctx.warn("No **autoroles** are set")

        return await ctx.paginate(
            Embed(
                title="Autoroles",
                description="\n".join(roles),
            )
        )

    @autorole.command(
        name="clear",
        aliases=["deleteall", "delall"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_clear(self, ctx: VitalContext) -> Message:
        """
        Clear all autoroles in the server
        """
        await self.bot.db.execute(
            "DELETE FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )

        return await ctx.approve("Cleared all **autoroles** in the server")
    
    @command(
        name='stripstaff',
        usage="<member> (reason)",
        example="@ozu dar said so",
        aliases=['strip']
    )
    @has_permissions(administrator=True)
    @cooldown(1, 2.5, BucketType.user)
    async def stripstaff(self, ctx: VitalContext, member: Union[discord.Member | Member], *, reason: str = "No reason provided."):
        """
        Strip all permissions from a member.
        """ 

        if not member:
            return await ctx.send_help()
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"

        try:
            await strip_dangerous_roles(member, reason=x)
        except:
            return await ctx.warn(f"Failed to remove permissions from {member.mention}.")
        
        await ctx.approve(f"Removed Dangerous Permissions from: {member.mention}.")


    @commands.command(
        name='massuntimeout',
        usage="(reason)",
        example="dar said so",
        aliases=['muto']
    )
    @has_permissions(manage_guild=True)
    async def massuntimeout(self, ctx: VitalContext, *, reason: str = "No reason provided"):
        """
        Untimeout everyone in the server.
        """

        if ctx.author.get_role(1369844667444625479):

            await ctx.message.add_reaction("✅")

            try:
                confirmation_message = await ctx.send(
                    "Are you sure you want to untimeout **everyone** in this server? (yes/no)"
                )

                def check(message):
                    return message.author == ctx.author and message.channel == ctx.channel and message.content.lower() in ["yes", "no"]

                try:
                    confirmation = await self.bot.wait_for("message", timeout=30.0, check=check)
                except asyncio.TimeoutError:
                    try:
                        await confirmation_message.edit(content="Confirmation timed out.")
                    except discord.NotFound:
                        await ctx.send("Confirmation timed out.")
                    return

                if confirmation.content.lower() != "yes":
                    try:
                        await confirmation_message.edit(content="Untimeout cancelled.")
                    except discord.NotFound:
                        await ctx.send("Untimeout cancelled.")
                    return

                try:
                    await confirmation_message.edit(content="Untimeouting members...")
                except discord.NotFound:
                    confirmation_message = await ctx.send("Untimeouting members...")

                untimeouted_count = 0
                failed_count = 0
                total_members = len(ctx.guild.members)

                for member in ctx.guild.members:
                    if member.is_timed_out():
                        try:
                            await member.edit(timed_out_until=None, reason=reason)
                            untimeouted_count += 1 
                        except (discord.Forbidden, discord.HTTPException):
                            failed_count += 1

                if untimeouted_count == 0:
                    return await confirmation_message.edit(
                        content=None,
                        embed=discord.Embed(
                            color=config.Color.deny,
                            description=f"{config.Emote.deny} {ctx.author.mention}: There are no member's timed out."
                        )
                    )
                
                final_message = f"Untimeouted {untimeouted_count}/{total_members} members."
                if failed_count:
                    final_message += f"\nFailed to untimeout {failed_count} members due to missing permissions."

                try:
                    await confirmation_message.edit(content=final_message)
                except discord.NotFound:
                    await ctx.send(final_message)

            except Exception as e:
                await ctx.send(f"An error occurred: {str(e)}")

        else:
            return await ctx.warn(
                "You do not have an owner role."
            )