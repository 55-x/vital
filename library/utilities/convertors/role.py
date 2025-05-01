from discord import Role
from discord.ext.commands import RoleConverter

from library.utilities.context import VitalContext


class Role(RoleConverter):
    async def convert(self, ctx: VitalContext, argument: str) -> Role:
        return await super().convert(ctx, argument)