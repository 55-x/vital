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
from discord.ext import commands
from discord.utils import as_chunks
from library import config
from library.utilities.paginator import Paginator
from library.tools.text import shorten, plural
from library.utilities.functions.dominant import dominant


class VitalContext(commands.Context):
    flags: typing.Dict[str, typing.Any] = {}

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

    async def _send_with_embed(
        self, content: str, colour: discord.Color, emote: str, **kwargs
    ) -> discord.Message:
        """Helper to send messages with an embed."""
        return await self.send(
            embed=discord.Embed(
                colour=colour, description=f"{emote} {self.author.mention}: {content}"
            ),
            **kwargs,
        )

    async def neutral(self, content: str, colour: discord.Color = config.Color.default, **kwargs) -> discord.Message:
        """
        Send a default message
        """
        return await self._send_with_embed(content, colour, "", **kwargs)

    async def approve(self, content: str, colour: discord.Color = config.Color.approve, emote: str = config.Emote.approve, **kwargs) -> discord.Message:
        """
        Send an approval message
        """
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def deny(self, content: str, colour: discord.Color = config.Color.deny, emote: str = config.Emote.deny, **kwargs) -> discord.Message:
        """
        Send a denial message
        """
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def warn(self, content: str, colour: discord.Color = config.Color.warn, emote: str = config.Emote.warn, **kwargs) -> discord.Message:
        """
        Send a warning message
        """
        return await self._send_with_embed(content, colour, emote, **kwargs)

    async def paginate(
        self,
        data: typing.Union[discord.Embed, typing.List[typing.Union[discord.Embed, str]]],
        chunk_after: int = 10,
        entry_difference: int = 0,
        display_entries: bool = True,
        text: str = "entry|entries",
        of_text: str = None,
    ) -> discord.Message:
        entries, temp_data = 0, []

        if isinstance(data, discord.Embed):
            embed = data.copy()
            description = data.description
            if description:
                lines = [line for line in description.splitlines() if line.strip()]
                for chunk in as_chunks(lines, chunk_after):
                    _chunk = [f"`{entries + i + 1}` {line}" if display_entries else line for i, line in enumerate(chunk)]
                    embed.description = "\n".join(_chunk)
                    temp_data.append(embed.copy())
            elif data._fields:
                for chunk in as_chunks(data._fields, chunk_after):
                    embed._fields = []
                    for field in chunk:
                        entries += 1
                        embed.add_field(**field)
                    temp_data.append(embed.copy())
            data = temp_data
        else:
            if isinstance(data[0], str):
                data = [entry.strip() for entry in data if entry.strip()]
            entries = len(data)

        if isinstance(data[0], discord.Embed):
            if entry_difference:
                entries -= entry_difference

            for page, embed in enumerate(data):
                await self.style_embed(embed)
                footer = embed.footer
                footer_text = (
                    f"Page {page + 1}/{len(data)} "
                    + (f"({plural(entries):{text}})" if of_text is None else f"of {of_text}")
                )
                if footer and footer.text:
                    footer_text += f" ∙ {footer.text}"

                embed.set_footer(
                    text=footer_text,
                    icon_url=footer.icon_url if footer else None,
                )

        paginator = Paginator(self, data)
        return await paginator.start()

    async def style_embed(self, embed: discord.Embed) -> discord.Embed:
        """
        Style the embed with color and text length limits
        """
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
        """
        Sends the help message for the current command
        """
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
        """
        Find a member by their name using fuzzy matching
        """
        closest = difflib.get_close_matches(name.lower(), [m.name.lower() for m in self.guild.members], n=3, cutoff=0.5)
        if closest:
            return next((m for m in self.guild.members if m.name.lower() == closest[0].lower()), None)
        return None

    def find_role(self, name: str) -> typing.Optional[discord.Role]:
        """
        Find a role by its name using fuzzy matching
        """
        closest = difflib.get_close_matches(name.lower(), [r.name.lower() for r in self.guild.roles], n=3, cutoff=0.5)
        if closest:
            return next((r for r in self.guild.roles if r.name.lower() == closest[0].lower()), None)
        return None

    async def dominant(self, ctx, image: str) -> str:
        """
        Get the dominant color of an image
        """
        return await dominant(self.bot.session, url=image)