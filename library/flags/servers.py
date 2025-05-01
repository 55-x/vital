from discord.ext.commands import Flag

from library.flags import VitalFlags


class Parameters(VitalFlags):
    self_destruct: int = Flag(
        aliases=["delete_after"],
        default=None,
    )