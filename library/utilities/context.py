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
import aiohttp

from discord.ext import commands
from discord.utils import as_chunks, cached_property

from library import config
from library.utilities.paginator import Paginator
from library.tools.text import shorten, plural
from library.utilities.functions.dominant import dominant

class VitalContext(commands.Context):
    flags: typing.Dict[str, typing.Any] = {}


    async def send(self, *args, **kwargs) -> discord.Message:
        if embed := kwargs.get("embed"):
            await self.style_embed(embed)

        elif embeds := kwargs.get("embeds"):
            for embed in embeds:
                await self.style_embed(embed)

        if previous_message := kwargs.pop("previous_message", None):
            return await previous_message.edit(*args, **kwargs)
        
        return await super().send(*args, **kwargs)
    
    async def neutral(
        self,
        content: str,
        colour = config.Color.default,
        **kwargs
        ) -> discord.Message:
        """
        Send an default message
        """

        return await self.send(
            embed=discord.Embed(
                colour=colour,
                description=(
                    f"{self.author.mention}: {content}"
                )
            ),
            **kwargs
        )
    
    async def approve(
        self,
        content: str,
        colour = config.Color.approve,
        emote = config.Emote.approve,
        **kwargs
        ) -> discord.Message:
        """
        Send an approve message
        """

        return await self.send(
            embed=discord.Embed(
                colour=colour,
                description=(
                    f"{emote} {self.author.mention}: {content}"
                )
            ),
            **kwargs
        )
    
    async def deny(
        self,
        content: str,
        colour = config.Color.deny,
        emote = config.Emote.deny,
        **kwargs
        ) -> discord.Message:
        """
        Send an deny message
        """

        return await self.send(
            embed=discord.Embed(
                colour=colour,
                description=(
                    f"{emote} {self.author.mention}: {content}"
                )
            ),
            **kwargs
        )
    
    async def warn(
        self,
        content: str,
        colour = config.Color.warn,
        emote = config.Emote.warn,
        **kwargs
        ) -> discord.Message:
        """
        Send an warning message
        """

        return await self.send(
            embed=discord.Embed(
                colour=colour,
                description=(
                    f"{emote} {self.author.mention}: {content}"
                )
            ),
            **kwargs
        )
    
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
                lines = [line for line in description.splitlines() if line.strip()]
                for chunk in as_chunks(lines, chunk_after):
                    _chunk = []
                    for entry in chunk:
                        entries += 1
                        _chunk.append(
                            (f"`{entries}` " if display_entries else "") + entry
                        )

                    embed.description = "\n".join(_chunk)
                    temp_data.append(embed.copy())

            elif fields := data._fields:
                for chunk in as_chunks(fields, chunk_after):
                    embed._fields = []
                    for field in chunk:
                        entries += 1
                        embed.add_field(**field)

                    temp_data.append(embed.copy())

            data = temp_data
        else:
            if isinstance(data[0], str):
                data = [entry for entry in data if entry.strip()]
            entries = len(data)

        if data and isinstance(data[0], discord.Embed):
            if entry_difference:
                entries -= entry_difference

            for page, embed in enumerate(data):
                await self.style_embed(embed)
                footer = embed.footer
                footer_text = (
                    f"Page {page + 1}/{len(data)} "
                    + (
                        f"({plural(entries):{text}})"
                        if of_text is None
                        else f"of {of_text}"
                    )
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
        if not embed.color:
            embed.color = (
                self.author.color
                if self.author.color != discord.Colour.default() and embed.title
                else config.Color.default
            )

        if embed.title:
            embed.title = shorten(embed.title, 256)

        if embed.description:
            embed.description = shorten(embed.description, 4096)

        for i, field in enumerate(embed.fields):
            embed.set_field_at(
                index=i,
                name="**" + field.name + "**",
                value=shorten(field.value, 1024),
                inline=field.inline,
            )

        return embed

    async def send_help(self) -> discord.Message:

        return await self.send(
            embed=discord.Embed(
                color=config.Color.info,
                title="Command: " + self.command.qualified_name,
                description=(
                    (self.command.short_doc or "")
                    + f"```\nSyntax: {self.prefix}{self.command.qualified_name} {self.command.usage or ''}"
                    + (
                        f"\nExample: {self.prefix}{self.command.qualified_name} {self.command.example}"
                        if self.command.example
                        else ""
                    )
                    + "```"
                ),
            ).set_author(
                name="Vital Help",
                icon_url=self.bot.user.avatar,
            )
        )
    
    def find_member(self, name: str) -> typing.Optional[discord.Member]:
        
        members = [m.name.lower() for m in self.guild.members]
        closest = difflib.get_close_matches(name.lower(), members, n=3, cutoff=0.5)
        if closest:
            for m in self.guild.members:
                if m.name.lower() == closest[0].lower():
                    return m
        return None


    def find_role(self, name: str) -> typing.Optional[discord.Role]:
        
        roles = [r.name.lower() for r in self.guild.roles]
        closest = difflib.get_close_matches(name.lower(), roles, n=3, cutoff=0.5)
        if closest:
            for r in self.guild.roles:
                if r.name.lower() == closest[0].lower():
                    return r
        return None
    
    async def dominant(self, ctx, image: str):
        """
        Get the dominant color of an image.
        """

        get_dominant = await dominant(self.bot.session, url=image)
        return get_dominant

