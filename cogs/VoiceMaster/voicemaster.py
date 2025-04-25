import discord

from discord.ext import commands
from discord.ext.commands import Cog

from library.vital import VitalSuper

class VoiceMaster(Cog, name="VoiceMaster"):
    def __init__(
        self: "VoiceMaster",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot
