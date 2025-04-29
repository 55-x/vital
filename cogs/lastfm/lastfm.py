"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import pylast
import asyncio
import discord
import typing
import time

from discord.ext import commands
from discord import Embed, Message, Member, ButtonStyle, Interaction
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType
from discord.utils import format_dt
from discord.ui import Button, View
from typing import Union, Optional

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext


from pylast import LastFMNetwork

class ConfirmLastFMRemovalView(View):
    def __init__(self, ctx, callback):
        super().__init__(timeout=30)
        self.ctx = ctx
        self.callback = callback
        self.message = None

    async def on_timeout(self):
        if self.message:
            await self.message.delete()

    @discord.ui.button(label="Approve", style=ButtonStyle.green)
    async def approve(self, interaction: Interaction, button: Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("You can't interact with this!", ephemeral=True)

        await interaction.response.defer()
        await self.callback(approved=True)
        self.stop()

    @discord.ui.button(label="Decline", style=ButtonStyle.danger)
    async def decline(self, interaction: Interaction, button: Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("You can't interact with this!", ephemeral=True)

        await interaction.response.defer()
        await self.callback(approved=False)
        self.stop()

class LastFM(Cog, name="LastFM"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.network = LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )

    async def get_lastfm_user(self, user: discord.User | discord.Member = None, all_data: bool = False):
        """
        Get a user's last.fm profile.

        data:
            data["username"] - Get the username of the user.
            data["icon"] - Get the profile image of the user.
            data["registered"] - Get the registered time of the user.
            data["nowplaying"] - Get the now playing.
            data["nowplaying_url"] - Get the now playing URL.
            data["nowplaying_artist] - Get the now playing artist.
            data["nowplaying_cover"] - Get the now playing track cover.
            data["nowplaying_album"] - Get the now playing album.
            data["nowplaying_artist_url"] - Get the now playing artist's url.
            data["scrobbles"] - Get the total profile plays.
            data["playcount"] - Get the now playing track play count.
        """

        if not user:
            return "Please **provide** a user."

        fetch_user = await self.bot.db.fetchval(
            """
            SELECT username FROM lastfm
            WHERE user_id = $1
            """,
            user.id
        )
        if all_data:
            x = self.network.get_user(fetch_user)
            if not x:
                return f"**{user.name}** isn't connected to last.fm!"
            else:
                return x
            
        x = self.network.get_user(fetch_user)
        if not x:
            return f"**{user.name}** isn't connected to last.fm!"
            
        if x.get_now_playing():
        
            username = x.name
            profile_icon = x.get_image(3) # Extra Large (Higher Quality)
            registered = x.get_registered()
            playcount = x.get_now_playing().get_userplaycount()
            scrobbles = x.get_playcount()
            nowplaying_album = x.get_now_playing().get_album()
            nowplaying_cover = x.get_now_playing().get_cover_image(3) # Extra Large (Higher Quality)
            nowplaying = x.get_now_playing().get_name()
            nowplaying_url = x.get_now_playing().get_url()
            nowplaying_artist = x.get_now_playing().get_artist()
            nowplaying_artist_url = x.get_now_playing().get_artist().get_url()

            data = {
                "username": username,
                "icon": profile_icon,
                "registered": registered,
                "nowplaying": nowplaying,
                "nowplaying_url": nowplaying_url,
                "nowplaying_artist": nowplaying_artist,
                "nowplaying_cover": nowplaying_cover,
                "nowplaying_album": nowplaying_album,
                "nowplaying_artist_url": nowplaying_artist_url,
                "scrobbles": scrobbles,
                "playcount": playcount
            }

            return data
        else:
            return None



    @group(
        name='lastfm',
        usage="<subcommand> (args)",
        example="login",
        aliases=[
            "fm",
            "lfm"
        ],
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def lastfm(self, ctx: VitalContext, user: discord.User | discord.Member = None):
        """
        View your Last.fm statistics.
        """

        if not user:
            return await ctx.send_help()
        
        # Display currently playing.
        
    @lastfm.command(
        name="login",
        usage="login",
        example="login",
        aliases=["connect", "signin"]
    )
    @cooldown(1, 30, BucketType.user)
    async def lastfm_login(self, ctx: VitalContext):
        """
        Login and authenticate the bot to use your Last.fm account
        """
        await ctx.message.add_reaction("📩")

        network = pylast.LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )
        skg = pylast.SessionKeyGenerator(network)

        auth_url = skg.get_web_auth_url()
        try:
            await ctx.author.send(
                embed=Embed(
                    title="Connect your Last.FM account",
                    description=(
                        f"Authorize **{self.bot.user.name}** to use your Last.fm account [here]({auth_url}). Your library's data will be indexed to power whoknows commands and others.\n\n"
                        f"If you want to remove your account, run `lastfm logout` and visit your [Last.fm settings](https://last.fm/settings/applications)."
                    ),
                    colour=0xD51007,
                ).set_author(
                    name=ctx.author.name,
                    icon_url=ctx.author.display_avatar
                ).set_footer(
                    icon_url="https://cdn.discordapp.com/emojis/1362874894223806667.png",
                    text="Reconnecting your account will not fix sync issues"
                )
            )
        except discord.Forbidden:
            return await ctx.warn("Please enable direct messages to use this command.")

        message = await ctx.author.send(embed=Embed(
            colour=0xD51007,
            description=f"{config.Emote.loading} Waiting for Last.fm authorization..."
        ))

        for _ in range(45):
            try:
                key = skg.get_web_auth_session_key_username(auth_url)
                if key:
                    break
            except pylast.WSError:
                await asyncio.sleep(2)

        if not key:
            await ctx.warn("You didn’t authorize in time. Please try `,lastfm login` again.")
            return

        # Store in DB
        await self.bot.db.execute(
            """
            INSERT INTO lastfm (user_id, username, session_key)
            VALUES ($1, $2, $3)
            """,
            ctx.author.id,
            key[1],
            key[0]
        )

        await asyncio.sleep(2)
        await message.edit(
            embed=Embed(
                colour=0xD51007,
                description=f"{config.Emote.Music.lastfm} {ctx.author.mention}: Your **Last.fm** username has been set to [`{key[1]}`](https://www.last.fm/user/{key[1]})"
            )
        )
    
    @lastfm.command(
        name="logout",
        aliases=["reset", "disconnect", "signout"]
    )
    @cooldown(1, 30, BucketType.user)
    async def lastfm_logout(self, ctx: VitalContext):
        """
        Remove your Last.fm account with weed's internal system
        """

        check = await self.bot.db.fetchrow(
            """SELECT * FROM lastfm WHERE user_id = $1""",
            ctx.author.id
        )
        if not check:
            return await ctx.deny("You aren't connected to Last.fm.")

        embed = Embed(
            colour=config.Color.warn,
            description=(
                f"{config.Emote.warn} {ctx.author.mention}: Are you sure that you would like to remove your **Last.FM** account?\n"
                f"Crowns that you have in other servers will be **removed** and **not restored**!"
            )
        )

        async def handle_response(approved: bool):
            if approved:
                await self.bot.db.execute(
                    """DELETE FROM lastfm WHERE user_id = $1""", ctx.author.id
                )
                await view.message.edit(
                    view=None,
                    embed=Embed(
                        colour=config.Color.approve,
                        description=(
                            f"{config.Emote.approve} {ctx.author.mention}: Your account has been removed. Unauthorize [{self.bot.user.name}](https://www.last.fm/settings/applications) here."
                        )
                    )
                )
            else:
                await view.message.edit(
                    content="You can always change your mind later.",
                    embed=None,
                    view=None
                )
                await asyncio.sleep(5)
                await ctx.message.delete()
                return await view.message.delete()

        view = ConfirmLastFMRemovalView(ctx, handle_response)
        view.message = await ctx.send(embed=embed, view=view)

    @lastfm.command(
        name="nowplaying",
        usage="(user)",
        example="@network",
        aliases=["np", "playing"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def lastfm_nowplaying(self, ctx: VitalContext, user: discord.Member | discord.User = None):
        """
        View a user's or your currently playing track.
        """

        if not user:
            user = ctx.author
            message_type = "your"
        else:
            message_type = f"{user.name}'s"
            
        message = await ctx.send(
            embed=Embed(
                colour=config.Color.default,
                description=f"{config.Emote.loading} {ctx.author.mention}: Loading {message_type} currently playing track..."
            ).set_footer(
                text="Estimated time: 2 seconds"
            )
        )

        x = await self.get_lastfm_user(user)
        if not x:

            if user == ctx.author:
                user_type = "You aren't" 
            else:
                user_type = f"{user.mention} isn't"
            return await message.edit(
                embed=Embed(
                    color=config.Color.warn,
                    description=f"{config.Emote.warn} {ctx.author.mention}: {user_type} currently playing anything."
                )
            )
        
        username = x["username"]
        icon = x["icon"]
        track = x["nowplaying"] # Gets the now playing track name.
        track_cover = x["nowplaying_cover"]
        artist = x["nowplaying_artist"]
        album = x["nowplaying_album"]
        url = x["nowplaying_url"]
        artist_url = x["nowplaying_artist_url"]
        playcount = x["playcount"]
        
        scrobbles = x["scrobbles"]


        embed = discord.Embed(
            colour=await ctx.dominant(ctx, image=track_cover)
        )

        embed.add_field(
            name="Track",
            value=f"[{track}]({url})",
            inline=True
        )

        embed.add_field(
            name="Artist",
            value=f"[{artist}]({artist_url})",
            inline=True
        )

        embed.set_footer(
            text=f"Playcount: {playcount} ∙ Total Scrobbles: {scrobbles} ∙ Album: {album}"
        )

        embed.set_author(
            name=f"Last.fm: {username}",
            icon_url=icon
        )

        embed.set_thumbnail(
            url=track_cover
        )

        embed.description = None

        e = await message.edit(embed=embed)

        await e.add_reaction("👍")
        await e.add_reaction("👎")

        
    @lastfm.command(
        name='test'
    )
    @cooldown(1, 2.5, BucketType.user)
    async def lastfm_test(self, ctx: VitalContext):
        """
        Test the lastfm data.
        """

        user = await self.get_lastfm_user(ctx.author)
        await ctx.send(user)