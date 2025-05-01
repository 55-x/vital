from typing import Literal

from discord.ext.commands import Flag, Range

from library.utilities.convertors import Status
from library.flags import VitalFlags


class Parameters(VitalFlags):
    punishment: Literal["ban", "kick", "stripstaff"] = Flag(
        aliases=["action", "do"],
        default="kick",
    )
    threshold: Range[int, 1, 6] = 3
    command: Status = False