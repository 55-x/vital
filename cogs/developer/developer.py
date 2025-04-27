"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord

from discord.ext import commands
from discord.ext.commands import command, group, CommandError
from discord.ext.commands import Cog
from discord.utils import format_dt

from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library import config

class Developer(Cog, name="Developer"):
    def __init__(
        self: "Developer",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot

    async def cog_check(self, ctx: VitalContext) -> bool:
        return await self.bot.is_owner(ctx.author)

    @command(
        name="traceback",
        aliases=["trace", "tb"],
    )
    async def traceback(self, ctx: VitalContext, error_code: str = None) -> discord.Message:

        if not error_code:
            error = await self.bot.db.fetchrow(
                "SELECT * FROM traceback ORDER BY id DESC LIMIT 1"
            )
        else:
            error = await self.bot.db.fetchrow(
                "SELECT * FROM traceback WHERE lower(error_code) = $1",
                error_code.lower(),
            )
            if not error:
                return await ctx.warn(
                    "No **error code** was found matching the argument provided"
                )

        embed = discord.Embed(
            title=f"Error #{error['id']} - {error['command']}",
            description=(
                f"**User:** {self.bot.get_user(error['user_id']) or 'Unknown User'} (`{error['user_id']}`)\n"
                f"**Guild:** {self.bot.get_guild(error['guild_id']) or 'Unknown Server'} (`{error['guild_id']}`)\n"
                f"**Channel:** {self.bot.get_channel(error['channel_id']) or 'Unknown Channel'} (`{error['channel_id']}`)\n"
                f"**Timestamp:** {format_dt(error['date'])}\n"
                f"**Error:** `{error['error_code']}`\n"
                f"```\n{error['error_message']}```"
            ),
        )

        return await ctx.send(embed=embed)

    @command(
        name="me",
        aliases=["m"],
    )
    async def me(self, ctx: VitalContext, amount: int = 100) -> None:

        await ctx.message.delete()
        await ctx.channel.purge(limit=amount, check=lambda m: m.author == ctx.author)

    @command(
        name="reload",
        aliases=["rl"],
    )
    async def reload(self, ctx: VitalContext, cog: str) -> None:

        await ctx.message.delete()

        if cog == "~":
            return await ctx.deny("Please reload the cogs using jishaku for reloading all.")
        
        try:
            await self.bot.reload_extension(f"cogs.{cog.lower()}")
            await ctx.send(embed=discord.Embed(
                colour=config.Color.approve,
                description=f"Reloaded: `vital/cogs.{cog.lower()}`."
            ), delete_after=5)
            print(f"[INFO] 🔄️ - Reloaded cogs.{cog.lower()}.")
        except CommandError as e:
            await ctx.warn(f"Failed to reload `vital/cogs.{cog.lower()}`.", delete_after=5)
            print(f"[WARN] ⚠️ - Failed to reload cogs.{cog.lower()}")