import discord


from discord.ext.commands import Cog


from library.vital import VitalSuper
from library import config







class Antiraid(Cog, name="Antiraid"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot