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
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType
from discord.utils import format_dt
from typing import Union, Optional

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext

class Spotify(Cog, name="Spotify"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot