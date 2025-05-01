from discord.ext.commands import FlagConverter


class VitalFlags(
    FlagConverter,
    case_insensitive=True,
    prefix="--",
    delimiter=" ",
):
    pass