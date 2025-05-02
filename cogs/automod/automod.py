import discord


from discord.ext.commands import Cog


from library.vital import VitalSuper
from library import config







class Automod(Cog, name="Automod"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot