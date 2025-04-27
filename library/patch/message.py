"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


from discord import Embed
from discord import Message as MessageSuper
from discord.message import Message

from library import config


async def neutral(
    self, content: str, color: int = config.Color.default, emoji: str = "", **kwargs
) -> Message:
    return await self.channel.send(
        embed=Embed(
            color=color,
            description=f"{emoji} {self.author.mention}: {content}",
        ),
        **kwargs,
    )


MessageSuper.neutral = neutral