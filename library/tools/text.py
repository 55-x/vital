"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from typing import Any, List, Optional, Sequence, Union

from discord import Color
from discord.ext.commands import (
    BadArgument,
    CommandError,
    Context,
    Converter,
    MemberConverter,
    RoleConverter,
)

from library.tools.variables import colours, BITRATE, DISCORD_FILE, PERCENTAGE, IMAGE_URL, regions


__all__ = (
    "Percentage",
    "Position",
    "Bitrate",
    "Region",
    "plural",
    "human_join",
    "shorten",
    "hidden",
    "get_hex_color",
    "ColorConverter",
)


class Percentage(Converter):
    """Converts a percentage string or integer into an int between 0 and 100."""

    async def convert(self, ctx: Context, argument: str) -> int:
        if argument.isdigit():
            percent = int(argument)
        elif match := PERCENTAGE.match(argument):
            percent = int(match.group(1))
        else:
            percent = 0

        if not (0 <= percent <= 100):
            raise CommandError("Please **specify** a valid percentage between 0 and 100.")

        return percent


class Position(Converter):
    """Converts a time string into milliseconds."""

    async def convert(self, ctx: Context, argument: str) -> int:
        argument = argument.lower()
        player = ctx.voice_client
        ms = 0

        if ctx.invoked_with == "ff" and not argument.startswith("+"):
            argument = f"+{argument}"
        elif ctx.invoked_with == "rw" and not argument.startswith("-"):
            argument = f"-{argument}"

        if match := self.HH_MM_SS.fullmatch(argument):
            ms += (
                int(match.group("h")) * 3600000 +
                int(match.group("m")) * 60000 +
                int(match.group("s")) * 1000
            )

        elif match := self.MM_SS.fullmatch(argument):
            ms += int(match.group("m")) * 60000 + int(match.group("s")) * 1000

        elif (match := self.OFFSET.fullmatch(argument)) and player:
            ms += player.position + int(match.group("s")) * 1000

        elif match := self.HUMAN.fullmatch(argument):
            m, s = match.group("m"), match.group("s")
            if m and s and argument.endswith("m"):
                raise CommandError(f"Position `{argument}` is not valid.")
            if m:
                ms += int(m) * 60000
            elif s:
                ms += int(s) * (60000 if argument.endswith("m") else 1000)
        else:
            raise CommandError(f"Position `{argument}` is not valid.")

        return ms


class Bitrate(Converter):
    """Converts a bitrate string into an integer value."""

    async def convert(self, ctx: Context, argument: str) -> int:
        if argument.isdigit():
            bitrate = int(argument)
        elif match := BITRATE.match(argument):
            bitrate = int(match.group(1))
        else:
            bitrate = 0

        if bitrate < 8:
            raise CommandError("**Bitrate** cannot be less than `8 kbps`!")

        max_bitrate = ctx.guild.bitrate_limit // 1000
        if bitrate > max_bitrate:
            raise CommandError(
                f"`{bitrate} kbps` cannot be **greater** than `{max_bitrate} kbps`!"
            )

        return bitrate


class Region(Converter):
    """Validates and converts a voice region string."""

    async def convert(self, ctx: Context, argument: str) -> str:
        region = argument.lower().replace(" ", "-")
        if region not in regions:
            raise CommandError(
                "**Voice region** must be one of " +
                human_join([f"`{r}`" for r in regions])
            )

        return region


class plural:
    """Formats pluralization automatically based on a count."""

    def __init__(self, value: Union[int, List[Any]], number: bool = True, code: bool = False) -> None:
        self.value = len(value) if isinstance(value, list) else value
        self.number = number
        self.code = code

    def __format__(self, format_spec: str) -> str:
        singular, _, plural_form = format_spec.partition("|")
        plural_form = plural_form or f"{singular}s"
        prefix = f"`{self.value}` " if self.code else f"{self.value} " if self.number else ""

        word = singular if abs(self.value) == 1 else plural_form
        return f"{prefix}{word}"


def human_join(seq: Sequence[str], delim: str = ", ", final: str = "or") -> str:
    """Joins a sequence into a human-readable list."""
    size = len(seq)
    if size == 0:
        return ""
    if size == 1:
        return seq[0]
    if size == 2:
        return f"{seq[0]} {final} {seq[1]}"
    return delim.join(seq[:-1]) + f" {final} {seq[-1]}"


def shorten(value: str, length: int = 20) -> str:
    """Shortens a string to a given length, appending '..' if necessary."""
    if len(value) > length:
        return value[:length - 2] + ".."
    return value


def hidden(value: str) -> str:
    """Hides a string behind an extremely long spoiler block."""
    hidden_block = "||" + "​||" * 400 + " _ _ _ _ _ _ "
    return f"{hidden_block}{value}"


def get_hex_color(value: str) -> Optional[Color]:
    """Converts a color name or hex code into a `discord.Color` object."""
    value = colours.get(value.lower(), value).replace("#", "")
    try:
        return Color(int(value, 16))
    except ValueError:
        return None


class ColorConverter(Converter):
    """Converts various types of inputs into a `discord.Color` object."""

    async def convert(self, ctx: Context, argument: str) -> Color:
        arg_lower = argument.lower()

        if arg_lower == "random":
            return Color.random()

        try:
            member = await MemberConverter().convert(ctx, argument)
            return member.color
        except (CommandError, BadArgument):
            pass

        try:
            role = await RoleConverter().convert(ctx, argument)
            return role.color
        except (CommandError, BadArgument):
            pass

        if color := get_hex_color(argument):
            return color

        raise CommandError(f"**#{argument}** is an invalid hex code.")