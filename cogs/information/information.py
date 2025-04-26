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

    @command(
        name='emotes'
    )
    async def emotes(self, ctx: VitalContext):
        """
        Get the list of emotes in a server.
        """

        emotes = []

        for emoji in ctx.guild.emojis:
            emotes.append(f"\{emoji}")
        
        await ctx.send("\n".join(emotes))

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

        total_disk = psutil.disk_usage('/').total / (1024 ** 3)
        used_disk = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024 * 1024)
        total_ram = psutil.virtual_memory().total / (1024 ** 3)
        ram_usage = psutil.Process(os.getpid()).memory_info().rss / (1024 ** 3)
        
        embed.add_field(
            name='Usage',
            value=(
            f"{config.Emote.System.network} **Network**: `10GB`\n"
            f"{config.Emote.System.ssd} **Disk**: `{used_disk:.1f}GB / {total_disk:.1f}GB`\n"
            f"{config.Emote.System.ram} **RAM**: `{ram_usage:.1f}GB / {total_ram:.1f}GB`"
            ),
            inline=True
        )

        embed.add_field(
            name='',
            value=(
                f"{config.Emote.System.node} **Shards**: `{self.bot.shard_count:,}`\n"
                f"{config.Emote.System.motherboard} ****: ``"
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