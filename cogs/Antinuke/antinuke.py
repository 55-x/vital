"""
Vital Bot Framework
(c) 2025–present 440c
Licensed under the Eclipse Public License v2.0 (EPL-2.0).
Distributed on an "AS IS" basis, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND.
Full license available at: https://www.eclipse.org/legal/epl-2.0/
"""

# TODO: Expand whitelist support for specific actions.
# Protections pending whitelist implementation:
# - Vanity URL Protection
# - Role Deletion
# - Mass Member Ban
# - Emoji Deletion
# - Mass Member Kick
# - Channel Creation/Deletion
# - Webhook Creation
# - @everyone ping
# - Role creation
# - Role updates
# - Role grants/removals

import discord
import re
import json
import asyncio

from discord.ext.commands import BucketType, cooldown
from discord.ext.commands import Cog, CommandError, group, MissingPermissions
from discord.ext.tasks import loop
from discord.ui import Button, View
from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools.ratelimit import ratelimiter
from library.tools import dangerous_permissions
from library import config
from typing import List, Literal, Optional, Dict, Union, Any
from pydantic import BaseModel, ValidationError, validator

import logging

class Module(BaseModel):
    status: bool = False
    punishment: Optional[Literal["ban", "kick", "stripstaff"]] = None
    threshold: Optional[int] = 3
    command: Optional[bool] = False

class Permission(BaseModel):
    type: Literal["grant", "remove"]
    punishment: Literal["ban", "kick", "stripstaff"]
    permission: str

class PermissionsConfig(BaseModel):
    status: bool = False
    type: Literal["grant", "remove"] = "grant"
    permissions: List[Permission] = []

    @validator('permissions', pre=True, always=True)
    def check_permissions(cls, v):
        """Ensure permissions is always a list, even if None or empty string."""
        if isinstance(v, str) and not v.strip():
            return []
        if v is None:
            return []
        return v
    
class Configuration(BaseModel):
    guild_id: Optional[int] = None
    whitelist: List[int] = []
    admins: List[int] = []
    botadd: Optional[Module] = Module()
    webhook: Optional[Module] = Module(punishment="stripstaff")
    emoji: Optional[Module] = Module()
    ban: Optional[Module] = Module(punishment="stripstaff")
    kick: Optional[Module] = Module(punishment="stripstaff")
    channel: Optional[Module] = Module(punishment="stripstaff")
    role: Optional[Module] = Module(punishment="stripstaff")
    permissions: PermissionsConfig = PermissionsConfig()

    @classmethod
    def parse_permissions(cls, permissions_data: Any) -> PermissionsConfig:
        """
        Helper function to safely parse permissions data into PermissionsConfig.
        """
        try:
            logging.debug(f"Raw permissions data received for parsing: {permissions_data}")

            if isinstance(permissions_data, str):
                if not permissions_data.strip():
                    logging.warning("Permissions string is empty or whitespace. Returning default config.")
                    return PermissionsConfig()

                try:
                    permissions_data = json.loads(permissions_data)
                except json.JSONDecodeError as e:
                    logging.error(f"Error parsing permissions JSON: {e}")
                    return PermissionsConfig()

            logging.debug(f"Permissions data after deserialization: {permissions_data}")

            if isinstance(permissions_data, dict):
                if "permissions" not in permissions_data:
                    logging.error("Permissions data is missing 'permissions' key. Returning default config.")
                    return PermissionsConfig()

                permissions_list = permissions_data.get("permissions", [])
                if not isinstance(permissions_list, list):
                    logging.error("'permissions' field is not a list. Returning default config.")
                    return PermissionsConfig()

                permissions_objects = []
                for perm in permissions_list:
                    if isinstance(perm, dict):
                        try:
                            permissions_objects.append(Permission(**perm))
                        except ValidationError as e:
                            logging.error(f"Error validating permission data: {e} | Permission: {perm}")
                    else:
                        logging.warning(f"Invalid permission entry: {perm}")

                return PermissionsConfig(
                    status=bool(permissions_objects),
                    permissions=permissions_objects
                )

            logging.error(f"Unexpected permissions data type: {type(permissions_data)}. Returning default config.")
            return PermissionsConfig()

        except (json.JSONDecodeError, TypeError) as e:
            logging.error(f"Error parsing permissions data: {e}")
            return PermissionsConfig()

    @classmethod
    def parse_permissions_data(cls, permissions_data: Any) -> PermissionsConfig:
        """
        Helper function to safely parse permissions data into PermissionsConfig.
        """
        try:
            logging.debug(f"Attempting to parse permissions data: {permissions_data}")

            if isinstance(permissions_data, str) and not permissions_data.strip():
                permissions_data = None

            if not permissions_data:
                logging.warning("Permissions data is empty or None.")
                return PermissionsConfig()

            if isinstance(permissions_data, dict) and "permissions" in permissions_data:
                permissions_list = permissions_data["permissions"]
                if isinstance(permissions_list, list):
                    permissions_objects = []
                    for perm in permissions_list:
                        try:
                            permissions_objects.append(Permission(**perm))
                        except ValidationError as e:
                            logging.error(f"Error validating permission data: {e} | Permission: {perm}")
                    return PermissionsConfig(
                        status=bool(permissions_objects),
                        permissions=permissions_objects
                    )
            else:
                logging.warning("Permissions data is incorrectly structured.")
                return PermissionsConfig()

        except (json.JSONDecodeError, TypeError) as e:
            logging.error(f"Error parsing permissions data: {e}")
            return PermissionsConfig()
        
    @classmethod
    def validate_data(cls, data: Optional[Dict[str, Any]]) -> 'Configuration':
        """
        Validates and formats the configuration data into an instance of Configuration.
        """
        if data is None:
            return cls()

        data = dict(data)
        for field in ("botadd", "webhook", "emoji", "ban", "kick", "channel", "role"):
            if isinstance(data.get(field), str):
                try:
                    data[field] = json.loads(data[field])
                except (json.JSONDecodeError, TypeError):
                    data[field] = {}

        if isinstance(data.get("permissions"), str):
            try:
                data["permissions"] = json.loads(data["permissions"])
            except (json.JSONDecodeError, TypeError):
                data["permissions"] = {"status": False, "type": "grant", "permissions": []}

        return cls(**data)

class AntiNuke(Cog, name="AntiNuke"):
    """Cog providing anti-nuke protections against server nukes."""

    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.config: Dict[int, Configuration] = {}

    async def is_trusted(self, guild: discord.Guild, user_id: int) -> bool:
        """Check if a user is trusted (whitelist/admin/owner/bot itself)."""
        whitelist = Configuration["whitelist"]
        admins = Configuration["admins"]
        return user_id in (whitelist + admins + [guild.owner_id, guild.me.id])

    async def cog_load(self) -> None:
        self.revalidate_config.start()

    async def cog_unload(self) -> None:
        self.revalidate_config.cancel()

    async def cog_check(self, ctx: VitalContext) -> bool:
        config = await self.get_config(ctx.guild.id)
        check = await self.is_trusted(ctx.guild, ctx.author.id, config)
        if not check:
            await ctx.warn("You need to be an **antinuke** admin to use this command.")
            return
        else:
            return check

    async def get_config(self, guild_id: int):
        query = "SELECT whitelist, admins FROM antinuke WHERE guild_id = $1"
        row = await self.bot.db.fetchrow(query, guild_id)
        if row:
            return dict(row)
        return {"whitelist": [], "admins": []}

    async def is_trusted(self, guild: discord.Guild, user_id: int, config) -> bool:
        whitelist = config["whitelist"]
        admins = config["admins"]
        return user_id in (whitelist + admins + [guild.owner_id, guild.me.id])


    @loop(seconds=30)
    async def revalidate_config(self):
        if not self.bot.is_ready():
            return

        schedule_deletion: List[int] = []
        
        try:
            rows = await self.bot.db.fetch("SELECT * FROM antinuke")
        except Exception as e:
            logging.error(f"Error fetching antinuke configurations: {e}")
            return
        
        for row in rows:
            guild_id: int = row.get("guild_id")
            if guild_id is None:
                continue
            
            if guild := self.bot.get_guild(guild_id):
                try:
                    row_dict = dict(row)
                    
                    module_fields = ["botadd", "webhook", "emoji", "ban", "kick", "channel", "role"]
                    for field in module_fields:
                        row_dict[field] = self.safe_deserialize(field, row_dict.get(field))
                    
                    row_dict["permissions"] = self.safe_deserialize("permissions", row_dict.get("permissions"))

                    if isinstance(row_dict.get("permissions"), list):
                        row_dict["permissions"] = PermissionsConfig(
                            status=True if row_dict.get("permissions") else False,
                            permissions=[Permission(**p) for p in row_dict["permissions"]]
                        )

                    self.config[guild_id] = Configuration.parse_obj(row_dict)
                except Exception as e:
                    logging.error(f"Error validating configuration for guild {guild_id}: {e}")
            else:
                schedule_deletion.append(guild_id)

        if schedule_deletion:
            try:
                await self.bot.db.executemany(
                    "DELETE FROM antinuke WHERE guild_id = $1",
                    [(gid,) for gid in schedule_deletion]
                )
            except Exception as e:
                logging.error(f"Error deleting antinuke configurations for guilds {schedule_deletion}: {e}")

    def safe_deserialize(self, field_name: str, value: Any) -> Any:
        """
        Safely deserializes a value from a string to a JSON object, logging errors if necessary.
        """
        if isinstance(value, str):
            logging.debug(f"Attempting to deserialize field {field_name}: {value}")

            if not value or value.strip() == "":
                logging.warning(f"Field {field_name} is an empty string. Using default value.")
                return {}

            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError) as e:
                logging.error(f"Invalid JSON for field {field_name}: {e}")
                return {}
        return value

    async def handle_punishment(self, guild: discord.Guild, user: discord.User, 
                                module: Module, reason: str) -> None:
        if not module.punishment:
            return

        try:
            if module.punishment == "ban":
                await guild.ban(user, reason=reason)
            elif module.punishment == "kick":
                await guild.kick(user, reason=reason)
            elif module.punishment == "stripstaff":
                member = guild.get_member(user.id)
                if member:
                    roles_to_remove = [r for r in member.roles if r.position > 0]
                    if roles_to_remove:
                        await member.remove_roles(*roles_to_remove, reason=reason)
        except discord.Forbidden:
            try:
                await guild.owner.send(f"Failed to punish {user.name}: Missing permissions.")
            except:
                pass
        except Exception as e:
            try:
                await guild.owner.send(f"Error punishing {user.name}: {e}")
            except:
                pass

    async def notify_owner(self, guild: discord.Guild, message: str) -> None:
        try:
            await guild.owner.send(message)
        except:
            for name in ("mod-log", "antinuke-log", "logs", "bot-logs"):
                channel = discord.utils.get(guild.text_channels, name=name)
                if channel and channel.permissions_for(guild.me).send_messages:
                    await channel.send(message)
                    return

    async def get_recent_audit_entry(self, guild: discord.Guild, action: discord.AuditLogAction, target_id: int) -> Optional[discord.AuditLogEntry]:
        await asyncio.sleep(1)
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if entry.target and entry.target.id == target_id:
                    return entry
        except:
            pass
        return None

    @Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        guild = role.guild
        config = self.config.get(guild.id)
        if not config or not config.role.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.role_delete, role.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        await self.notify_owner(guild, f"🚨 **Role deleted:** {role.name} by {entry.user.mention}")
        await self.handle_punishment(guild, entry.user, config.role, "Role Deletion Protection Triggered")

    @Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        config = self.config.get(guild.id)
        if not config or not config.channel.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.channel_delete, channel.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        await self.notify_owner(guild, f"🚨 **Channel deleted:** {channel.name} by {entry.user.mention}")
        try:
            if isinstance(channel, discord.TextChannel):
                await guild.create_text_channel(name=channel.name, reason="Channel Deletion Protection")
            elif isinstance(channel, discord.VoiceChannel):
                await guild.create_voice_channel(name=channel.name, reason="Channel Deletion Protection")
            elif isinstance(channel, discord.CategoryChannel):
                await guild.create_category(name=channel.name, reason="Channel Deletion Protection")
        except:
            pass

        await self.handle_punishment(guild, entry.user, config.channel, "Channel Deletion Protection Triggered")

    @Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        guild = channel.guild
        config = self.config.get(guild.id)
        if not config or not config.channel.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.channel_create, channel.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        await self.notify_owner(guild, f"🚨 **Channel created:** {channel.name} by {entry.user.mention}")
        await self.handle_punishment(guild, entry.user, config.channel, "Channel Creation Protection Triggered")

    @Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before: List[discord.Emoji], after: List[discord.Emoji]):
        config = self.config.get(guild.id)
        if not config or not config.emoji.status:
            return

        deleted = set(before) - set(after)
        for emoji in deleted:
            entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.emoji_delete, emoji.id)
            if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
                continue

            await self.notify_owner(guild, f"🚨 **Emoji deleted:** {emoji.name} by {entry.user.mention}")
            await self.handle_punishment(guild, entry.user, config.emoji, "Emoji Deletion Protection Triggered")

    @Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        config = self.config.get(guild.id)
        if not config or not config.ban.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.ban, user.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        if not ratelimiter(
            bucket=f"antinuke:ban:{guild.id}",
            key=entry.user.id,
            rate=config.ban.threshold or 3,
            per=9,
        ):
            return

        await self.notify_owner(guild, f"🚨 **Mass ban detected by:** {entry.user.mention}")
        await self.handle_punishment(guild, entry.user, config.ban, "Mass Ban Protection Triggered")

    @Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        config = self.config.get(guild.id)
        if not config or not config.kick.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.kick, member.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        if not ratelimiter(
            bucket=f"antinuke:kick:{guild.id}",
            key=entry.user.id,
            rate=config.kick.threshold or 3,
            per=9,
        ):
            return

        await self.notify_owner(guild, f"🚨 **Mass kick detected by:** {entry.user.mention}")
        await self.handle_punishment(guild, entry.user, config.kick, "Mass Kick Protection Triggered")

    @Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        config = self.config.get(guild.id)
        if not config or not config.botadd.status:
            return

        if not member.bot:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.bot_add, member.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        await self.notify_owner(guild, f"🚨 **Bot joined:** {member.name} added by {entry.user.mention}")
        try:
            await guild.kick(member, reason="Bot Join Protection Triggered")
        except:
            pass

        await self.handle_punishment(guild, entry.user, config.botadd, "Bot Join Protection Triggered")

    @Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        print("webhook enabled.")
        guild = channel.guild
        config = self.config.get(guild.id)
        if not config or not config.webhook.status:
            return

        entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.webhook_create, channel.id)
        if not entry or await self.is_trusted(guild, entry.user.id, Configuration):
            return

        await self.notify_owner(guild, f"🚨 **Webhook created by:** {entry.user.mention} in {channel.mention}")
        await self.handle_punishment(guild, entry.user, config.webhook, "Webhook Creation Protection Triggered")

    @Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild):
        guild = after
        config = self.config.get(guild.id)
        if not config or not config.permissions.status:
            return

        if before.default_role.permissions != after.default_role.permissions:
            if after.default_role.permissions.administrator:
                entry = await self.get_recent_audit_entry(guild, discord.AuditLogAction.guild_update, guild.id)
                if entry and not await self.is_trusted(guild, entry.user.id, Configuration):
                    await self.notify_owner(guild, f"🚨 **ADMINISTRATOR permission detected given to @everyone by {entry.user.mention}!**")
                    if config.permissions and config.permissions.permissions:
                        for perm in config.permissions.permissions:
                            if perm.permission == 'administrator':
                                await self.handle_punishment(guild, entry.user, Module(punishment=perm.punishment), "Dangerous Permission Detected")
                                break
                        else:
                            await self.handle_punishment(guild, entry.user, Module(punishment="stripstaff"), "Dangerous Permission Detected")

    @group(
        name="antinuke",
        usage="(subcommand) <args>",
        example="set ban on --threshold 5 --punishment ban",
        aliases=["an"],
        invoke_without_command=True,
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke(self, ctx: VitalContext) -> discord.Message:
        """Displays the Antinuke help message."""

        return await ctx.send_help()
        

    @antinuke.command(
        name="config", 
        aliases=["configuration", "settings"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_config(self, ctx: VitalContext) -> discord.Message:
        """Displays the current antinuke configuration for the server."""

        record = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
        )

        if not record:
            return await ctx.warn("No antinuke configuration found for this server.")

        record_dict = dict(record)

        def deserialize_json(field, field_name):
            if isinstance(field, str) and field.strip():
                try:
                    return json.loads(field)
                except json.JSONDecodeError as e:
                    logging.error(f"Invalid JSON for field '{field_name}': {e} | Value: {field}")
                    return {}
            elif field in (None, ""):
                return {}
            return field

        record_dict['botadd'] = deserialize_json(record_dict.get('botadd'), 'botadd')
        record_dict['webhook'] = deserialize_json(record_dict.get('webhook'), 'webhook')
        record_dict['emoji'] = deserialize_json(record_dict.get('emoji'), 'emoji')
        record_dict['ban'] = deserialize_json(record_dict.get('ban'), 'ban')
        record_dict['kick'] = deserialize_json(record_dict.get('kick'), 'kick')
        record_dict['channel'] = deserialize_json(record_dict.get('channel'), 'channel')
        record_dict['role'] = deserialize_json(record_dict.get('role'), 'role')

        permissions_data = record_dict.get('permissions')

        if isinstance(permissions_data, str):
            try:
                permissions_data = json.loads(permissions_data) if permissions_data.strip() else {}
            except json.JSONDecodeError as e:
                logging.error(f"Invalid JSON for permissions field: {e}")
                permissions_data = {}

        permissions_objects = []
        if isinstance(permissions_data.get("permissions", []), list):
            for p in permissions_data["permissions"]:
                try:
                    permissions_objects.append(Permission(**p))
                except (json.JSONDecodeError, TypeError) as e:
                    logging.error(f"Error parsing permission: {e} | Permission: {p}")
                    continue

        permissions_config = PermissionsConfig(
            status=len(permissions_objects) > 0,
            permissions=permissions_objects
        )

        record_dict['permissions'] = permissions_config

        try:
            configuration = Configuration.parse_obj(record_dict)
        except Exception as e:
            logging.error(f"Error parsing configuration for guild {ctx.guild.id}: {e}")
            return await ctx.warn("An error occurred while parsing the antinuke configuration.")

        enabled_modules = [
            module for module, value in {
                "role": configuration.role.status,
                "emoji": configuration.emoji.status,
                "ban": configuration.ban.status,
                "kick": configuration.kick.status,
                "channel": configuration.channel.status,
                "webhook": configuration.webhook.status,
                "botadd": configuration.botadd.status,
                "permissions": configuration.permissions.status
            }.items() if value
        ]

        enabled = len(enabled_modules) > 0

        embed = discord.Embed(
            color=config.Color.default,
            title="Antinuke Settings",
            description=f"Antinuke is **{'enabled' if enabled else 'disabled'}** in this server."
        )

        embed.add_field(
            name="Modules",
            value="\n".join([
                f"**Role Deletion:** {config.Emote.approve if configuration.role.status else config.Emote.deny}",
                f"**Emoji Deletion:** {config.Emote.approve if configuration.emoji.status else config.Emote.deny}",
                f"**Mass Member Ban:** {config.Emote.approve if configuration.ban.status else config.Emote.deny}",
                f"**Mass Member Kick:** {config.Emote.approve if configuration.kick.status else config.Emote.deny}",
                f"**Webhook Creation:** {config.Emote.approve if configuration.webhook.status else config.Emote.deny}",
                f"**Channel Creation/Deletion:** {config.Emote.approve if configuration.channel.status else config.Emote.deny}",
                f"**Bot Joins:** {config.Emote.approve if configuration.botadd.status else config.Emote.deny}",
                f"**Dangerous Permissions:** {config.Emote.approve if configuration.permissions.status else config.Emote.deny}"
            ]),
            inline=True,
        )

        whitelist = []
        admins = []

        if configuration.whitelist:
            whitelist = [
                self.bot.get_user(uid) for uid in configuration.whitelist 
                if self.bot.get_user(uid) and self.bot.get_user(uid).bot
            ]

        if configuration.admins:
            admins = [
                self.bot.get_user(uid) for uid in configuration.admins
                if self.bot.get_user(uid) and not self.bot.get_user(uid).bot
            ]

        embed.add_field(
            name="General",
            value=(
                f"**Super Admins:** {len(configuration.admins)}\n"
                f"**Whitelisted Bots:** {len([m for m in configuration.whitelist if self.bot.get_user(m) and self.bot.get_user(m).bot])}\n"
                f"**Whitelisted Members:** {len([m for m in configuration.whitelist if self.bot.get_user(m) and not self.bot.get_user(m).bot])}\n"
                f"**Enabled Modules:** {len(enabled_modules)}/8\n"
                f"**Watch Permission Grant:** {len([p for p in configuration.permissions.permissions if p.type == 'grant'])}/12\n"
                f"**Watch Permission Remove:** {len([p for p in configuration.permissions.permissions if p.type == 'remove'])}/12"
            ),
            inline=True,
        )

        return await ctx.send(embed=embed)


    @antinuke.command(
        name="whitelist", 
        usage="<action> <member>",
        example="add @network",
        aliases=["trusted", "trust"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_whitelist(
        self, 
        ctx: VitalContext, 
        action: Literal["add", "remove"] = None,
        member: discord.Member = None, 
    ) -> discord.Message:
        """Adds or removes a member or bot from the antinuke whitelist."""

        if not action or not member:
            return await ctx.send_help()
        
        record = await self.bot.db.fetchrow(
            "SELECT whitelist FROM antinuke WHERE guild_id = $1", ctx.guild.id
        ) or {"whitelist": []}
        
        try:
            if isinstance(record["whitelist"], str):
                whitelist = []
                if record["whitelist"].strip():
                    try:
                        whitelist = set(json.loads(record["whitelist"]) or [])
                    except json.JSONDecodeError as e:
                        logging.error(f"Invalid JSON for whitelist: {e}")
                        whitelist = set()
                else:
                    whitelist = set()
            else:
                whitelist = set(record["whitelist"] or [])
        except (json.JSONDecodeError, TypeError):
            whitelist = set()

        if action == "add":
            if member.id in whitelist:
                raise CommandError(f"{member.mention} is already **whitelisted**.")
            whitelist.add(member.id)
            action_done = "added to"
        else:
            if member.id not in whitelist:
                raise CommandError(f"{member.mention} is **not whitelisted**.")
            whitelist.remove(member.id)
            action_done = "removed from"

        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)", 
            ctx.guild.id
        )
        
        if exists:
            await self.bot.db.execute(
                "UPDATE antinuke SET whitelist = $1 WHERE guild_id = $2",
                list(whitelist), ctx.guild.id
            )
        else:
            await self.bot.db.execute(
                "INSERT INTO antinuke (guild_id, whitelist) VALUES ($1, $2)",
                ctx.guild.id, list(whitelist)
            )

        return await ctx.approve(f"{member.mention} has been **{action_done}** the antinuke whitelist.")

    @antinuke.command(
        name="admin",
        usage="<action> <member>",
        example="add @network",
        aliases=["admins", "superadmin", "superadmins"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_admin(
        self, 
        ctx: VitalContext, 
        action: Literal["add", "remove"] = None,
        member: discord.Member = None, 
    ) -> discord.Message:
        """Adds or removes an antinuke super admin."""

        if not action or not member:
            return await ctx.send_help()
        
        if member.id == ctx.guild.owner_id:
            return await ctx.send("The server owner is already an antinuke admin by default.")
        
            
        record = await self.bot.db.fetchrow(
            "SELECT admins FROM antinuke WHERE guild_id = $1", ctx.guild.id
        ) or {"admins": []}
        
        try:
            if isinstance(record["admins"], str):
                admins = set(json.loads(record["admins"]) or [])
            else:
                admins = set(record["admins"] or [])
        except (json.JSONDecodeError, TypeError):
            admins = set()

        if action == "add":
            if member.id in admins:
                raise CommandError(f"{member.mention} is already an **antinuke admin**.")
            admins.add(member.id)
            action_done = "added as"
        else:
            if member.id not in admins:
                raise CommandError(f"{member.mention} is **not an antinuke admin**.")
            admins.remove(member.id)
            action_done = "removed from"

        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)", 
            ctx.guild.id
        )
        
        if exists:
            await self.bot.db.execute(
                "UPDATE antinuke SET admins = $1 WHERE guild_id = $2",
                list(admins), ctx.guild.id
            )
        else:
            await self.bot.db.execute(
                "INSERT INTO antinuke (guild_id, admins) VALUES ($1, $2)",
                ctx.guild.id, list(admins)
            )

        return await ctx.approve(f"{member.mention} has been **{action_done}** an antinuke admin.")

    @antinuke.command(
        name="list",
        aliases=["show", "view"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_list(self, ctx: VitalContext) -> discord.Message:
        """Lists all whitelisted members and superadmins."""
        

        record = await self.bot.db.fetchrow(
            "SELECT whitelist, admins FROM antinuke WHERE guild_id = $1", ctx.guild.id
        ) or {"whitelist": [], "admins": []}

        try:
            if isinstance(record.get("whitelist"), str):
                whitelist_ids = json.loads(record.get("whitelist") or "[]")
            else:
                whitelist_ids = record.get("whitelist") or []
                
            if isinstance(record.get("admins"), str):
                admin_ids = json.loads(record.get("admins") or "[]")
            else:
                admin_ids = record.get("admins") or []
        except (json.JSONDecodeError, TypeError):
            whitelist_ids = []
            admin_ids = []

        whitelist = [
            self.bot.get_user(uid) for uid in whitelist_ids
            if self.bot.get_user(uid)
        ]
        admins = [
            self.bot.get_user(uid) for uid in admin_ids
            if self.bot.get_user(uid)
        ]

        owner = ctx.guild.owner
        if owner and owner not in admins:
            admins.insert(0, owner)

        description = ""

        if whitelist:
            description += "**Whitelisted Users/Bots:**\n" + "\n".join(f"・{m.mention}" for m in whitelist) + "\n\n"
        else:
            description += "**Whitelisted Users/Bots:**\n・*(none)*\n\n"

        if admins:
            description += "**Antinuke Admins:**\n" + "\n".join(f"・{m.mention}" for m in admins)
        else:
            description += "**Antinuke Admins:**\n・*(none)*"

        embed = discord.Embed(
            title="Antinuke Configuration",
            description=description,
            color=config.Color.default,
        )

        return await ctx.send(embed=embed)
    
    @antinuke.command(
        name="set",
        usage="<module> <status> --(threshold) --(punishment)",
        example="ban on --threshold 5 --punishment ban",
        aliases=['enable']
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_set(
        self, 
        ctx: VitalContext,
        module: Literal["botadd", "webhook", "emoji", "ban", "kick", "channel", "role", "permissions"] = None,
        status: Literal["on", "off"] = None,
        threshold: Optional[int] = None,
        punishment: Optional[Literal["ban", "kick", "stripstaff"]] = None
    ) -> discord.Message:
        """
        Configure antinuke protection modules.
        """

        if not module or not status:
            return await ctx.send_help()

        record = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
        )
        
        configuration = Configuration.validate_data(record)
        
        if threshold is not None and threshold < 1:
            raise CommandError("Threshold must be at least 1.")
        
        if module == "botadd":
            configuration.botadd.status = status == "on"
            if threshold is not None:
                configuration.botadd.threshold = threshold
            if punishment is not None:
                configuration.botadd.punishment = punishment
        elif module == "webhook":
            configuration.webhook.status = status == "on"
            if threshold is not None:
                configuration.webhook.threshold = threshold
            if punishment is not None:
                configuration.webhook.punishment = punishment
        elif module == "emoji":
            configuration.emoji.status = status == "on"
            if threshold is not None:
                configuration.emoji.threshold = threshold
            if punishment is not None:
                configuration.emoji.punishment = punishment
        elif module == "ban":
            configuration.ban.status = status == "on"
            if threshold is not None:
                configuration.ban.threshold = threshold
            if punishment is not None:
                configuration.ban.punishment = punishment
        elif module == "kick":
            configuration.kick.status = status == "on"
            if threshold is not None:
                configuration.kick.threshold = threshold
            if punishment is not None:
                configuration.kick.punishment = punishment
        elif module == "channel":
            configuration.channel.status = status == "on"
            if threshold is not None:
                configuration.channel.threshold = threshold
            if punishment is not None:
                configuration.channel.punishment = punishment
        elif module == "role":
            configuration.role.status = status == "on"
            if threshold is not None:
                configuration.role.threshold = threshold
            if punishment is not None:
                configuration.role.punishment = punishment
        elif module == "permissions":
            configuration.permissions.status = status == "on"
            if threshold is not None:
                raise CommandError("Threshold cannot be set for permissions module.")
            if punishment is not None:
                raise CommandError("Punishment is configured separately for permissions module.")
        
        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)", 
            ctx.guild.id
        )
        
        module_data = {
            "botadd": configuration.botadd.model_dump(),
            "webhook": configuration.webhook.model_dump(),
            "emoji": configuration.emoji.model_dump(),
            "ban": configuration.ban.model_dump(),
            "kick": configuration.kick.model_dump(),
            "channel": configuration.channel.model_dump(),
            "role": configuration.role.model_dump(),
            "permissions": configuration.permissions.model_dump(),
        }
        
        if exists:
            await self.bot.db.execute(
                f"UPDATE antinuke SET {module} = $1 WHERE guild_id = $2",
                json.dumps(module_data[module]), ctx.guild.id
            )
        else:
            await self.bot.db.execute(
                f"INSERT INTO antinuke (guild_id, {module}) VALUES ($1, $2)",
                ctx.guild.id, json.dumps(module_data[module])
            )

        self.config[ctx.guild.id] = configuration
        
        status_str = "enabled" if status == "on" else "disabled"
        threshold_str = f" with threshold {threshold}" if threshold is not None and status == "on" else ""
        punishment_str = f" and punishment \"{punishment}\"" if punishment is not None and status == "on" else ""
        
        return await ctx.approve(f"**{module.title()} protection** has been **{status_str}**{threshold_str}{punishment_str}.")
    

    @antinuke.command(
        name="permissions",
        usage="<status> <permission> --(punishment)",
        example="on administrator --punishment ban",
        aliases=["perms"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def antinuke_permissions(
        self,
        ctx: VitalContext,
        status: Literal["on", "off"] = None,
        permission: str = None,
        punishment: Optional[Literal["ban", "kick", "stripstaff"]] = None,
    ) -> discord.Message:
        """
        Configure antinuke protection for monitoring dangerous permissions being granted or removed.
        """

        if status is None or permission is None:
            return await ctx.send_help()

        permission = permission.lower()
        if permission not in dangerous_permissions:
            return await ctx.warn(
                f"**Invalid permission**. Please choose from the following dangerous permissions:\n{', '.join(dangerous_permissions)}"
            )

        record = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
        )

        configuration = Configuration.validate_data(record)

        if status == "on":
            configuration.permissions.status = True

            permission_exists = False
            for perm in configuration.permissions.permissions:
                if perm.permission == permission:
                    perm.punishment = punishment or perm.punishment
                    permission_exists = True
                    break
                
            if not permission_exists:
                configuration.permissions.permissions.append(Permission(
                    permission=permission,
                    punishment=punishment or "stripstaff",
                    type="grant"
                ))
        else:
            configuration.permissions.permissions = [
                perm for perm in configuration.permissions.permissions if perm.permission != permission
            ]
            
            if not configuration.permissions.permissions:
                configuration.permissions.status = False

        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)",
            ctx.guild.id,
        )

        permissions_data = configuration.permissions.model_dump()

        if exists:
            await self.bot.db.execute(
                "UPDATE antinuke SET permissions = $1 WHERE guild_id = $2",
                json.dumps(permissions_data),
                ctx.guild.id,
            )
        else:
            await self.bot.db.execute(
                "INSERT INTO antinuke (guild_id, permissions) VALUES ($1, $2)",
                ctx.guild.id,
                json.dumps(permissions_data),
            )

        self.config[ctx.guild.id] = configuration

        status_str = "enabled" if status == "on" else "disabled"
        punishment_str = f" with punishment \"{punishment}\"" if punishment and status == "on" else ""

        return await ctx.approve(
            f"**{permission.title()} protection** has been **{status_str}**{punishment_str}."
        )

    @antinuke.command(
        name="enableall"
    )
    @cooldown(1, 5, BucketType.user)
    async def antinuke_enableall(self, ctx: VitalContext) -> discord.Message:
        """
        Enable all antinuke protection modules.
        """


        record = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
        )

        configuration = Configuration.validate_data(record)

        embed = discord.Embed(
            title="Enabling Antinuke Modules",
            description="",
            color=config.Color.default
        )

        modules = [
            ("Bot Add Protection", configuration.botadd),
            ("Webhook Protection", configuration.webhook),
            ("Emoji Protection", configuration.emoji),
            ("Ban Protection", configuration.ban),
            ("Kick Protection", configuration.kick),
            ("Channel Protection", configuration.channel),
            ("Role Protection", configuration.role),
            ("Permissions Protection", configuration.permissions),
        ]

        lines = [f"{config.Emote.deny} {name}" for name, _ in modules]
        embed.description = "\n".join(lines)
        message = await ctx.send(embed=embed)

        for index, (name, module) in enumerate(modules):
            await asyncio.sleep(0.6)

            module.status = True
            lines[index] = f"{config.Emote.approve} {name}"
            embed.description = "\n".join(lines)
            await message.edit(embed=embed)

        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)", 
            ctx.guild.id
        )

        module_data = {
            "botadd": configuration.botadd.model_dump(),
            "webhook": configuration.webhook.model_dump(),
            "emoji": configuration.emoji.model_dump(),
            "ban": configuration.ban.model_dump(),
            "kick": configuration.kick.model_dump(),
            "channel": configuration.channel.model_dump(),
            "role": configuration.role.model_dump(),
            "permissions": configuration.permissions.model_dump(),
        }

        if exists:
            await self.bot.db.execute(
                """
                UPDATE antinuke
                SET botadd = $1, webhook = $2, emoji = $3, ban = $4, kick = $5, channel = $6, role = $7, permissions = $8
                WHERE guild_id = $9
                """,
                json.dumps(module_data["botadd"]),
                json.dumps(module_data["webhook"]),
                json.dumps(module_data["emoji"]),
                json.dumps(module_data["ban"]),
                json.dumps(module_data["kick"]),
                json.dumps(module_data["channel"]),
                json.dumps(module_data["role"]),
                json.dumps(module_data["permissions"]),
                ctx.guild.id
            )
        else:
            await self.bot.db.execute(
                """
                INSERT INTO antinuke (guild_id, botadd, webhook, emoji, ban, kick, channel, role, permissions)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                ctx.guild.id,
                json.dumps(module_data["botadd"]),
                json.dumps(module_data["webhook"]),
                json.dumps(module_data["emoji"]),
                json.dumps(module_data["ban"]),
                json.dumps(module_data["kick"]),
                json.dumps(module_data["channel"]),
                json.dumps(module_data["role"]),
                json.dumps(module_data["permissions"]),
            )

        self.config[ctx.guild.id] = configuration

        embed.title = None
        embed.description = f"{config.Emote.approve} All **antinuke protections** are now active."
        await message.edit(embed=embed)

        return message
    
    @antinuke.command(
        name="disableall"
    )
    @cooldown(1, 5, BucketType.user)
    async def antinuke_disableall(self, ctx: VitalContext) -> discord.Message:
        """
        Disable all antinuke protection modules.
        """


        record = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
        )

        configuration = Configuration.validate_data(record)

        embed = discord.Embed(
            title="Disabling Antinuke Modules",
            description="",
            color=config.Color.default
        )

        modules = [
            ("Bot Add Protection", configuration.botadd),
            ("Webhook Protection", configuration.webhook),
            ("Emoji Protection", configuration.emoji),
            ("Ban Protection", configuration.ban),
            ("Kick Protection", configuration.kick),
            ("Channel Protection", configuration.channel),
            ("Role Protection", configuration.role),
            ("Permissions Protection", configuration.permissions),
        ]

        lines = [f"{config.Emote.approve} {name}" for name, _ in modules]
        embed.description = "\n".join(lines)
        message = await ctx.send(embed=embed)

        for index, (name, module) in enumerate(modules):
            await asyncio.sleep(0.6)

            module.status = False
            lines[index] = f"{config.Emote.deny} {name}"
            embed.description = "\n".join(lines)
            await message.edit(embed=embed)

        exists = await self.bot.db.fetchval(
            "SELECT EXISTS(SELECT 1 FROM antinuke WHERE guild_id = $1)", 
            ctx.guild.id
        )

        module_data = {
            "botadd": configuration.botadd.model_dump(),
            "webhook": configuration.webhook.model_dump(),
            "emoji": configuration.emoji.model_dump(),
            "ban": configuration.ban.model_dump(),
            "kick": configuration.kick.model_dump(),
            "channel": configuration.channel.model_dump(),
            "role": configuration.role.model_dump(),
            "permissions": configuration.permissions.model_dump(),
        }

        if exists:
            await self.bot.db.execute(
                """
                UPDATE antinuke
                SET botadd = $1, webhook = $2, emoji = $3, ban = $4, kick = $5, channel = $6, role = $7, permissions = $8
                WHERE guild_id = $9
                """,
                json.dumps(module_data["botadd"]),
                json.dumps(module_data["webhook"]),
                json.dumps(module_data["emoji"]),
                json.dumps(module_data["ban"]),
                json.dumps(module_data["kick"]),
                json.dumps(module_data["channel"]),
                json.dumps(module_data["role"]),
                json.dumps(module_data["permissions"]),
                ctx.guild.id
            )
        else:
            await self.bot.db.execute(
                """
                INSERT INTO antinuke (guild_id, botadd, webhook, emoji, ban, kick, channel, role, permissions)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                ctx.guild.id,
                json.dumps(module_data["botadd"]),
                json.dumps(module_data["webhook"]),
                json.dumps(module_data["emoji"]),
                json.dumps(module_data["ban"]),
                json.dumps(module_data["kick"]),
                json.dumps(module_data["channel"]),
                json.dumps(module_data["role"]),
                json.dumps(module_data["permissions"]),
            )

        self.config[ctx.guild.id] = configuration

        embed.title = None
        embed.description = f"{config.Emote.approve} All **antinuke protections** have been disabled."
        await message.edit(embed=embed)

        return message