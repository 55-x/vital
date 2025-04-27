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

from asyncspotify import ClientCredentialsFlow as SpotifyClientAuthorizationFlow # API connection.
from asyncspotify import AuthorizationCodeFlow as SpotifyAuthorizationFlow # Web BROWSER connection.

class Spotify(Cog, name="Spotify"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.spotify_client = SpotifyClientAuthorizationFlow(
            client_id=config.Authorization.Spotify.client_id,
            client_secret=config.Authorization.Spotify.client_secret
        )

    async def start_client(self):
        """
        Start the spotify API node.
        """

        return
    
    # https://niclashaderer.github.io/AsyncSpotify/public_api/authentification/

        # Make spotify client connection.
        # I'll do this later.
        # Make spotify client connection loop: display total time connected and connected node.
