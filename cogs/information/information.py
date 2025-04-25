import discord
import os
import psutil

from discord.ext import commands
from discord.ext.commands import Cog, command, group, hybrid_command, hybrid_group

from library.vital import VitalSuper
from library.utilities.context import VitalContext

from library import config

class Information(Cog, name="Information"):
    def __init__(
        self: "Information",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot

    @hybrid_command(
        name='vitalinfo',
        aliases=['botinfo', 'system']
    )
    async def vitalinfo(self, ctx: VitalContext):
        """
        View information about vital.
        """

        embed = discord.Embed(
            title="Information",
            description="Manage your community with vital.",
            colour=config.Color.default,
            url=config.support_server
        )

        embed.add_field(
            name="Uptime",
            value=f"{self.bot.uptime}",
            inline=False
        )

        total_disk = psutil.disk_usage('/').total / (1024 ** 3)  # Convert to GB
        used_disk = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024 * 1024)  # Convert bytes to GB
        
        embed.add_field(
            name='Usage',
            value=(
            f"**Network**: `10GB`\n"
            f"**Disk**: `{used_disk:.1f}GB / {total_disk:.1f}GB`"
            )
        )

        embed.set_author(
            name=self.bot.user.display_name,
            icon_url=self.bot.user.display_avatar
        )

        embed.set_footer(
            text=f"vital 2025"
        )

        await ctx.send(embed=embed)