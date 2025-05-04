import discord


from discord.ext.commands import Cog, group, command, cooldown, BucketType, Greedy, has_permissions


from library.vital import VitalSuper
from library import config


class Antiraid(Cog, name="Antiraid"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot


        """
        Create antiraid commands here ozu.
        """