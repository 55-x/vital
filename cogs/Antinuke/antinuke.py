"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord

from discord.ext import commands
from discord.ext.commands import Cog, CommandError, command, group
from discord.ext.tasks import loop

from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools.ratelimit import ratelimiter
from library.tools import dangerous_permissions
from library import config

from typing import List, Literal, Optional, Dict
from pydantic import BaseModel


class Module(BaseModel):
    status: Optional[bool] = False
    punishment: Optional[Literal["ban", "kick", "stripstaff", None]] = None
    threshold: Optional[int] = 3
    command: Optional[bool] = False


class Permission(BaseModel):
    type: Literal["grant", "remove"]
    punishment: Literal["ban", "kick", "stripstaff"]
    permission: str


class Configuration(BaseModel):
    guild_id: Optional[int] = None
    whitelist: List[int] = []
    admins: List[int] = []

    botadd: Module = Module()
    webhook: Module = Module()
    emoji: Module = Module()
    ban: Module = Module()
    kick: Module = Module()
    channel: Module = Module()
    role: Module = Module()
    permissions: List[Permission] = []

    @classmethod
    def validate_data(cls, data: dict):
        data = dict(data)  # convert asyncpg.Record into a real dict

        # Fix Modules
        for field in ["botadd", "webhook", "emoji", "ban", "kick", "channel", "role"]:
            value = data.get(field)
            if isinstance(value, str):
                data[field] = {}

        # Fix permissions
        if isinstance(data.get("permissions"), str):
            data["permissions"] = []

        return cls(**data)

class AntiNuke(Cog, name="AntiNuke"):
    def __init__(
        self: "AntiNuke",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot
        self.config: Dict[int, Configuration] = dict()

    async def cog_load(self) -> None:
        self.revalidate_config.start()

    async def cog_unload(self) -> None:
        self.revalidate_config.cancel()
        
    async def cog_check(self, ctx: VitalContext) -> bool:
        if ctx.command.name == "admin":
            if not ctx.author.id == ctx.guild.owner_id:
                raise CommandError(
                    "You must be the **server owner** to run this command."
                )

            return True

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
            raise CommandError("You must be an **antinuke admin** to run this command.")

        return True

    @loop(seconds=30)
    async def revalidate_config(self):
        schedule_deletion: List[int] = list()

        for row in await self.bot.db.fetch(
            """
            SELECT * FROM antinuke
            """
        ):
            guild_id: int = row.get("guild_id")
            if guild := self.bot.get_guild(guild_id):
                self.config[guild_id] = Configuration.validate_data(row)
            else:
                schedule_deletion.append(guild_id)

        if schedule_deletion:
            await self.bot.db.executemany(
                """
                DELETE FROM antinuke
                WHERE guild_id = $1
                """,
                [(guild_id) for guild_id in schedule_deletion],
            )

    @Cog.listener()
    async def on_audit_log_entry_ban(self, entry: discord.AuditLogEntry) -> None:
        data: Configuration = self.config.get(entry.guild.id)
        if not data:
            return

        elif not data.ban.status:
            return

        elif entry.user.id in (
            data.whitelist + data.admins + [entry.guild.owner_id, entry.guild.me.id]
        ):
            return

        elif not (
            retry_after := ratelimiter(
                bucket=f"antinuke:ban:{entry.guild.id}",
                key=entry.user.id,
                rate=data.ban.threshold,
                per=9,
            )
        ):
            return

        await entry.guild.kick(
            entry.user, reason=f"Vital Antinuke: banned X/{data.ban.threshold} in 9 seconds"
        )

    @group(
        name="antinuke",
        usage="(subcommand) <args>",
        example="ban on --do ban",
        aliases=["an"],
        invoke_without_command=True,
    )
    async def antinuke(self, ctx: VitalContext) -> discord.Message:
        """
        Antinuke to protect your server
        """

        return await ctx.send_help()
    
    @antinuke.command(
        name="config",
        aliases=[
            "configuration",
            "settings",
        ],
    )
    async def antinuke_config(self, ctx: VitalContext) -> discord.Message:
        """
        View server configuration for Antinuke
        """

        configuration: Configuration = Configuration.validate_data(
            await self.bot.db.fetchrow(
                """
            SELECT * FROM antinuke
            WHERE guild_id = $1
            """,
                ctx.guild.id,
            )
        )

        enabled: int = 0
        for module, value in configuration:
            if not (status := getattr(value, "status", False)):
                continue

            enabled += 1

        embed = discord.Embed(
            color=config.Color.default,
            title="Settings",
            description=f"Antinuke is **{'enabled' if enabled else 'disabled'}** in this server",
        )

        embed.add_field(
            name="Modules",
            value=(
                "**Role Deletion:** "
                + (
                    config.Emote.approve
                    if configuration.role.status
                    else config.Emote.deny
                )
                + "\n**Emoji Deletion:** "
                + (
                    config.Emote.approve
                    if configuration.Emote.status
                    else config.Emote.deny
                )
                + "\n**Mass Member Ban:** "
                + (
                    config.Emote.approve
                    if configuration.ban.status
                    else config.Emote.deny
                )
                + "\n**Mass Member Kick:** "
                + (
                    config.Emote.approve
                    if configuration.kick.status
                    else config.Emote.deny
                )
                + "\n**Webhook Creation:** "
                + (
                    config.Emote.approve
                    if configuration.webhook.status
                    else config.Emote.deny
                )
                + "\n**Channel Creation/Deletion:** "
                + (
                    config.Emote.approve
                    if configuration.channel.status
                    else config.Emote.deny
                )
            ),
            inline=True,
        )
        embed.add_field(
            name="General",
            value=(
                f"**Super Admins:** {len(configuration.admins)}"
                + "\n**Whitelisted Bots:** "
                + str(
                    len(
                        [
                            member_id
                            for member_id in configuration.whitelist
                            if (member := self.bot.get_user(member_id)) and member.bot
                        ]
                    )
                )
                + "\n**Whitelisted Members:** "
                + str(
                    len(
                        [
                            member_id
                            for member_id in configuration.whitelist
                            if (member := self.bot.get_user(member_id))
                            and not member.bot
                        ]
                    )
                )
                + "\n**Protection Modules:** "
                + f"{enabled} enabled"
                + "\n**Watch Permission Grant:** "
                + (
                    str(
                        len(
                            [
                                permission
                                for permission in configuration.permissions
                                if permission.type == "grant"
                            ]
                        )
                    )
                    + "/"
                    + str(len(dangerous_permissions))
                    + " perms"
                )
                + "\n**Watch Permission Remove:** "
                + (
                    str(
                        len(
                            [
                                permission
                                for permission in configuration.permissions
                                if permission.type == "remove"
                            ]
                        )
                    )
                    + "/"
                    + str(len(dangerous_permissions))
                    + " perms"
                )
                + "\n**Deny Bot Joins (bot add):** "
                + (
                    config.Emote.approve
                    if configuration.botadd.status
                    else config.Emote.deny
                )
            ),
            inline=True,
        )

        return await ctx.send(embed=embed)

    @antinuke.command(
        name="whitelist",
        usage="(member or bot id)",
        example="110267825616084992",
    )
    async def antinuke_whitelist(
        self, ctx: VitalContext, *, member: discord.Member | discord.User
    ) -> discord.Message:
        """
        Whitelist a member from triggering antinuke or a bot to join
        """

        whitelist: List[int] = await self.bot.db.fetchval(
            """
            INSERT INTO antinuke (guild_id, whitelist)
            VALUES ($1, ARRAY[$2]::bigint[])
            ON CONFLICT (guild_id) DO UPDATE
            SET whitelist = CASE
                WHEN $2 = ANY(antinuke.whitelist) THEN array_remove(antinuke.whitelist, $2)
                ELSE antinuke.whitelist || ARRAY[$2]::bigint[]
                END
            RETURNING whitelist;
            """,
            ctx.guild.id,
            member.id,
        )

        if member.id in whitelist:
            return await ctx.approve(
                f"**{member}** is now whitelisted and "
                + (
                    "can join"
                    if member.bot and not isinstance(member, discord.Member)
                    else "will not trigger **antinuke**"
                )
            )
        else:
            return await ctx.approve(f"**{member}** is no longer whitelisted")

    @antinuke.command(
        name="admin",
        usage="(member)",
        example="@network",
    )
    async def antinuke_admin(self, ctx: VitalContext, *, member: discord.Member | discord.User) -> discord.Message:
        """
        Give a member permissions to edit antinuke settings.
        """

        if member.bot:
            return await ctx.warn("You cannot make a bot an **antinuke admin**")

        admins: List[int] = await self.bot.db.fetchval(
            """
            INSERT INTO antinuke (guild_id, admins)
            VALUES ($1, ARRAY[$2]::bigint[])
            ON CONFLICT (guild_id) DO UPDATE
            SET admins = CASE
                WHEN $2 = ANY(antinuke.admins) THEN array_remove(antinuke.admins, $2)
                ELSE antinuke.admins || ARRAY[$2]::bigint[]
                END
            RETURNING admins;
            """,
            ctx.guild.id,
            member.id,
        )

        if member.id in admins:
            return await ctx.approve(
                f"**{member}** is now an **antinuke admin** and can edit **antinuke settings**"
            )
        else:
            return await ctx.approve(
                f"**{member}** is no longer an **antinuke admin** and can no longer edit **antinuke settings**"
            )

    @antinuke.command(name="admins")
    async def antinuke_admins(self, ctx: VitalContext) -> discord.Message:
        """
        View all antinuke admins
        """

        admins: List[int] = (
            await self.bot.db.fetchval(
                """
            SELECT admins FROM antinuke
            WHERE guild_id = $1;
            """,
                ctx.guild.id,
            )
            or []
        )

        if not admins:
            return await ctx.warn("There are no **antinuke admins**")

        return await ctx.paginate(
            discord.Embed(
                title="Antinuke Admins",
                description=[f"<@{user_id}>" for user_id in admins],
            )
        )

    @antinuke.command(name="list")
    async def antinuke_list(self, ctx: VitalContext) -> discord.Message:
        """
        View all enabled modules along with whitelisted members & bots
        """

        configuration: Configuration = Configuration.validate_data(
            await self.bot.db.fetchrow(
                """
            SELECT * FROM antinuke
            WHERE guild_id = $1
            """,
                ctx.guild.id,
            )
        )

        entries: List = []

        if (ban := configuration.ban) and ban.status:
            entries.append(
                f"**ban** (do: {ban.punishment}, threshold: {ban.threshold}, cmd: {'on' if ban.command else 'off'})"
            )

        if (kick := configuration.kick) and kick.status:
            entries.append(
                f"**kick** (do: {kick.punishment}, threshold: {kick.threshold}, cmd: {'on' if kick.command else 'off'})"
            )

        if (role := configuration.role) and role.status:
            entries.append(
                f"**role** (do: {role.punishment}, threshold: {role.threshold}, cmd: {'on' if role.command else 'off'})"
            )

        if (channel := configuration.channel) and channel.status:
            entries.append(
                f"**channel** (do: {channel.punishment}, threshold: {channel.threshold})"
            )

        if (emoji := configuration.emoji) and emoji.status:
            entries.append(
                f"**emoji** (do: {emoji.punishment}, threshold: {emoji.threshold})"
            )

        if (webhook := configuration.webhook) and webhook.status:
            entries.append(
                f"**webhook** (do: {webhook.punishment}, threshold: {webhook.threshold})"
            )

        if (botadd := configuration.botadd) and botadd.status:
            entries.append(f"**botadd** (do: {botadd.punishment})")

        for user_id in configuration.whitelist:
            user: discord.Member = self.bot.get_user(user_id)

            entries.append(
                f"**{user or 'Unknown User'}** whitelisted (`{user_id}`) [`{'MEMBER' if not user.bot else 'BOT'}`]"
            )

        if not entries:
            return await ctx.warn("There are no **antinuke modules** enabled")

        return await ctx.paginate(
            discord.Embed(
                title="Antinuke modules & whitelist",
                description="\n".join(entries),
            )
        )
