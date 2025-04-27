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


async def send_embed(self, content: str, color: int, emoji: str, **kwargs) -> Message:
    """
    A helper function to send an embed message with the specified content, color, and emoji.
    
    :param content: The content to display in the embed.
    :param color: The color to use for the embed.
    :param emoji: The emoji to prepend to the content.
    :param kwargs: Additional keyword arguments for `self.send()`.
    :return: The sent message.
    """
    return await self.send(
        embed=Embed(
            color=color,
            description=f"{emoji} {content}",
        ),
        **kwargs,
    )


async def neutral(self, content: str, emoji: str = "", **kwargs) -> Message:
    """
    Sends a neutral message with the given content and an optional emoji.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is an empty string).
    :param kwargs: Additional arguments for `send_embed()`.
    :return: The sent message.
    """
    return await self.send_embed(content, color=config.Color.default, emoji=emoji, **kwargs)


async def approve(self, content: str, emoji: str = config.Emote.approve, **kwargs) -> Message:
    """
    Sends a message with an approval status.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the approval emoji).
    :param kwargs: Additional arguments for `send_embed()`.
    :return: The sent message.
    """
    return await self.send_embed(content, color=config.Color.approve, emoji=emoji, **kwargs)


async def warn(self, content: str, emoji: str = config.Emote.warn, **kwargs) -> Message:
    """
    Sends a warning message.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the warning emoji).
    :param kwargs: Additional arguments for `send_embed()`.
    :return: The sent message.
    """
    return await self.send_embed(content, color=config.Color.warn, emoji=emoji, **kwargs)


async def deny(self, content: str, emoji: str = config.Emote.deny, **kwargs) -> Message:
    """
    Sends a denial message.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the denial emoji).
    :param kwargs: Additional arguments for `send_embed()`.
    :return: The sent message.
    """
    return await self.send_embed(content, color=config.Color.deny, emoji=emoji, **kwargs)

TextChannel.neutral = neutral
TextChannel.approve = approve
TextChannel.warn = warn
TextChannel.deny = deny