from discord import Member, User
from discord.ext.commands import MemberConverter, UserConverter

from library.utilities.context import VitalContext


class User(UserConverter):
    async def convert(self, ctx: VitalContext, argument: str) -> User:
        return await super().convert(ctx, argument)


class Member(MemberConverter):
    async def convert(self, ctx: VitalContext, argument: str) -> Member:
        return await super().convert(ctx, argument)