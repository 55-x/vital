"""
Vital © 2025–present 440c
"""

import asyncio
import discord
import typing

from discord.ext.commands import Cog, command, group, hybrid_command, Greedy

from library.vital import VitalSuper

class BumpReminder(Cog, name="BumpReminder"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot