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

from functools import lru_cache

from discord.ext import commands
from discord import Embed, Message, Member, ButtonStyle, Interaction
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType, CheckFailure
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
        self.network = pylast.LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )

    @lru_cache(maxsize=128)
    def _cached_lastfm_fetch(self, username: str, include_track: bool, ttl: int = 30) -> typing.Dict[str, typing.Any]:
        """
        The real, blocking work. Runs inside a thread.
        Because of @lru_cache it is automatically cached.
        ttl is only here to let different calls after X seconds bypass the cache;
        we include it into the key so the cache entry expires naturally.
        """

        user = self.network.get_user(username)
        if user is None:
            raise ValueError("user not linked")

        result: typing.Dict[str, typing.Any] = {
            "username": user.name,
            "icon": user.get_image(3),  # Extra Large (Higher Quality)
            "registered": user.get_registered(),
            "scrobbles": user.get_playcount(),
        }

        if include_track:
            np_track = user.get_now_playing()
            if not np_track:
                #return CheckFailure(f"**{user.name}** isn't playing anything.") #Original problematic line
                result["nowplaying"] = None # Handle the case where user is not playing anything.  Modify according to what your `get_lastfm_user` function expects.
                result["nowplaying_url"] = None
                result["nowplaying_artist"] = None
                result["nowplaying_artist_url"] = None
                result["nowplaying_album"] = None
                result["nowplaying_cover"] = None
                result["playcount"] = None
            else:
                result.update({
                    "nowplaying": np_track.get_name(),
                    "nowplaying_url": np_track.get_url(),
                    "nowplaying_artist": np_track.get_artist().get_name(),
                    "nowplaying_artist_url": np_track.get_artist().get_url(),
                    "nowplaying_album": np_track.get_album().get_name() if np_track.get_album() else None,
                    "nowplaying_cover": np_track.get_cover_image(3),  # Extra Large
                    "playcount": np_track.get_userplaycount(),
                })

        result["_fetched_at"] = int(time.time())
        return result

    async def get_lastfm_user(
            self,
            user: discord.User | discord.Member | None = None,
            all_data: bool = False
        ) -> Optional[dict]:

        if user is None:
            return "Please **provide** a user."

        username = await self.bot.db.fetchval(
            "SELECT username FROM lastfm WHERE user_id = $1",
            user.id,
        )
        if not username:
            raise CheckFailure(f"**{user.name}** isn't connected to Last.fm!")

        try:
            data = await asyncio.to_thread(
                self._cached_lastfm_fetch,
                username,
                include_track=not all_data,
                ttl=int(asyncio.get_event_loop().time() // 30),
            )
        except ValueError:
            return f"**{user.name}** isn't connected to Last.fm!"

        if all_data:
            return data

        if not data.get("nowplaying"):
            return None

        return data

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
                    embed=discord.Embed(
                        description=f"{config.Emote.Music.lastfm} {ctx.author.mention}: Remember to unauthorize [{self.bot.user.name}](https://www.last.fm/settings/applications) here."
                    ),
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
            
        start_time = time.time()

        username = await self.bot.db.fetchval(
            "SELECT username FROM lastfm WHERE user_id = $1",
            user.id,
        )
        if not username:
            raise CheckFailure(f"**{user.display_name}** isn't connected to Last.fm!")
        
        message = await ctx.send(
            embed=Embed(
                colour=config.Color.default,
                description=f"{config.Emote.loading} {ctx.author.mention}: Loading {message_type} currently playing track..."
            ).set_footer(
                text="Estimated time: 3-4 seconds due to API latency."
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

        if not track:
            return await ctx.deny(f"{username} isn't playing anything.")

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

        load_time = time.time() - start_time
        load_time_str = f"{load_time:.2f} seconds"

        embed.set_footer(
            text=f"Playcount: {playcount} ∙ Total Scrobbles: {scrobbles} ∙ Album: {album} ∙ Loaded in {load_time_str}"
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

        await asyncio.sleep(2.5)

        embed.set_footer(
            text=f"Playcount: {playcount} ∙ Total Scrobbles: {scrobbles} ∙ Album: {album}"
        )

        await message.edit(embed=embed)

        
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