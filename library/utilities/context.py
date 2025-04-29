"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import typing
import discord
import difflib
import shlex
from discord.ext import commands
from discord.utils import as_chunks
from library import config
from library.utilities.paginator import Paginator
from library.tools.text import shorten, plural
from library.utilities.functions.dominant import dominant

def parse_flags(content: str) -> dict[str, object]:
    """
    Parses --flags from a message content.
    """
    flags = {}
    if "--" not in content:
        return flags

    try:
        parts = shlex.split(content)
        i = 0
        while i < len(parts):
            part = parts[i]
            if part.startswith("--"):
                key = part[2:]
                value = None

                if i + 1 < len(parts) and not parts[i + 1].startswith("--"):
                    value = parts[i + 1]
                    i += 1
                else:
                    value = True

                if isinstance(value, str):
                    lowered = value.lower()
                    if lowered in ("true", "on", "yes"):
                        value = True
                    elif lowered in ("false", "off", "no"):
                        value = False
                    else:
                        try:
                            value = int(value)
                        except ValueError:
                            pass  # leave as string if not integer

                flags[key] = value
            i += 1
    except Exception:
        pass

    return flags

async def send_embed(self, content: str, color: int, emoji: str, **kwargs) -> discord.Message:
    """
    A helper function to send an embed message with the specified content, color, and emoji.
    
    :param content: The content to display in the embed.
    :param color: The color to use for the embed.
    :param emoji: The emoji to prepend to the content.
    :param kwargs: Additional keyword arguments for `self.send()`.
    :return: The sent message.
    """
    return await self.send(
        embed=discord.Embed(
            color=color,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )

class VitalContext(commands.Context):
    flags: dict[str, typing.Any] = {}

    async def send(self, *args, **kwargs) -> discord.Message:
        embed = kwargs.get("embed")
        if embed:
            await self.style_embed(embed)

        embeds = kwargs.get("embeds")
        if embeds:
            for e in embeds:
                await self.style_embed(e)

        previous_message = kwargs.pop("previous_message", None)
        if previous_message:
            return await previous_message.edit(*args, **kwargs)

        return await super().send(*args, **kwargs)

    async def _send_with_embed(self, content: str, colour: discord.Color, emote: str, **kwargs) -> discord.Message:
        """Helper to send messages with an embed."""
        return await self.send(
            embed=discord.Embed(
                colour=colour, description=f"{emote} {self.author.mention}: {content}"
            ),
            **kwargs,
        )

    async def neutral(self, content: str, colour: discord.Color = config.Color.default, **kwargs) -> discord.Message:
        """Send a default message"""
        return await self._send_with_embed(content, colour, "", **kwargs)

    async def approve(self, content: str, colour: discord.Color = config.Color.approve, emote: str = config.Emote.approve, **kwargs) -> discord.Message:
        """Send an approval message"""
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def deny(self, content: str, colour: discord.Color = config.Color.deny, emote: str = config.Emote.deny, **kwargs) -> discord.Message:
        """Send a denial message"""
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def warn(self, content: str, colour: discord.Color = config.Color.warn, emote: str = config.Emote.warn, **kwargs) -> discord.Message:
        """Send a warning message"""
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def paginate(
        self,
        data: discord.Embed | list[discord.Embed | str],
        chunk_after: int = 10,
        entry_difference: int = 0,
        display_entries: bool = True,
        text: str = "entry|entries",
        of_text: str = None,
    ) -> discord.Message:
        if isinstance(data, discord.Embed):
            entries: int = 0
            temp_data: list[discord.Embed] = []
            embed: discord.Embed = data.copy()

            if description := data.description:
                description_chunks = as_chunks(description.split('\n'), chunk_after)
                for chunk in description_chunks:
                    _chunk = []
                    for entry in chunk:
                        entries += 1
                        _chunk.append((f"`{entries}` " if display_entries else "") + entry)

                    embed.description = "\n".join(_chunk)
                    temp_data.append(embed.copy())

            elif fields := data._fields:
                fields_chunks = as_chunks(fields, chunk_after)
                for chunk in fields_chunks:
                    embed._fields = list()
                    for field in chunk:
                        entries += 1
                        embed.add_field(**field)

                    temp_data.append(embed.copy())

            data = temp_data

        else:
            entries = len(data)

        if isinstance(data[0], discord.Embed):
            if entry_difference:
                entries -= entry_difference

            for page, embed in enumerate(data):
                await self.style_embed(embed)
                if footer := embed.footer:
                    embed.set_footer(
                        text=(
                            f"Page {page + 1}/{len(data)} "
                            + (f"({plural(entries):{text}})" if of_text is None else f"of {of_text}")
                            + (f" ∙ {footer.text}" if footer.text else "")
                        ),
                        icon_url=footer.icon_url,
                    )
                else:
                    embed.set_footer(
                        text=(
                            f"Page {page + 1}/{len(data)} "
                            + (f"({plural(entries):{text}})" if of_text is None else f"of {of_text}")
                        ),
                    )

        paginator = Paginator(self, data)
        return await paginator.start()

    async def style_embed(self, embed: discord.Embed) -> discord.Embed:
        """Style the embed with color and text length limits"""
        if not embed.color:
            embed.color = (
                self.author.color if self.author.color != discord.Colour.default() and embed.title else config.Color.default
            )

        if embed.title:
            embed.title = shorten(embed.title, 256)

        if embed.description:
            embed.description = shorten(embed.description, 4096)

        for i, field in enumerate(embed.fields):
            embed.set_field_at(
                index=i,
                name=f"**{field.name}**",
                value=shorten(field.value, 1024),
                inline=field.inline,
            )

        return embed

    async def send_help(self) -> discord.Message:
        """Sends the help message for the current command"""
        return await self.send(
            embed=discord.Embed(
                color=config.Color.info,
                title=f"Command: {self.command.qualified_name}",
                description=(
                    f"{self.command.short_doc or ''}\n"
                    f"```\nSyntax: {self.prefix}{self.command.qualified_name} {self.command.usage or ''}"
                    + (f"\nExample: {self.prefix}{self.command.qualified_name} {self.command.example}" if self.command.example else "") + "```"
                ),
            ).set_author(
                name="Vital Help",
                icon_url=self.bot.user.avatar,
            )
        )

    def find_member(self, name: str) -> typing.Optional[discord.Member]:
        """Find a member by their name using fuzzy matching"""
        closest = difflib.get_close_matches(name.lower(), [m.name.lower() for m in self.guild.members], n=3, cutoff=0.5)
        if closest:
            return next((m for m in self.guild.members if m.name.lower() == closest[0].lower()), None)
        return None

    def find_role(self, name: str) -> typing.Optional[discord.Role]:
        """Find a role by its name using fuzzy matching"""
        closest = difflib.get_close_matches(name.lower(), [r.name.lower() for r in self.guild.roles], n=3, cutoff=0.5)
        if closest:
            return next((r for r in self.guild.roles if r.name.lower() == closest[0].lower()), None)
        return None

    async def dominant(self, ctx, image: str) -> str:
        """Get the dominant color of an image"""
        return await dominant(self.bot.session, url=image)

    @classmethod
    async def from_message(cls, message: discord.Message, *args, **kwargs) -> "VitalContext":
        """Override from_message to parse flags"""
        self = await super().from_message(message, *args, **kwargs)
        self.flags = parse_flags(message.content)
        return self