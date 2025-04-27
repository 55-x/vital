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

def as_chunks(data, chunk_size):
    """
    Split the data into chunks of a given size.
    """
    for i in range(0, len(data), chunk_size):
        yield data[i:i + chunk_size]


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

            # Handle descriptions (text within the embed)
            if description := data.description:
                # Split the description text into chunks properly
                description_chunks = as_chunks(description.split('\n'), chunk_after)
                for chunk in description_chunks:
                    _chunk = []
                    for entry in chunk:
                        entries += 1
                        # Add numbering if display_entries is True
                        _chunk.append((f"`{entries}` " if display_entries else "") + entry)

                    embed.description = "\n".join(_chunk)  # Set chunked description to embed
                    temp_data.append(embed.copy())  # Store the chunked embed

            # Handle fields (embed fields)
            elif fields := data._fields:
                # Split fields into chunks properly
                fields_chunks = as_chunks(fields, chunk_after)
                for chunk in fields_chunks:
                    embed._fields = list()
                    for field in chunk:
                        entries += 1
                        embed.add_field(**field)  # Add the field to the embed

                    temp_data.append(embed.copy())  # Store the chunked embed

            data = temp_data  # Final list of embeds after chunking

        else:
            entries = len(data)  # If data is a list, just count the entries

        # Handle pagination of embeds
        if isinstance(data[0], discord.Embed):
            if entry_difference:
                entries -= entry_difference

            for page, embed in enumerate(data):
                await self.style_embed(embed)  # Style the embed before sending
                # Set the embed footer with page and entry info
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
                            + (f" ∙ {footer.text}" if footer.text else "")
                        ),
                    )

        paginator = Paginator(self, data)  # Set up the paginator
        return await paginator.start()  # Start the pagination process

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