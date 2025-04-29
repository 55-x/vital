"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord import Embed
from discord.message import Message as DiscordMessage
from library import config


async def send_embed_response(
    self: DiscordMessage,
    content: str,
    color: int,
    emoji: str,
    **kwargs
) -> DiscordMessage:
    """
    Sends an embed response with the provided content, color, and emoji.

    :param content: The content to display in the embed.
    :param color: The color to use for the embed.
    :param emoji: The emoji to prepend to the content.
    :param kwargs: Additional arguments for `self.channel.send()`.
    :return: The sent message.
    """
    return await self.channel.send(
        embed=Embed(
            color=color,
            description=f"{emoji} {self.author.mention}: {content}",
        ),
        **kwargs,
    )


async def neutral(
    self: DiscordMessage,
    content: str,
    emoji: str = "",
    **kwargs
) -> DiscordMessage:
    """
    Sends a neutral message with the given content and optional emoji.

    :param content: The message content.
    :param emoji: The emoji to prepend (default is an empty string).
    :param kwargs: Additional arguments for `send_embed_response()`.
    :return: The sent message.
    """
    return await send_embed_response(self, content=content, color=config.Color.default, emoji=emoji, **kwargs)


# Extend the Message class with custom methods
DiscordMessage.neutral = neutral