"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord

from discord.ext import commands
from discord.ext.commands import Cog

from library.vital import VitalSuper

class AntiNuke(Cog, name="AntiNuke"):
    def __init__(
        self: "AntiNuke",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot
