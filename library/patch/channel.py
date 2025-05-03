"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord import Embed, Message
from discord.abc import Messageable
from library import config

class ChannelMixin:
    async def send_embed(
        self: Messageable,
        content: str,
        color: int,
        emoji: str,
        **kwargs,
    ) -> Message:
        """Helper to send an embed with color and emoji."""
        embed = Embed(
            color=color,
            description=f"{emoji} {content}",
        )
        return await self.send(embed=embed, **kwargs)

    async def neutral(self: Messageable, content: str, emoji: str = "", **kwargs) -> Message:
        return await self.send_embed(content, color=config.Color.default, emoji=emoji, **kwargs)

    async def approve(self: Messageable, content: str, emoji: str = config.Emote.approve, **kwargs) -> Message:
        return await self.send_embed(content, color=config.Color.approve, emoji=emoji, **kwargs)

    async def warn(self: Messageable, content: str, emoji: str = config.Emote.warn, **kwargs) -> Message:
        return await self.send_embed(content, color=config.Color.warn, emoji=emoji, **kwargs)

    async def deny(self: Messageable, content: str, emoji: str = config.Emote.deny, **kwargs) -> Message:
        return await self.send_embed(content, color=config.Color.deny, emoji=emoji, **kwargs)

from discord import TextChannel, VoiceChannel, StageChannel

TextChannel.send_embed = ChannelMixin.send_embed
TextChannel.neutral = ChannelMixin.neutral
TextChannel.approve = ChannelMixin.approve
TextChannel.warn = ChannelMixin.warn
TextChannel.deny = ChannelMixin.deny

VoiceChannel.send_embed = ChannelMixin.send_embed
VoiceChannel.neutral = ChannelMixin.neutral
VoiceChannel.approve = ChannelMixin.approve
VoiceChannel.warn = ChannelMixin.warn
VoiceChannel.deny = ChannelMixin.deny

StageChannel.send_embed = ChannelMixin.send_embed
StageChannel.neutral = ChannelMixin.neutral
StageChannel.approve = ChannelMixin.approve
StageChannel.warn = ChannelMixin.warn
StageChannel.deny = ChannelMixin.deny