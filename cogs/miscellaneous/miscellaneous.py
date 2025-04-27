"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
import os
import psutil
import asyncio

from discord.ext import commands
from discord.ext.commands import Cog, command, group, hybrid_command, hybrid_group, cooldown, BucketType, has_permissions
from time import time



from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools import human_timedelta, shorten

from library import config

class Miscellaneous(Cog, name="Miscellaneous"):
    def __init__(
        self: "Miscellaneous",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot

    @Cog.listener("on_message")
    async def check_afk(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        
        author_afk_since = await self.bot.db.fetchval(
            """
            DELETE FROM afk
            WHERE user_id = $1
            RETURNING date
            """,
            message.author.id,
        )

        if author_afk_since:
            await message.channel.send(
                embed=discord.Embed(
                    description=f"👋 Welcome back, {message.author.mention}! You were away for **{human_timedelta(author_afk_since, suffix=False)}**."
                )
            )

        ctx = await self.bot.get_context(message)
        if ctx and ctx.command:
            return

        if len(message.mentions) == 1 and (user := message.mentions[0]):
            user_afk = await self.bot.db.fetchrow(
                "SELECT status, date FROM afk WHERE user_id = $1", user.id
            )
            if user_afk:
                await message.channel.send(
                    embed=discord.Embed(
                        description=f"{user.mention} is AFK: **{user_afk['status']}** – {human_timedelta(user_afk['date'], suffix=False)}"
                    )
                )

        await self.bot.process_commands(message)

    @hybrid_command(
        name="help",
        usage="<command>",
        example="lastfm",
        aliases=["commands", "h"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def help(self, ctx: VitalContext, *, command: str = None) -> discord.Message:
        """
        View command information
        """

        if not command:
            embeds = []
            for command in self.bot.commands:
                if command.hidden:
                    continue

                embed = discord.Embed(
                    color=0x000000,
                    title=("Group Command: " if isinstance(command, commands.Group) else "Command: ") + command.qualified_name,
                    description=command.help or "No description provided.",
                )

                embed.add_field(
                    name="Aliases",
                    value=", ".join(command.aliases) if command.aliases else "N/A",
                    inline=True,
                )
                embed.add_field(
                    name="Parameters",
                    value=", ".join(command.clean_params) if command.clean_params else "N/A",
                    inline=True,
                )

                information = {}
                if cooldown := command.cooldown:
                    information["cooldown"] = f"{int(cooldown.per)} seconds"

                if command.qualified_name.startswith("antinuke"):
                    information["permissions"] = "Server Owner"

                embed.add_field(
                    name="Information",
                    value="\n".join(
                        [getattr(config.Emote, key) + " " + value for key, value in information.items()]
                    ) if information else "N/A",
                    inline=True,
                )

                embed.add_field(
                    name="Usage",
                    value=(
                        f"```\nSyntax: {ctx.prefix}{command.qualified_name} {command.usage or ''}"
                        + (
                            f"\nExample: {ctx.prefix}{command.qualified_name} {command.example}"
                            if command.example else ""
                        )
                        + "```"
                    ),
                    inline=False,
                )

                embed.set_footer(
                    text="Module: " + command.cog_name.lower() if command.cog_name else "N/A",
                )

                embeds.append(embed)

            return await ctx.paginate(embeds)

        command_obj: commands.Command | commands.Group = self.bot.get_command(command) or self.bot.get_command(command)
        if not command_obj:
            return await ctx.warn(f"Command `{command}` does not exist")

        embeds = list()
        for command in [command_obj] + (
            list()
            if not isinstance(command_obj, commands.Group)
            else list(command_obj.walk_commands())
        ):
            embed = discord.Embed(
                title=(
                    ("Group Command: " if isinstance(command, commands.Group) else "Command: ")
                    + command.qualified_name
                ),
                description=command.help,
            )

            embed.add_field(
                name="Aliases",
                value=(", ".join(command.aliases) if command.aliases else "N/A"),
                inline=True,
            )
            embed.add_field(
                name="Parameters",
                value=(
                    ", ".join(command.clean_params) if command.clean_params else "N/A"
                ),
                inline=True,
            )

            information = {}
            if cooldown := command.cooldown:
                information["cooldown"] = f"{int(cooldown.per)} seconds"

            if command.qualified_name.startswith("antinuke"):
                information["permissions"] = "Server Owner"

            embed.add_field(
                name="Information",
                value=(
                    "\n".join(
                        [
                            getattr(config.Emote, key) + " " + value
                            for key, value in information.items()
                        ]
                    )
                    if information
                    else "N/A"
                ),
                inline=True,
            )

            embed.add_field(
                name="Usage",
                value=(
                    f"```\nSyntax: {ctx.prefix}{command.qualified_name} {command.usage or ''}"
                    + (
                        f"\nExample: {ctx.prefix}{command.qualified_name} {command.example}"
                        if command.example else ""
                    )
                    + "```"
                ),
                inline=False,
            )
            embed.set_footer(
                text=(
                    "Module: " + command.cog_name.lower() if command.cog_name else "N/A"
                ),
            )

            embeds.append(embed)

        await ctx.paginate(embeds)

    @command(
        name="afk",
        usage="<status>",
        example="sleeping...(slart)",
    )
    @cooldown(1, 2.5, BucketType.user)
    async def afk(self, ctx: VitalContext, *, status: str = "AFK") -> discord.Message:
        """
        Set an AFK status for when you are mentioned.
        """

        status = shorten(status, 100)
        await self.bot.db.execute(
            """
            INSERT INTO afk (
                user_id,
                status
            ) VALUES ($1, $2)
            ON CONFLICT (user_id)
            DO NOTHING;
            """,
            ctx.author.id,
            status,
        )

        await ctx.approve(f"You're now AFK with the status: **{status}**")

    @command(
        name="ping",
        aliases=[
            'latency',
            'rtt'
        ]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def ping(self, ctx: VitalContext) -> discord.Message:
        """
        View vital's network latency.
        """

        start = time()
        message = await ctx.send(
            embed=discord.Embed(
                description=f"{config.Emote.System.network} Pinging **Vital's** network node..."
            )
        )
        finished = time() - start

        return await message.edit(
            embed=discord.Embed(
                description=f"{config.Emote.System.network} **Vital's** latency: `{int(self.bot.latency * 1000)}ms` (edit: `{finished:.2f}ms`)"
            )
        )
    
    @command(
        name="uptime",
        aliases=["onlinefor"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def uptime(self, ctx: VitalContext) -> discord.Message:
        """
        View vital's uptime.
        """

        return await ctx.send(
            embed=discord.Embed(
                description=(
                    f"⏰ **vital** has been up for: **{human_timedelta(self.bot.uptime, suffix=False)}**"
                )
            )
        )
    
    @group(
        name="prefix",
        invoke_without_command=True,
    )
    async def prefix(self, ctx: VitalContext) -> discord.Message:
        """
        View guild prefix
        """

        permissions = ctx.author.guild_permissions
        if not permissions.manage_guild:
            return await ctx.warn("You don't have the permission: `manage_guild`.")

        prefix = (
            await self.bot.db.fetchval(
                """
            SELECT prefix FROM config
            WHERE guild_id = $1
            """,
                ctx.guild.id,
            )
            or config.prefix
        )
        if prefix == "disabled":
            return await ctx.warn(
                f"Your guild doesn't have a **prefix set!** Set it using `@{self.bot.user} prefix add (prefix)`"
            )

        return await ctx.neutral(f"Guild Prefix: `{prefix}`")

    @prefix.command(
        name="remove",
        aliases=[
            "delete",
            "del",
            "clear",
        ],
    )
    @commands.has_permissions(manage_guild=True)
    async def prefix_remove(self, ctx: VitalContext) -> discord.Message:
        """
        Remove command prefix for guild
        """

        await self.bot.db.execute(
            """
            UPDATE config SET
                prefix = $2
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            "disabled",
        )

        return await ctx.approve(
            f"Your guild's prefix has been **removed**. You can set a **new prefix** using `@{self.bot.user} prefix add (prefix)`"
        )

    @prefix.command(
        name="set",
        usage="(prefix)",
        example="!",
        aliases=["add"],
    )
    @has_permissions(manage_guild=True)
    async def prefix_set(self, ctx: VitalContext, prefix: str) -> discord.Message:
        """
        Set command prefix for guild
        """

        if len(prefix) > 10:
            return await ctx.warn(
                "Your **prefix** cannot be longer than **10 characters**!"
            )

        await self.bot.db.execute(
            """
            INSERT INTO config (
                guild_id,
                prefix
            ) VALUES ($1, $2)
            ON CONFLICT (guild_id)
            DO UPDATE SET
                prefix = EXCLUDED.prefix;
            """,
            ctx.guild.id,
            prefix.lower(),
        )

        return await ctx.approve(
            f"{'Set' if prefix == config.prefix else 'Replaced'} your current guild's prefix to `{prefix.lower()}`"
        )

    @group(
        name="crypto",
        usage="<subcommand> (args)",
        example="price eth"
    )
    async def crypto(self, ctx: VitalContext):
        """
        View the current price of a crypto currency.
        """

        return await ctx.send_help()
    
    @crypto.command(
        name="price",
        usage="(type)",
        example="eth",
        aliases=["currentprice"]
    )
    async def crypto_price(self, ctx: VitalContext, type: str = None):
        """
        View the current price of any crypto currency.
        """

        if not type:
            return await ctx.send_help()
        
        # https://coinmarketcap.com/api/documentation/v1/#operation/getV2CryptocurrencyInfo


    @crypto.command(
        name="listings",
        aliases=['latest']
    )
    async def crypto_listings(self, ctx: VitalContext):
        """
        View the current crypto listings.
        """

        return 
    
        # https://coinmarketcap.com/api/documentation/v1/#operation/getV1CryptocurrencyListingsLatest