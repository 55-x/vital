"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


from discord import Embed, Message
from discord.channel import TextChannel

from library import config


async def neutral(
    self, content: str, color: int = config.Color.default, emoji: str = "", **kwargs
) -> Message:
    return await self.send(
        embed=Embed(
            color=color,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )


async def approve(
    self, content: str, emoji: str = config.Emote.approve, **kwargs
) -> Message:
    return await self.send(
        embed=Embed(
            color=config.Color.approve,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )


async def warn(self, content: str, emoji: str = config.Emote.warn, **kwargs) -> Message:
    return await self.send(
        embed=Embed(
            color=config.Color.warn,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )


async def deny(self, content: str, emoji: str = config.Emote.deny, **kwargs) -> Message:
    return await self.send(
        embed=Embed(
            color=config.Color.deny,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )


TextChannel.neutral = neutral
TextChannel.approve = approve
TextChannel.warn = warn
TextChannel.deny = deny