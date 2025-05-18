from typing import Dict, List, Optional, Literal, Union
import json
import discord
import datetime
from discord import AuditLogEntry, Embed, Message
from discord.ext.commands import Cog, CommandError, group, BotMissingPermissions, CheckFailure, Flag, Range, FlagConverter
from discord.ext.tasks import loop
from .model import Configuration
from library import config
from library.vital import VitalSuper
from library.utilities.convertors import Member, User, Status
from library.utilities.context import VitalContext
from library.tools.ratelimit import ratelimiter
from library.tools.variables import dangerous_permissions


class VitalFlags(
    FlagConverter,
    case_insensitive=True,
    prefix="--",
    delimiter=" ",
):
    pass

class Parameters:
    punishment: Literal["ban", "kick", "stripstaff", "timeout"] = Flag(
        aliases=["action", "do"],
        default="ban",
    )
    threshold: Range[int, 1, 6] = 3
    command: Status = False
    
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


PUNISHMENTS = [
    "kick",
    "ban",
    "stripstaff",
    "timeout"
]

import logging

class AntiNukeCheckFailure(CheckFailure):
    pass

class Antinuke(Cog, name="Antinuke"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.config: Dict[int, Configuration] = dict()
        self.logger = logging

    async def cog_load(self) -> None:
        self.revalidate_config.start()

    async def cog_unload(self) -> None:
        self.revalidate_config.cancel()

    async def cog_check(self, ctx):
        """Cog-wide check for Anti-Nuke permissions."""
        try:
            row = await self.bot.db.fetchrow(
                "SELECT * FROM antinuke WHERE guild_id = $1",
                ctx.guild.id
            )
            logging.info(f"Database row for guild {ctx.guild.id}: {row}") # CRITICAL LOGGING
            if row is None:
                if ctx.author.id == ctx.guild.owner_id:
                    return True
                raise AntiNukeCheckFailure("Anti-Nuke module is not yet configured.")
        except Exception as e:
            logging.error(f"Database error in AntiNuke cog_check: {e}")
            await ctx.send("An error occurred while accessing the database. Please try again later or contact support.")
            return False

        if row is None:
            if ctx.author.id == ctx.guild.owner_id:
                return True
            raise AntiNukeCheckFailure("Anti-Nuke module is not yet configured.")

        try:
            config_data = Configuration.convert_row_to_dict(dict(row))
            configuration = Configuration(**config_data)

            # Use configuration.admins directly.
            if configuration.admins is None or not isinstance(configuration.admins, list):
                logging.warning(f"Invalid admins list for guild {ctx.guild.id}. Treating as empty.")
                configuration.admins = []

            if ctx.author.id in configuration.admins:
                return True

            if ctx.author.id == ctx.guild.owner_id:
                return True

            raise AntiNukeCheckFailure("You need to be an Anti-Nuke administrator or the server owner to use this command.")

        except Exception as e:
            logging.error(f"Error processing AntiNuke configuration: {e}")
            await ctx.send("An error occurred while processing the Anti-Nuke configuration. Please try again later or contact support.")
            return False

    @loop(seconds=30)
    async def revalidate_config(self):
        schedule_deletion: List[int] = list()

        for row in await self.bot.db.fetch("SELECT * FROM antinuke"):
            guild_id: int = row.get("guild_id")
            if guild := self.bot.get_guild(guild_id):
                try:
                    processed_row = Configuration.convert_row_to_dict(dict(row))
                    self.config[guild_id] = Configuration(**processed_row)
                except Exception as e:
                    print(f"Error loading config for guild {guild_id}: {e}")
            else:
                schedule_deletion.append(guild_id)

        if schedule_deletion:
            await self.bot.db.executemany(
                "DELETE FROM antinuke WHERE guild_id = $1",
                [(guild_id,) for guild_id in schedule_deletion],
            )

    @group(
        name="antinuke",
        usage="<subcommand> (args)",
        example="enableall --do ban --threshold 5",
        aliases=["an"],
        invoke_without_command=True
    )
    async def antinuke(self, ctx: VitalContext) -> Message:
        """
        Antinuke to protect your server
        """
        return await ctx.send_help()

    def _parse_flags(self, flags: str) -> dict:
        if not flags:
            return {}
        return {k: v for k, v in [part.split('=') for part in flags.split() if '=' in part]}
    
    @antinuke.command(
        name="config",
        aliases=["configuration", "settings"],
    )
    async def antinuke_config(self, ctx: VitalContext) -> Message:
        """
        View server configuration for Antinuke
        """
        
        try:
            row = await self.bot.db.fetchrow(
                "SELECT * FROM antinuke WHERE guild_id = $1",
                ctx.guild.id
            )
            
            if not row:
                return await ctx.warn("No **antinuke configuration** found, use `,antinuke enableall` to enable protection.")

            config_data = Configuration.convert_row_to_dict(dict(row))
            configuration = Configuration(**config_data)

            enabled = 0
            module_fields = [
                'botadd', 'webhook', 'emoji', 
                'ban', 'kick', 'channel', 'role',
            ]
            
            for field in module_fields:
                module = getattr(configuration, field)
                if module and module.status:
                    enabled += 1

            grant_count = 0
            remove_count = 0
            perm_status = []
            
            if configuration.permissions:
                for perm in configuration.permissions:
                    if perm.type == "grant":
                        grant_count += 1
                        perm_status.append(f"{config.Emote.add} `{perm.permission}`: **{perm.punishment}**")
                    else:
                        remove_count += 1
                        perm_status.append(f"{config.Emote.remove} `{perm.permission}`: **{perm.punishment}**")

            embed = Embed(
                color=config.Color.default,
                title="Antinuke Settings",
                description=(
                    f"Antinuke is {f'**enabled**' if enabled > 0 else f'**disabled**'} in this server."
                )
            )

            module_status = []
            for field in module_fields:
                module = getattr(configuration, field)
                status = config.Emote.approve if module and module.status else config.Emote.deny
                name = field.capitalize()
                
                if module:
                    if name.lower() == "botadd":
                        name = "Bot Joins"
                    if name.lower() == "webhook":
                        name = "Webhook Creation/Deletion"
                    if name.lower() == "emoji":
                        name = "Emoji Creation/Deletion"
                    if name.lower() == "ban":
                        name = "Mass Member Ban"
                    if name.lower() == "kick":
                        name = "Mass Member Kick"
                    if name.lower() == "channel":
                        name = "Channel Creation/Deletion"
                    if name.lower() == "role":
                        name = "Role Creation/Deletion"

                name = f"**{name}**: {status}"
                module_status.append(f"{name}")

            embed.add_field(
                name="Modules",
                value="\n".join(module_status),
                inline=True
            )

            whitelisted_users = 0
            whitelisted_bots = 0
            for user_id in configuration.whitelist:
                user = self.bot.get_user(user_id)
                if not user.bot:
                    whitelisted_users += 1
                else:
                    whitelisted_bots += 1


            admin_users = 0
            admin_bots = 0
            for user_id in configuration.admins:
                user = self.bot.get_user(user_id)
                if user.bot:
                    admin_bots += 1
                else:
                    admin_users += 1

            embed.add_field(
                name="General",
                value=(
                    f"**Super Admins**: {admin_users + admin_bots}\n"
                    f"**Whitelisted Bots**: {whitelisted_bots}\n"
                    f"**Whitelisted Members**: {whitelisted_users}\n"
                    f"**Enabled Modules**: {enabled}/7\n"
                    f"**Watch Permission Grant**: {grant_count}/12\n"
                    f"**Watch Permission Remove**: {remove_count}/12\n"
                ),
                inline=True
            )

            if configuration.permissions:
                embed.add_field(
                    name=f"Currently Monitoring",
                    value="\n".join(perm_status) or "None",
                    inline=False
                )

            return await ctx.send(embed=embed)

        except Exception as e:
            self.logger.error(f"Error loading antinuke config: {e}")
            return await ctx.warn(
                f"Failed to load configuration. "
                f"Please [Contact Support]({self.bot.support_server})"
            )

    @antinuke.command(
        name="botadd",
        usage="(on|off) --do <punishment>",
        example="on --do ban",
        flags=Parameters
    )
    async def antinuke_botadd(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent new bot additions
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban")

        data = {
            "status": bool(status),
            "punishment": punishment
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, botadd)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                botadd = EXCLUDED.botadd;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            return await ctx.approve(
                f"Enabled **Bot Join** protection."
            )
        
        return await ctx.approve("Disabled **Bot Join** protection.")

    @Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """
        Handle bot detection joins.
        """

        if not member.bot:
            return

        guild = member.guild
        config = self.config.get(guild.id)
        
        if not config or not config.botadd.status:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.bot_add,
            after=discord.utils.utcnow() - datetime.timedelta(minutes=5)
        ):
            if entry.user.id == guild.owner_id:
                return

            inviter = entry.user
            break
        else:
            return

        if inviter.id in (config.whitelist + config.admins + [guild.me.id]):
            return

        punishment = config.botadd.punishment.lower()
        reason = f"Vital Antinuke: {entry.user.name} ({entry.user.id}) Added {member.name} (BOT) to {member.guild.name} ({member.guild.id})"
        
        try:
            if punishment == "ban":
                await inviter.ban(reason=reason)
                await member.ban(reason=reason)
            elif punishment == "kick":
                await inviter.kick(reason=reason)
                await member.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(inviter, reason=reason)
                await member.ban(reason=reason)
            elif punishment == "timeout":
                if isinstance(inviter, discord.Member):
                    await inviter.timeout(datetime.timedelta(hours=1), reason=reason)
            await member.kick(reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["moderate_members"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to punish {inviter.name} ({inviter.id}) - [Contact Support]({self.bot.support_server})")

    @Cog.listener()
    async def on_audit_log_entry_bot_add(self, entry: AuditLogEntry) -> None:
        """Alternative bot add detection"""
        guild = entry.guild
        config = self.config.get(guild.id)
        
        if not config or not config.botadd.status:
            return

        if entry.user.id == guild.owner_id:
            return

        if entry.user.id in (config.whitelist + config.admins + [guild.me.id]):
            return

        punishment = config.botadd.punishment.lower()
        reason = "Antinuke: Added unauthorized bot to server"
        
        try:
            if punishment == "ban":
                await entry.user.ban(reason=reason)
            elif punishment == "kick":
                await entry.user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(entry.user, discord.Member):
                    await entry.user.timeout(datetime.timedelta(hours=1), reason=reason)
            
            if entry.target:
                if isinstance(entry.target, discord.User) and entry.target.bot:
                    await entry.target.kick(reason="Unauthorized bot added to server")
        except discord.Forbidden:
            print(f"Missing permissions to punish {entry.user} in {guild}")

    @antinuke.command(
        name="webhook",
        usage="(on|off) --do <punishment> --threshold <number>",
        example="on --do ban --threshold 3",
        flags=Parameters
    )
    async def antinuke_webhook(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent mass webhook creation
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 3)) if status else None

        if status and not punishment:
            return await ctx.warn("You must specify a punishment with `--do` when enabling")
        if status and threshold is None:
            threshold = 3

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, webhook)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                webhook = EXCLUDED.webhook;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **webhook** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` webhooks"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **webhook** protection")

    @Cog.listener()
    async def on_webhooks_update(self, channel: discord.TextChannel) -> None:
        """Handle webhook creation events"""
        guild = channel.guild
        config = self.config.get(guild.id)
        
        if not config or not config.webhook.status:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.webhook_create,
            after=discord.utils.utcnow() - datetime.timedelta(seconds=5)
        ):
            user = entry.user
            break
        else:
            return

        if user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:webhook:{guild.id}",
            key=user.id,
            rate=config.webhook.threshold,
            per=30
        ):
            return

        punishment = config.webhook.punishment.lower()
        reason = f"Vital Antinuke: {entry.user.name} ({entry.user.id}) Created {config.webhook.threshold}+ in less than 30 seconds in {entry.guild.name} ({entry.guild.id})"
        
        try:
            if punishment == "ban":
                await user.ban(reason=reason)
            elif punishment == "kick":
                await user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(user, reason=reason)
            elif punishment == "timeout":
                if isinstance(user, discord.Member):
                    await user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["moderate_members"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to punish {user.name} ({user.id}) - [Contact Support]({self.bot.support_server})")

    @Cog.listener()
    async def on_audit_log_entry_webhook_create(self, entry: AuditLogEntry) -> None:
        """Alternative webhook creation detection"""
        if entry.action != discord.AuditLogAction.webhook_create:
            return
            
        guild = entry.guild
        config = self.config.get(guild.id)
        
        if not config or not config.webhook.status:
            return

        if entry.user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:webhook:{guild.id}",
            key=entry.user.id,
            rate=config.webhook.threshold,
            per=30
        ):
            return

        punishment = config.webhook.punishment.lower()
        reason = f"Antinuke: Created {config.webhook.threshold}+ webhooks in 30 seconds"
        
        try:
            if punishment == "ban":
                await entry.user.ban(reason=reason)
            elif punishment == "kick":
                await entry.user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(entry.user, discord.Member):
                    await entry.user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {entry.user} in {guild}")

    @antinuke.command(
        name="emoji",
        usage="(on|off) --do <punishment> --threshold <number>",
        example="on --do ban --threshold 3",
        flags=Parameters
    )
    async def antinuke_emoji(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent mass emoji deletion
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 3)) if status else None

        if status and not punishment:
            return await ctx.warn("You must specify a punishment with `--do` when enabling")
        if status and threshold is None:
            threshold = 3

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, emoji)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                emoji = EXCLUDED.emoji;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **emoji** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` emojis"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **emoji** protection")

    @Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before: List[discord.Emoji], after: List[discord.Emoji]) -> None:
        """Handle emoji deletion events"""
        config = self.config.get(guild.id)
        
        if not config or not config.emoji.status:
            return

        deleted_emojis = set(e.id for e in before) - set(e.id for e in after)
        if not deleted_emojis:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.emoji_delete,
            after=discord.utils.utcnow() - datetime.timedelta(seconds=5)
        ):
            user = entry.user
            break
        else:
            return

        if user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:emoji:{guild.id}",
            key=user.id,
            rate=config.emoji.threshold,
            per=30
        ):
            return

        punishment = config.emoji.punishment.lower()
        reason = f"Vital Antinuke: {entry.user.name} ({entry.user.id}) Removed {config.emoji.threshold}+ in less than 30 seconds in {entry.guild.name} ({entry.guild.id})"
        
        try:
            if punishment == "ban":
                await user.ban(reason=reason)
            elif punishment == "kick":
                await user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(user, reason=reason)
            elif punishment == "timeout":
                if isinstance(user, discord.Member):
                    await user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["moderate_members"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to punish {user.name} ({user.id}) - [Contact Support]({self.bot.support_server})")

    @Cog.listener()
    async def on_audit_log_entry_emoji_delete(self, entry: AuditLogEntry) -> None:
        """Alternative emoji deletion detection"""
        if entry.action != discord.AuditLogAction.emoji_delete:
            return
            
        guild = entry.guild
        config = self.config.get(guild.id)
        
        if not config or not config.emoji.status:
            return

        if entry.user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:emoji:{guild.id}",
            key=entry.user.id,
            rate=config.emoji.threshold,
            per=30
        ):
            return
        
        punishment = config.emoji.punishment.lower()
        reason = f"Antinuke: Deleted {config.emoji.threshold}+ emojis in 30 seconds"
        
        try:
            if punishment == "ban":
                await entry.user.ban(reason=reason)
            elif punishment == "kick":
                await entry.user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(entry.user, discord.Member):
                    await entry.user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {entry.user} in {guild}")

    @antinuke.command(
        name="ban",
        usage="(on|off) --do <punishment> --threshold <number> --command <on|off>",
        example="on --do ban --threshold 5 --command on",
        flags=Parameters
    )
    async def antinuke_ban(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent mass member banning
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 5)) if status else None
        command = flags_dict.get("command", "off").lower() == "on" if status else None

        if status and not punishment:
            return await ctx.warn("You must specify a punishment with `--do` when enabling")
        if status and threshold is None:
            threshold = 5

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold,
            "command": command
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, ban)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                ban = EXCLUDED.ban;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **ban** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` bans",
                f"- Command detection: `{'on' if command else 'off'}`"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **ban** protection")

    @Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        """Handle member ban events"""
        config = self.config.get(guild.id)
        
        if not config or not config.ban.status:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.ban,
            after=discord.utils.utcnow() - datetime.timedelta(seconds=5)
        ):
            if not config.ban.command and entry.reason and entry.reason.startswith("antinuke:"):
                return

            banner = entry.user
            break
        else:
            return

        if banner.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:ban:{guild.id}",
            key=banner.id,
            rate=config.ban.threshold,
            per=15
        ):
            return

        punishment = config.ban.punishment.lower()
        reason = f"Vital Antinuke: {entry.user.name} ({entry.user.id}) Banned {config.ban.threshold}+ in less than 15 seconds in {entry.guild.name} ({entry.guild.id})"
        
        try:
            if punishment == "ban":
                await banner.ban(reason=reason)
            elif punishment == "kick":
                await banner.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(banner, discord.Member):
                    await banner.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["moderate_members"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to punish {banner.name} ({banner.id}) - [Contact Support]({self.bot.support_server})")

    @Cog.listener()
    async def on_audit_log_entry_ban(self, entry: AuditLogEntry) -> None:
        """Alternative ban detection for older discord.py versions"""
        if entry.action != discord.AuditLogAction.ban:
            return
            
        guild = entry.guild
        config = self.config.get(guild.id)
        
        if not config or not config.ban.status:
            return

        if not config.ban.command and entry.reason and entry.reason.startswith("antinuke:"):
            return

        if entry.user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:ban:{guild.id}",
            key=entry.user.id,
            rate=config.ban.threshold,
            per=15
        ):
            return

        punishment = config.ban.punishment.lower()
        reason = f"Antinuke: Banned {config.ban.threshold}+ members in 15 seconds"
        
        try:
            if punishment == "ban":
                await entry.user.ban(reason=reason)
            elif punishment == "kick":
                await entry.user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(entry.user, discord.Member):
                    await entry.user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {entry.user} in {guild}")

    @antinuke.command(
        name="kick",
        usage="(on|off) --do <punishment> --threshold <number> --command <on|off>",
        example="on --do ban --threshold 5 --command on",
        flags=Parameters
    )
    async def antinuke_kick(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent mass member kicking
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 5)) if status else None
        command = flags_dict.get("command", "off").lower() == "on" if status else None
        
        if status and not punishment:
            return await ctx.warn("You must specify a punishment with `--do` when enabling")
        if status and threshold is None:
            threshold = 5

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold,
            "command": command
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, kick)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                kick = EXCLUDED.kick;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **kick** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` kicks",
                f"- Command detection: `{'on' if command else 'off'}`"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **kick** protection")

    @Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Handle member kick events"""
        guild = member.guild
        config = self.config.get(guild.id)
        
        if not config or not config.kick.status:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.kick,
            after=discord.utils.utcnow() - datetime.timedelta(seconds=5)
        ):
            if not config.kick.command and entry.reason and entry.reason.startswith("antinuke:"):
                return

            user = entry.user
            break
        else:
            return

        if user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:kick:{guild.id}",
            key=user.id,
            rate=config.kick.threshold,
            per=15
        ):
            return

        punishment = config.kick.punishment.lower()
        reason = f"Antinuke: Kicked {config.kick.threshold}+ members in 15 seconds"
        
        try:
            if punishment == "ban":
                await user.ban(reason=reason)
            elif punishment == "kick":
                await user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(user, reason=reason)
            elif punishment == "timeout":
                await user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {user} in {guild}")

    @antinuke.command(
        name="channel",
        usage="(on|off) --do <punishment> --threshold <number>",
        example="on --do ban --threshold 3",
        flags=Parameters
    )
    async def antinuke_channel(
        self,
        ctx: VitalContext,
        status: Status,
        *,
        flags: str = None
    ) -> Message:
        """
        Prevent mass channel creation/deletion
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 3)) if status else None

        if status and not punishment:
            return await ctx.warn("You must specify a punishment with `--do` when enabling")
        if status and threshold is None:
            threshold = 3

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, channel)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                channel = EXCLUDED.channel;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **channel** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` channels"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **channel** protection")

    @Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        """Handle channel creation events"""
        await self._handle_channel_event(channel, "create")

    @Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        """Handle channel deletion events"""
        await self._handle_channel_event(channel, "delete")

    async def _handle_channel_event(self, channel: discord.abc.GuildChannel, action: str) -> None:
        guild = channel.guild
        config = self.config.get(guild.id)
        
        if not config or not config.channel.status:
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.channel_create if action == "create" 
                else discord.AuditLogAction.channel_delete
        ):
            user = entry.user
            break
        else:
            return

        if user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:channel:{action}:{guild.id}",
            key=user.id,
            rate=config.channel.threshold,
            per=10
        ):
            return

        punishment = config.channel.punishment.lower()
        reason = f"Antinuke: {action.capitalize()}d {config.channel.threshold}+ channels in 30 seconds"
        
        try:
            if punishment == "ban":
                await user.ban(reason=reason)
            elif punishment == "kick":
                await user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(user, reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {user} in {guild}")

    @antinuke.command(
        name="role",
        usage="(on|off) --do <punishment> --threshold <number> --command <on|off>",
        example="on --do ban --threshold 3 --command on",
        flags=Parameters
    )
    async def antinuke_role(
        self, 
        ctx: VitalContext, 
        status: Status, 
        *, 
        flags: str = None
    ) -> Message:
        """
        Prevent mass role deletions
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout" if status else None)
        threshold = int(flags_dict.get("threshold", 3)) if status else None
        command = flags_dict.get("command", "off").lower() == "on" if status else None

        if status and threshold is None:
            threshold = 3

        data = {
            "status": bool(status),
            "punishment": punishment,
            "threshold": threshold,
            "command": command
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, role)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET
                role = EXCLUDED.role;
            """,
            ctx.guild.id,
            json.dumps({k: v for k, v in data.items() if v is not None})
        )

        if status:
            message = [
                "Enabled **role deletion** protection with:",
                f"- Punishment: `{punishment}`",
                f"- Threshold: `{threshold}` roles",
                f"- Command detection: `{'on' if command else 'off'}`"
            ]
            return await ctx.approve("\n".join(message))
        return await ctx.approve("Disabled **role deletion** protection")

    @Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        """Handle role deletion events"""
        guild = role.guild
        config = self.config.get(guild.id)
        
        if not config or not config.role.status:
            return
        
        if role.is_bot_managed: # Clears bugs
            return
        
        if role.is_default: # Clears bugs.
            return

        async for entry in guild.audit_logs(
            limit=1,
            action=discord.AuditLogAction.role_delete
        ):
            user = entry.user
            break
        else:
            return

        if user.id in (config.whitelist + config.admins + [guild.owner_id, guild.me.id]):
            return

        if not ratelimiter(
            bucket=f"antinuke:role:{guild.id}",
            key=user.id,
            rate=config.role.threshold,
            per=30
        ):
            return

        punishment = config.role.punishment.lower()
        reason = f"Antinuke: Deleted {config.role.threshold}+ roles in 30 seconds"
        
        try:
            if punishment == "ban":
                await user.ban(reason=reason)
            elif punishment == "kick":
                await user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(user, reason=reason)
        except discord.Forbidden:
            print(f"Missing permissions to punish {user} in {guild}")

    @antinuke.command(
        name="permissions",
        usage="(grant|remove|reset) <permission> --do <punishment>",
        example="grant administrator --do ban",
        aliases=["perms"]
    )
    async def antinuke_permissions(
        self,
        ctx: VitalContext,
        action: Literal["grant", "remove", "reset"],
        permission: str = None,
        *,
        flags: str = None
    ) -> Message:
        """
        Monitor dangerous permission changes
        """
        if action == "reset":
            await self.bot.db.execute(
                """
                UPDATE antinuke 
                SET permissions = '[]'::jsonb 
                WHERE guild_id = $1
                """,
                ctx.guild.id
            )
            
            if ctx.guild.id in self.config:
                self.config[ctx.guild.id].permissions = []
                
            return await ctx.approve("Reset all permission monitoring settings")

        if not permission:
            return await ctx.send_help()

        # Parse flags and set default punishment
        flags_dict = {}
        if flags:
            try:
                # Split flags by spaces and process them
                flag_parts = flags.split()
                for i in range(0, len(flag_parts), 2):
                    if i + 1 < len(flag_parts):
                        key = flag_parts[i].strip('--')
                        value = flag_parts[i + 1]
                        flags_dict[key] = value
            except Exception:
                pass

        # Get punishment from flags or default to "ban"
        punishment = flags_dict.get("do", "ban")

        permission = permission.lower()
        if permission not in dangerous_permissions:
            return await ctx.warn(
                f"`{permission}` is not a monitored permission. Use `{ctx.prefix}antinuke dangerous` to see the list."
            )
        
        row = await self.bot.db.fetchrow(
            "SELECT permissions FROM antinuke WHERE guild_id = $1",
            ctx.guild.id
        )
        
        current_perms = []
        if row and row.get("permissions"):
            try:
                if isinstance(row["permissions"], str):
                    current_perms = json.loads(row["permissions"])
                else:
                    current_perms = row["permissions"]
                
                if not isinstance(current_perms, list):
                    current_perms = []
            except (json.JSONDecodeError, TypeError):
                current_perms = []

        # Remove any existing rules for this permission and action
        current_perms = [
            p for p in current_perms
            if not (p.get("type") == action and p.get("permission") == permission)
        ]

        if punishment not in PUNISHMENTS:
            return await ctx.warn(f"Please pick a valid punishment: {', '.join(PUNISHMENTS)}")

        # Add the new rule
        new_rule = {
            "type": action,
            "permission": permission,
            "punishment": punishment
        }
        current_perms.append(new_rule)

        perms_json = json.dumps(current_perms)

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, permissions)
            VALUES ($1, $2::jsonb)
            ON CONFLICT (guild_id) DO UPDATE
            SET permissions = EXCLUDED.permissions;
            """,
            ctx.guild.id,
            perms_json
        )

        if ctx.guild.id in self.config:
            try:
                self.config[ctx.guild.id].permissions = json.loads(perms_json)
            except json.JSONDecodeError:
                self.config[ctx.guild.id].permissions = []

        return await ctx.approve(
            f"Now monitoring **{action}** of `{permission}` permission\n"
            f"Violators will be **{punishment}**"
        )

    @antinuke.command(name="dangerous")
    async def antinuke_dangerous(self, ctx: VitalContext) -> Message:
        """List all dangerous permissions that can be monitored"""
        embed = Embed(
            title="⚠️ Dangerous Permissions",
            description="\n".join(f"• `{perm}`" for perm in dangerous_permissions),
            color=config.Color.warn
        )
        embed.set_footer(text=f"Use {ctx.prefix}antinuke permissions to monitor these")
        return await ctx.send(embed=embed)

    @antinuke.command(name="listperms")
    async def antinuke_listperms(self, ctx: VitalContext) -> Message:
        """List currently monitored permissions"""
        row = await self.bot.db.fetchrow(
            "SELECT permissions FROM antinuke WHERE guild_id = $1",
            ctx.guild.id
        )
        
        if not row or not row.get("permissions"):
            return await ctx.warn("No permission rules are currently active")

        try:
            perms = json.loads(row["permissions"])
            if not perms:
                return await ctx.warn("No permission rules are currently active")
                
            monitored = []
            for p in perms:
                monitored.append(
                    f"• **{p['type'].title()}** `{p['permission']}` → {p['punishment']}"
                )
            
            return await ctx.paginate(
                Embed(
                    title="Active Permission Rules",
                    description="\n".join(monitored),
                    color=config.Color.default
                )
            )
        except json.JSONDecodeError:
            return await ctx.warn("Failed to load permission rules")
        
    @antinuke.command(
        name="admin",
        usage="(member)",
        example="@network",
        aliases=["addadmin", "removeadmin"]
    )
    async def antinuke_admin(self, ctx: VitalContext, member: Member) -> Message:
        """
        Add or remove antinuke admins
        Antinuke admins can configure all antinuke settings
        """

        if not member:
            return await ctx.send_help()
        
        if member.bot:
            return await ctx.warn("Bots cannot be antinuke admins")
        
        if member.id == ctx.guild.owner_id:
            return await ctx.warn("The server owner is automatically an antinuke admin")

        current_admins = await self.bot.db.fetchval(
            """
            UPDATE antinuke 
            SET admins = 
                CASE 
                    WHEN $1 = ANY(admins) THEN array_remove(admins, $1)
                    ELSE admins || ARRAY[$1]::bigint[]
                END
            WHERE guild_id = $2
            RETURNING admins
            """,
            member.id,
            ctx.guild.id
        )

        if current_admins is None:
            current_admins = [member.id]
            await self.bot.db.execute(
                """
                INSERT INTO antinuke (guild_id, admins)
                VALUES ($1, $2)
                """,
                ctx.guild.id,
                current_admins
            )

        is_admin = member.id in current_admins

        if ctx.guild.id in self.config:
            self.config[ctx.guild.id].admins = current_admins

        if is_admin:
            return await ctx.approve(
                f"Added {member.mention} as an antinuke admin\n"
                f"They can now configure all antinuke settings"
            )
        else:
            return await ctx.approve(
                f"Removed {member.mention} from antinuke admins\n"
                f"They can no longer configure antinuke settings"
            )

    @antinuke.command(
        name="admins",
        aliases=["listadmins", "showadmins"]
    )
    async def antinuke_admins(self, ctx: VitalContext) -> Message:
        """
        List all antinuke admins
        """

        admins = await self.bot.db.fetchval(
            "SELECT admins FROM antinuke WHERE guild_id = $1",
            ctx.guild.id
        ) or []

        owner = ctx.guild.owner

        admin_list = []
        admin_list.append(f"👑 {owner.mention} (Server Owner)")

        for user_id in admins:
            member = ctx.guild.get_member(user_id)
            if member:
                admin_list.append(f"🛡️ {member.mention}")
            else:
                admin_list.append(f"Unknown User ({user_id})")

        embed = Embed(
            title="Antinuke Admins",
            description="\n".join(admin_list),
            color=config.Color.default
        )
        embed.set_footer(text=f"Total: {len(admins) + 1} (including server owner)")

        return await ctx.send(embed=embed)
    
    @antinuke.command(
        name="whitelist",
        usage="(member|bot)",
        example="@network",
        aliases=["wl", "allow"]
    )
    async def antinuke_whitelist(self, ctx: VitalContext, target: Union[Member, User]) -> Message:
        """
        Whitelist a user that can bypass all antinuke protections
        """
        if not target:
            return await ctx.send_help()
        

        if target.id == ctx.guild.owner_id:
            return await ctx.warn("The server owner is automatically whitelisted")
        
        return await ctx.approve(
            f"Added {target.mention} to the whitelist\n"
            f"They will now bypass all antinuke protections"
        )

        current_whitelist = await self.bot.db.fetchval(
            """
            UPDATE antinuke 
            SET whitelist = 
                CASE 
                    WHEN $1 = ANY(whitelist) THEN array_remove(whitelist, $1)
                    ELSE whitelist || ARRAY[$1]::bigint[]
                END
            WHERE guild_id = $2
            RETURNING whitelist
            """,
            target.id,
            ctx.guild.id
        )

        if current_whitelist is None:
            current_whitelist = [target.id]
            await self.bot.db.execute(
                """
                INSERT INTO antinuke (guild_id, whitelist)
                VALUES ($1, $2)
                """,
                ctx.guild.id,
                current_whitelist
            )

        is_whitelisted = target.id in current_whitelist

        if ctx.guild.id in self.config:
            self.config[ctx.guild.id].whitelist = current_whitelist

        if is_whitelisted:
            return await ctx.approve(
                f"Added {target.mention} to the whitelist\n"
                f"They will now bypass all antinuke protections"
            )
        else:
            return await ctx.approve(
                f"Removed {target.mention} from the whitelist\n"
                f"They will now be affected by antinuke protections"
            )

    @antinuke.command(
        name="whitelisted",
        aliases=["showwhitelist", "listwhitelist"]
    )
    async def antinuke_whitelisted(self, ctx: VitalContext) -> Message:
        """
        List all whitelisted users and bots
        """
        whitelist = await self.bot.db.fetchval(
            "SELECT whitelist FROM antinuke WHERE guild_id = $1",
            ctx.guild.id
        ) or []

        owner = ctx.guild.owner

        entries = []
        entries.append(f"👑 {owner.mention} (Server Owner)")

        bots = []
        members = []

        for user_id in whitelist:
            user = self.bot.get_user(user_id)
            if user:
                if user.bot:
                    bots.append(f"🤖 {user.mention}")
                else:
                    members.append(f"👤 {user.mention}")
            else:
                entries.append(f"Unknown User ({user_id})")

        entries.extend(members)
        entries.extend(bots)

        embed = Embed(
            title="Whitelisted Users",
            description="\n".join(entries) or "No whitelisted users",
            color=config.Color.default
        )
        
        counts = [
            f"Total: {len(whitelist) + 1}",
            f"Members: {len(members)}",
            f"Bots: {len(bots)}"
        ]
        embed.set_footer(text=" • ".join(counts))

        return await ctx.send(embed=embed)
    
    @antinuke.command(
        name="enableall",
        usage="--do <punishment> --threshold <number>",
        example="--do ban --threshold 5",
        flags=Parameters
    )
    async def antinuke_enableall(self, ctx: VitalContext, *, flags: str = None) -> Message:
        """
        Enable all antinuke protections at once
        """
        flags_dict = self._parse_flags(flags) if flags else {}
        punishment = flags_dict.get("do", "ban" or "stripstaff" or "kick" or "timeout")
        threshold = int(flags_dict.get("threshold", 3))

        modules_config = {
            "botadd": {
                "status": True,
                "punishment": punishment
            },
            "webhook": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold
            },
            "emoji": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold
            },
            "ban": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold,
                "command": True
            },
            "kick": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold,
                "command": True
            },
            "channel": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold
            },
            "role": {
                "status": True,
                "punishment": punishment,
                "threshold": threshold,
                "command": True
            }
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, botadd, webhook, emoji, ban, kick, channel, role)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (guild_id) DO UPDATE SET
                botadd = EXCLUDED.botadd,
                webhook = EXCLUDED.webhook,
                emoji = EXCLUDED.emoji,
                ban = EXCLUDED.ban,
                kick = EXCLUDED.kick,
                channel = EXCLUDED.channel,
                role = EXCLUDED.role
            """,
            ctx.guild.id,
            json.dumps(modules_config["botadd"]),
            json.dumps(modules_config["webhook"]),
            json.dumps(modules_config["emoji"]),
            json.dumps(modules_config["ban"]),
            json.dumps(modules_config["kick"]),
            json.dumps(modules_config["channel"]),
            json.dumps(modules_config["role"])
        )

        if ctx.guild.id in self.config:
            self.config[ctx.guild.id] = Configuration(**{
                "guild_id": ctx.guild.id,
                **modules_config
            })

        return await ctx.approve(
            f"Enabled all antinuke protections with:\n"
            f"- Default punishment: `{punishment}`\n"
            f"- Default threshold: `{threshold}`\n"
            f"- Command detection enabled where applicable"
        )

    @antinuke.command(
        name="disableall",
        aliases=["reset"]
    )
    async def antinuke_disableall(self, ctx: VitalContext) -> Message:
        """
        Disable all antinuke protections at once
        """
        disabled_config = {
            "botadd": {"status": False},
            "webhook": {"status": False},
            "emoji": {"status": False},
            "ban": {"status": False},
            "kick": {"status": False},
            "channel": {"status": False},
            "role": {"status": False}
        }

        await self.bot.db.execute(
            """
            INSERT INTO antinuke (guild_id, botadd, webhook, emoji, ban, kick, channel, role)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (guild_id) DO UPDATE SET
                botadd = EXCLUDED.botadd,
                webhook = EXCLUDED.webhook,
                emoji = EXCLUDED.emoji,
                ban = EXCLUDED.ban,
                kick = EXCLUDED.kick,
                channel = EXCLUDED.channel,
                role = EXCLUDED.role
            """,
            ctx.guild.id,
            json.dumps(disabled_config["botadd"]),
            json.dumps(disabled_config["webhook"]),
            json.dumps(disabled_config["emoji"]),
            json.dumps(disabled_config["ban"]),
            json.dumps(disabled_config["kick"]),
            json.dumps(disabled_config["channel"]),
            json.dumps(disabled_config["role"])
        )

        if ctx.guild.id in self.config:
            self.config[ctx.guild.id] = Configuration(**{
                "guild_id": ctx.guild.id,
                **disabled_config
            })

        return await ctx.approve(
            "Disabled all antinuke protections\n"
            "All modules have been turned off"
        )
    
    @Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry) -> None:
        """Check for permission changes in audit logs"""
        if entry.guild.id not in self.config:
            return

        config = self.config[entry.guild.id]
        if not config.permissions:
            return

        if entry.action not in (
            discord.AuditLogAction.member_role_update,
            discord.AuditLogAction.role_create,
            discord.AuditLogAction.role_update
        ):
            return

        if entry.user.id in (config.whitelist + config.admins + [entry.guild.owner_id, entry.guild.me.id]):
            return
        if entry.action == discord.AuditLogAction.member_role_update:
            await self._check_member_permission_changes(entry, config)
        elif entry.action in (discord.AuditLogAction.role_create, discord.AuditLogAction.role_update):
            await self._check_role_permission_changes(entry, config)

    async def _check_member_permission_changes(self, entry: discord.AuditLogEntry, config: Configuration) -> None:
        """Check when members have roles added/removed"""
        if not entry.changes:
            return

        for change in entry.changes:
            if not change.key.endswith('_permissions'):
                continue

            old_perms = discord.Permissions(change.old_value or 0)
            new_perms = discord.Permissions(change.new_value or 0)

            for perm_rule in config.permissions:
                perm_name = perm_rule["permission"]
                perm_value = getattr(discord.Permissions, perm_name, None)
                
                if not perm_value:
                    continue

                if (perm_rule["type"] == "grant" and 
                    not old_perms.value & perm_value and 
                    new_perms.value & perm_value):
                    await self._punish_permission_violation(entry, perm_rule, "granted")
                
                elif (perm_rule["type"] == "remove" and 
                      old_perms.value & perm_value and 
                      not new_perms.value & perm_value):
                    await self._punish_permission_violation(entry, perm_rule, "removed")

    async def _check_role_permission_changes(self, entry: discord.AuditLogEntry, config: Configuration) -> None:
        """Check when role permissions are modified"""
        if not entry.changes:
            return

        for change in entry.changes: # FIX THIS LATER OZU U CUCK U HOMELESS BITCH
            if change.key != "permissions":
                continue

            old_perms = discord.Permissions(change.old_value or 0)
            new_perms = discord.Permissions(change.new_value or 0)

            for perm_rule in config.permissions:
                perm_name = perm_rule["permission"]
                perm_value = getattr(discord.Permissions, perm_name, None)
                
                if not perm_value:
                    continue

                if (perm_rule["type"] == "grant" and 
                    not old_perms.value & perm_value and 
                    new_perms.value & perm_value):
                    await self._punish_permission_violation(entry, perm_rule, "granted via role update")
                
                elif (perm_rule["type"] == "remove" and 
                      old_perms.value & perm_value and 
                      not new_perms.value & perm_value):
                    await self._punish_permission_violation(entry, perm_rule, "removed via role update")

    async def _punish_permission_violation(self, entry: discord.AuditLogEntry, perm_rule: dict, action: str) -> None:
        """
        Execute punishment for permission violations
        """
        punishment = perm_rule["punishment"].lower()
        reason = f"Antinuke: {perm_rule['permission']} permission {action}"
        reason = f"Vital Antinuke: {entry.user.name} ({entry.user.id}) {action} to {entry.target.name} ({entry.target.id}) {entry.guild.name} ({entry.guild.id})"
        
        try:
            if punishment == "ban":
                await entry.user.ban(reason=reason)
            elif punishment == "kick":
                await entry.user.kick(reason=reason)
            elif punishment == "stripstaff":
                await strip_dangerous_roles(entry.user, reason=reason)
            elif punishment == "timeout":
                if isinstance(entry.user, discord.Member):
                    await entry.user.timeout(datetime.timedelta(hours=1), reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["moderate_members"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to punish {entry.user.name} ({entry.user.id}) - [Contact Support]({self.bot.support_server})")