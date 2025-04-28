"""
Vital Bot Framework
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license details: https://www.eclipse.org/legal/epl-2.0/
"""

""" TODO: NOTE: add people to certain whitelist.
Vanity Protection: :approve~1:
Role Deletion: :approve~1:
Mass Member Ban: :approve~1:
Emoji Deletion: :approve~1:
Mass Member Kick: :approve~1:
Channel Creation/Deletion: :approve~1:
Webhook Creation: :approve~1:
@everyone ping
roles creation
role update 
role add
"""

import discord
from discord.ext.commands import Cog, CommandError, group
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
        """
        Validates and formats the configuration data into an instance of Configuration.

        Args:
            data (dict): The raw configuration data.

        Returns:
            Configuration: The validated Configuration object.
        """
        data = dict(data)  # convert asyncpg.Record into a real dict

        for field in ["botadd", "webhook", "emoji", "ban", "kick", "channel", "role"]:
            value = data.get(field)
            if isinstance(value, str):
                data[field] = {}

        if isinstance(data.get("permissions"), str):
            data["permissions"] = []

        return cls(**data)


class AntiNuke(Cog, name="AntiNuke"):
    def __init__(self, bot: VitalSuper) -> None:
        """
        Initializes the AntiNuke cog with the bot instance.

        Args:
            bot (VitalSuper): The bot instance.
        """
        self.bot: VitalSuper = bot
        self.config: Dict[int, Configuration] = {}

    async def cog_load(self) -> None:
        """Starts the revalidate_config loop when the cog is loaded."""
        self.revalidate_config.start()

    async def cog_unload(self) -> None:
        """Cancels the revalidate_config loop when the cog is unloaded."""
        self.revalidate_config.cancel()

    async def cog_check(self, ctx: VitalContext) -> bool:
        """
        Ensures the user has appropriate permissions to execute the command.

        Args:
            ctx (VitalContext): The context of the command.

        Returns:
            bool: Whether the user can run the command.
        """
        if ctx.command.name == "admin":
            if ctx.author.id != ctx.guild.owner_id:
                raise CommandError("You must be the **server owner** to run this command.")
            return True

        admins = set(
            await self.bot.db.fetchval(
                "SELECT admins FROM antinuke WHERE guild_id = $1", ctx.guild.id
            ) or []
        )
        admins.add(ctx.guild.owner_id)

        if ctx.author.id not in admins:
            raise CommandError("You must be an **antinuke admin** to run this command.")

        return True

    @loop(seconds=30)
    async def revalidate_config(self):
        """Periodically validates and updates the configuration for all servers."""
        schedule_deletion: List[int] = []

        for row in await self.bot.db.fetch("SELECT * FROM antinuke"):
            guild_id: int = row.get("guild_id")
            if guild := self.bot.get_guild(guild_id):
                self.config[guild_id] = Configuration.validate_data(row)
            else:
                schedule_deletion.append(guild_id)

        if schedule_deletion:
            await self.bot.db.executemany(
                "DELETE FROM antinuke WHERE guild_id = $1", [(guild_id,) for guild_id in schedule_deletion]
            )

    @Cog.listener()
    async def on_audit_log_entry_ban(self, entry: discord.AuditLogEntry) -> None:
        """Handles audit log entries for bans and applies antinuke protections."""
        data: Configuration = self.config.get(entry.guild.id)
        if not data or not data.ban.status:
            return

        if entry.user.id in data.whitelist + data.admins + [entry.guild.owner_id, entry.guild.me.id]:
            return

        if not ratelimiter(
            bucket=f"antinuke:ban:{entry.guild.id}",
            key=entry.user.id,
            rate=data.ban.threshold,
            per=9,
        ):
            return

        await entry.guild.kick(entry.user, reason=f"Vital Antinuke: banned X/{data.ban.threshold} in 9 seconds")

    @group(
        name="antinuke",
        usage="(subcommand) <args>",
        example="ban on --do ban",
        aliases=["an"],
        invoke_without_command=True,
    )
    async def antinuke(self, ctx: VitalContext) -> discord.Message:
        """Displays the Antinuke help message."""
        return await ctx.send_help()

    @antinuke.command(name="config", aliases=["configuration", "settings"])
    async def antinuke_config(self, ctx: VitalContext) -> discord.Message:
        """Displays the current antinuke configuration for the server."""
        configuration: Configuration = Configuration.validate_data(
            await self.bot.db.fetchrow(
                "SELECT * FROM antinuke WHERE guild_id = $1", ctx.guild.id
            )
        )

        enabled = sum(1 for module, value in configuration if value.status)
        embed = discord.Embed(
            color=config.Color.default,
            title="Settings",
            description=f"Antinuke is **{'enabled' if enabled else 'disabled'}** in this server",
        )

        embed.add_field(
            name="Modules",
            value=(
                f"**Role Deletion:** {config.Emote.approve if configuration.role.status else config.Emote.deny}\n"
                f"**Emoji Deletion:** {config.Emote.approve if configuration.emoji.status else config.Emote.deny}\n"
                f"**Mass Member Ban:** {config.Emote.approve if configuration.ban.status else config.Emote.deny}\n"
                f"**Mass Member Kick:** {config.Emote.approve if configuration.kick.status else config.Emote.deny}\n"
                f"**Webhook Creation:** {config.Emote.approve if configuration.webhook.status else config.Emote.deny}\n"
                f"**Channel Creation/Deletion:** {config.Emote.approve if configuration.channel.status else config.Emote.deny}"
            ),
            inline=True,
        )
        embed.add_field(
            name="General",
            value=(
                f"**Super Admins:** {len(configuration.admins)}\n"
                f"**Whitelisted Bots:** {len([m for m in configuration.whitelist if self.bot.get_user(m).bot])}\n"
                f"**Whitelisted Members:** {len([m for m in configuration.whitelist if not self.bot.get_user(m).bot])}\n"
                f"**Protection Modules:** {enabled} enabled\n"
                f"**Watch Permission Grant:** {len([p for p in configuration.permissions if p.type == 'grant'])}/{len(dangerous_permissions)} perms\n"
                f"**Watch Permission Remove:** {len([p for p in configuration.permissions if p.type == 'remove'])}/{len(dangerous_permissions)} perms\n"
                f"**Deny Bot Joins (bot add):** {config.Emote.approve if configuration.botadd.status else config.Emote.deny}"
            ),
            inline=True,
        )

        return await ctx.send(embed=embed)

    @antinuke.command(
        name="whitelist",
        usage="(member or bot ID)",
        example="110267825616084992",
    )
    async def antinuke_whitelist(
        self, ctx: VitalContext, *, member: discord.Member | discord.User
    ) -> discord.Message:
        """
        Add or remove a member or bot from the whitelist, preventing them from triggering antinuke actions.
        """
        
        # Modify whitelist in database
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

        # Inform user of the result
        action = (
            "can join" if member.bot and not isinstance(member, discord.Member)
            else "will not trigger **antinuke**"
        )

        return await ctx.approve(
            f"**{member}** is now whitelisted and {action}"
            if member.id in whitelist
            else f"**{member}** is no longer whitelisted"
        )


    @antinuke.command(
        name="admin",
        usage="(member)",
        example="@network",
    )
    async def antinuke_admin(
        self, ctx: VitalContext, *, member: discord.Member | discord.User
    ) -> discord.Message:
        """
        Grant or revoke antinuke admin permissions to a member.
        """

        if member.bot:
            return await ctx.warn("You cannot make a bot an **antinuke admin**.")

        # Modify admin status in database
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

        # Inform user of the result
        return await ctx.approve(
            f"**{member}** is now an **antinuke admin** and can manage settings."
            if member.id in admins
            else f"**{member}** is no longer an **antinuke admin**."
        )


    @antinuke.command(name="admins")
    async def antinuke_admins(self, ctx: VitalContext) -> discord.Message:
        """
        Display a list of all antinuke admins.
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
            return await ctx.warn("There are no **antinuke admins**.")

        # Display list of admins
        return await ctx.paginate(
            discord.Embed(
                title="Antinuke Admins",
                description="\n".join([f"<@{user_id}>" for user_id in admins]),
            )
        )


    @antinuke.command(name="list")
    async def antinuke_list(self, ctx: VitalContext) -> discord.Message:
        """
        View all enabled protection modules and whitelisted members or bots.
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

        # Collect entries for enabled modules and whitelisted users
        entries: List = []

        for module_name, module in {
            "ban": configuration.ban,
            "kick": configuration.kick,
            "role": configuration.role,
            "channel": configuration.channel,
            "emoji": configuration.emoji,
            "webhook": configuration.webhook,
            "botadd": configuration.botadd,
        }.items():
            if module.status:
                entries.append(
                    f"**{module_name}** (do: {module.punishment}, threshold: {module.threshold}, cmd: {'on' if module.command else 'off'})"
                )

        # Add whitelisted users/bots to entries
        for user_id in configuration.whitelist:
            user: discord.Member = self.bot.get_user(user_id)
            entries.append(
                f"**{user or 'Unknown User'}** whitelisted (`{user_id}`) [`{'MEMBER' if not user.bot else 'BOT'}`]"
            )

        if not entries:
            return await ctx.warn("There are no **antinuke modules** enabled.")

        # Return paginated list
        return await ctx.paginate(
            discord.Embed(
                title="Antinuke Modules & Whitelist",
                description="\n".join(entries),
            )
        )