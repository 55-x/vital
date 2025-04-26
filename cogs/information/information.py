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

from discord.ext import commands
from discord.ext.commands import Cog, command, group, hybrid_command, hybrid_group, cooldown, BucketType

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
        name="avatar",
        usage="<member>",
        example="@network",
        aliases=[
            "av",
            "avi",
            "pfp",
        ],
        information={
            "note": "User ID available"
        },
    )
    @cooldown(1, 2.5, BucketType.user)
    async def avatar(self, ctx: VitalContext, member: discord.Member = None) -> discord.Message:
        """
        View the avatar of a member or yourself.
        """

        member = member or ctx.author
        
        return await ctx.send(
            embed=discord.Embed(
                url=member.avatar or member.default_avatar,
                title=f"{member.name}'s avatar",
            ).set_image(
                url=member.avatar or member.default_avatar
            )
        )
    
    @command(
        name="serveravatar",
        usage="<member>",
        example="@ozu",
        aliases=[
            "sav",
            "savi",
            "spfp",
            "serverav",
            "gav",
            "guildav",
        ],
        information={"note": "User ID available"},
    )
    @cooldown(1, 2.5, BucketType.user)
    async def serveravatar(self, ctx: VitalContext, *, member: discord.Member = None) -> discord.Message:
        """
        Get the server avatar of a member or yourself.
        """

        member = member or ctx.author
        if not member.guild_avatar:
            return await ctx.warn(
                "You don't have a **server avatar** set!"
                if member == ctx.author
                else f"**{member}** doesn't have a **server avatar** set!"
            )

        return await ctx.send(
            embed=discord.Embed(
                url=member.guild_avatar,
                title=f"{member.name}'s server avatar",
            ).set_image(url=member.guild_avatar)
        )
    
    @command(
        name="banner",
        usage="<member/user>",
        example="@network",
        aliases=[
            "bnr"
        ],
        information={
            "note": "User ID available"
        },
    )
    @cooldown(1, 2.5, BucketType.user)
    async def banner(self, ctx: VitalContext, user: discord.Member | discord.User = None) -> discord.Message:
        """
        View the banner of a member or yourself.
        """

        user = user or ctx.author
        user = await self.bot.fetch_user(user.id)
        if not user: # This is for debugging purposes.
            return await ctx.warn(
                f"Unable to find the user: `{user}`"
            )
        else:
            if not user.banner:
                return await ctx.warn(
                    "You don't have a **banner** set!"
                    if user == ctx.author
                    else f"**{user.name}** doesn't have a **banner** set!"
                )
            
        await ctx.send(
            embed=discord.Embed(
                title=f"{user.name}'s banner",
                url=user.banner.url
            ).set_image(
                url=user.banner.url
            )
        )

    @command(
        name='membercount',
        aliases=['mc'],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def membercount(self, ctx: VitalContext):
        """
        View the member count of the server
        """

        bots = sum(1 for member in ctx.guild.members if member.bot)
        humans = sum(1 for member in ctx.guild.members if not member.bot)

        embed = discord.Embed(
            color=config.Color.default,
        ).add_field(
            name="Users",
            value=f"{len(ctx.guild.members):,}",
            inline=True
        ).add_field(
            name="Humans",
            value=f"{humans:,}",
            inline=True
        ).add_field(
            name="Bots",
            value=f"{bots:,}",
            inline=True
        ).set_author(
            name=f"{ctx.guild.name}'s statistics",
            icon_url=ctx.guild.icon
        )

        await ctx.send(embed=embed)