"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from contextlib import suppress
from discord import Embed, InteractionResponded, WebhookMessage
from discord.interactions import Interaction
from library import config

async def send_embed_response(
    self, content: str, color: int, emoji: str, **kwargs
) -> WebhookMessage:
    """
    A helper function to send an embed response for interactions.
    
    :param content: The content to display in the embed.
    :param color: The color to use for the embed.
    :param emoji: The emoji to prepend to the content.
    :param kwargs: Additional keyword arguments for `self.followup.send()`.
    :return: The sent message.
    """
    with suppress(InteractionResponded):
        await self.response.defer(ephemeral=True)

    return await self.followup.send(
        embed=Embed(
            color=color,
            description=f"{emoji} {self.user.mention}: {content}",
        ),
        ephemeral=True,
        **kwargs,
    )


async def neutral(self, content: str, emoji: str = "", **kwargs) -> WebhookMessage:
    """
    Sends a neutral message with the given content and optional emoji.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is an empty string).
    :param kwargs: Additional arguments for `send_embed_response()`.
    :return: The sent message.
    """
    return await self.send_embed_response(content, color=config.Color.default, emoji=emoji, **kwargs)


async def approve(self, content: str, emoji: str = config.Emote.approve, **kwargs) -> WebhookMessage:
    """
    Sends an approval message.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the approval emoji).
    :param kwargs: Additional arguments for `send_embed_response()`.
    :return: The sent message.
    """
    return await self.send_embed_response(content, color=config.Color.approve, emoji=emoji, **kwargs)


async def warn(self, content: str, emoji: str = config.Emote.warn, **kwargs) -> WebhookMessage:
    """
    Sends a warning message.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the warning emoji).
    :param kwargs: Additional arguments for `send_embed_response()`.
    :return: The sent message.
    """
    return await self.send_embed_response(content, color=config.Color.warn, emoji=emoji, **kwargs)


async def deny(self, content: str, emoji: str = config.Emote.deny, **kwargs) -> WebhookMessage:
    """
    Sends a denial message.
    
    :param content: The message content.
    :param emoji: The emoji to prepend (default is the denial emoji).
    :param kwargs: Additional arguments for `send_embed_response()`.
    :return: The sent message.
    """
    return await self.send_embed_response(content, color=config.Color.deny, emoji=emoji, **kwargs)


# Extend the Interaction class with custom methods
Interaction.neutral = neutral
Interaction.approve = approve
Interaction.warn = warn
Interaction.deny = deny