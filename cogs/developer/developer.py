"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import discord
import sys
import os


from discord.ext.commands import command, Cog, CommandError, group
from discord.utils import format_dt

from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library import config


class Developer(Cog, name="Developer"):
    def __init__(self: "Developer", bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot

    async def cog_check(self, ctx: VitalContext) -> bool:
        """Only allow the bot owner to use these commands."""
        return await self.bot.is_owner(ctx.author)
    
    @group(
        name="git",
        usage="<subcommand> (args)",
        example="commit",
        aliases=["github"]
    )
    async def git(self, ctx: VitalContext):
        """
        Display the git information.
        """

        return await ctx.send("https://github.com/440c/vital")
    
    

    @command(
        name="traceback",
        aliases=["trace", "tb"],
        help="Fetch and display a traceback error report by error code or the most recent one."
    )
    async def traceback(self, ctx: VitalContext, error_code: str = None) -> discord.Message:
        """Show traceback information for errors based on an optional error code."""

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
                    f"No error found matching code `{error_code}`."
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
        help="Delete a number of messages in the current channel authored by you."
    )
    async def me(self, ctx: VitalContext, amount: int = 100) -> None:
        """Delete a specific number of your messages in the channel."""
        
        await ctx.message.delete()
        await ctx.channel.purge(limit=amount, check=lambda m: m.author == ctx.author)

    @command(
        name="reload",
        aliases=["rl"],
        help="Reload a specified cog, or use '~' to indicate that all cogs should be reloaded using jishaku."
    )
    async def reload(self, ctx: VitalContext, cog: str) -> None:
        """Reload a specified cog."""
        
        await ctx.message.delete()

        if cog == "~":
            return await ctx.deny(
                "Please use jishaku to reload all cogs."
            )
        
        try:
            await self.bot.reload_extension(f"cogs.{cog.lower()}")
            await ctx.send(
                embed=discord.Embed(
                    colour=config.Color.approve,
                    description=f"Successfully reloaded: `vital/cogs.{cog.lower()}`."
                ),
                delete_after=5
            )
            print(f"[INFO] 🔄️ - Reloaded cogs.{cog.lower()}.")
        except CommandError as e:
            await ctx.warn(
                f"Failed to reload `vital/cogs.{cog.lower()}`: {str(e)}", delete_after=5
            )
            print(f"[WARN] ⚠️ - Failed to reload cogs.{cog.lower()}")