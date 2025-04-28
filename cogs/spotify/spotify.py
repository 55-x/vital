"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import asyncspotify
import asyncio
import discord
import typing

from discord.ext import commands
from discord import Embed, Message, Member
from discord.ext.tasks import loop
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType
from discord.utils import format_dt
from typing import Union, Optional

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext

from asyncspotify import Client as SpotifyClient
from asyncspotify import ClientCredentialsFlow as SpotifyClientCredentialsFlow

class Spotify(Cog, name="Spotify"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.spotify_client = SpotifyClient(
            SpotifyClientCredentialsFlow(
                client_id=config.Authorization.Spotify.client_id,
                client_secret=config.Authorization.Spotify.client_secret
            )
        )
        self.bot.loop.create_task(self.spotify_client.authorize())

    @group(
        name="spotify",
        usage="<query>",
        example="Caroline - Sombr",
        aliases=["sptrack", "sp"],
        invoke_without_command=True
    )
    async def spotify(self, ctx: VitalContext, *, query: str):
        """Search for a song on Spotify"""

        results = await self.spotify_client.search_tracks(
            q=query,
            limit=1,
        )
        if not results:
            return await ctx.warn(f"Couldn't find any results for **{query}**")

        await ctx.reply(results[0].link)

    @spotify.command(
        name='album',
        usage="<query>",
        example="Views - Drake"
    )
    async def spotify_album(self, ctx: VitalContext, query: str):
        """Search for a album on Spotify"""

        results = await self.spotify_client.search_albums(
            q=query,
            limit=1,
        )
        if not results:
            return await ctx.warn(f"Couldn't find any results for **{query}**")

        await ctx.reply(results[0].link)

    @spotify.command(
        name='artist',
        usage="<query>",
        example="Drake"
    )
    async def spotify_artist(self, ctx: VitalContext, query: str):
        """Search for a artist on Spotify"""

        results = await self.spotify_client.search_artists(
            q=query,
            limit=1,
        )
        if not results:
            return await ctx.warn(f"Couldn't find any results for **{query}**")

        await ctx.reply(results[0].link)