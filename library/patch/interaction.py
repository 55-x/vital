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

class VitalInteractionMixin:
    async def send_embed_response(
        self: Interaction,
        content: str,
        color: int,
        emoji: str,
        **kwargs
    ) -> WebhookMessage:
        """Helper to send an embed response."""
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

    async def neutral(self: Interaction, content: str, emoji: str = "", **kwargs) -> WebhookMessage:
        return await self.send_embed_response(content, color=config.Color.default, emoji=emoji, **kwargs)

    async def approve(self: Interaction, content: str, emoji: str = config.Emote.approve, **kwargs) -> WebhookMessage:
        return await self.send_embed_response(content, color=config.Color.approve, emoji=emoji, **kwargs)

    async def warn(self: Interaction, content: str, emoji: str = config.Emote.warn, **kwargs) -> WebhookMessage:
        return await self.send_embed_response(content, color=config.Color.warn, emoji=emoji, **kwargs)

    async def deny(self: Interaction, content: str, emoji: str = config.Emote.deny, **kwargs) -> WebhookMessage:
        return await self.send_embed_response(content, color=config.Color.deny, emoji=emoji, **kwargs)

# Patch the Interaction class
Interaction.send_embed_response = VitalInteractionMixin.send_embed_response
Interaction.neutral = VitalInteractionMixin.neutral
Interaction.approve = VitalInteractionMixin.approve
Interaction.warn = VitalInteractionMixin.warn
Interaction.deny = VitalInteractionMixin.deny