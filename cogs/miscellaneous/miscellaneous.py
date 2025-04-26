import discord
import os
import psutil
import asyncio

from discord.ext import commands
from discord.ext.commands import Cog, command, group, hybrid_command, hybrid_group, cooldown, BucketType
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