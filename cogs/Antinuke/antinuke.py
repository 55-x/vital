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
