"""UI components for the voice master interface."""

import discord
from discord import ButtonStyle
from typing import Optional
import logging
from library.config import Emote

from library.vital import VitalSuper

class InterfaceEmoji:
    """Emoji constants for the interface."""
    LOCK = Emote.Interface.lock
    UNLOCK = Emote.Interface.unlock
    PERMIT = Emote.Interface.permit
    REJECT = Emote.Interface.reject
    DISCONNECT = Emote.Interface.disconnect
    ACTIVITY = Emote.Interface.activity
    INFO = Emote.Interface.information
    USER_LIMIT = Emote.Interface.limit
    SERVER_MUTE = Emote.Interface.mute
    HIDE = Emote.Interface.ghost
    UNHIDE = Emote.Interface.reveal

class VoiceControlsView(discord.ui.View):
    def __init__(self, bot, channel_id: Optional[int] = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.channel_id = channel_id
        self.custom_id = f"voice_controls_{channel_id}" if channel_id else "voice_controls"
        
        self.add_item(LockButton(self.bot))
        self.add_item(UnlockButton(self.bot))
        self.add_item(PermitButton(self.bot))
        self.add_item(DisconnectButton(self.bot))

class BoosterControlsView(discord.ui.View):
    def __init__(self, bot, channel_id: Optional[int] = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.channel_id = channel_id
        self.custom_id = f"booster_controls_{channel_id}" if channel_id else "booster_controls"
        
        self.add_item(UserLimitButton(self.bot))
        self.add_item(ServerMuteButton(self.bot))

class LockButton(discord.ui.Button):
    def __init__(self, bot):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.lock,
            custom_id="lock_button"
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only lock your own voice channel!", ephemeral=True)
                return
                
            # Lock the channel
            await channel.set_permissions(interaction.guild.default_role, connect=False)
            await interaction.followup.send(f"Channel locked! {Emote.Interface.lock}", ephemeral=True)
            
        except Exception as e:
            logging.error(f"Lock button error: {e}")
            await interaction.followup.send("Failed to lock the channel. Please try again.", ephemeral=True)

class UnlockButton(discord.ui.Button):
    def __init__(self, bot):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.unlock,
            custom_id="unlock_button"
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only unlock your own voice channel!", ephemeral=True)
                return
                
            # Unlock the channel
            await channel.set_permissions(interaction.guild.default_role, connect=None)
            await interaction.followup.send(f"Channel unlocked! {Emote.Interface.unlock}", ephemeral=True)
            
        except Exception as e:
            logging.error(f"Unlock button error: {e}")
            await interaction.followup.send("Failed to unlock the channel. Please try again.", ephemeral=True)

class PermitButton(discord.ui.Button):
    def __init__(self, bot):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.permit,
            custom_id="permit_button"
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only permit users to your own voice channel!", ephemeral=True)
                return
                
            # Create user select menu
            select_menu = UserSelect(channel, "permit")
            await interaction.followup.send("Select a user to permit:", view=discord.ui.View().add_item(select_menu), ephemeral=True)
            
        except Exception as e:
            logging.error(f"Permit button error: {e}")
            await interaction.followup.send("Failed to show user selection. Please try again.", ephemeral=True)

class DisconnectButton(discord.ui.Button):
    def __init__(self, bot):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.reject,
            custom_id="disconnect_button"
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only disconnect users from your own voice channel!", ephemeral=True)
                return
                
            # Create user select menu
            select_menu = UserSelect(channel, "disconnect")
            await interaction.followup.send("Select a user to disconnect:", view=discord.ui.View().add_item(select_menu), ephemeral=True)
            
        except Exception as e:
            logging.error(f"Disconnect button error: {e}")
            await interaction.followup.send("Failed to show user selection. Please try again.", ephemeral=True)

class UserLimitButton(discord.ui.Button):
    def __init__(self, bot: VitalSuper):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.limit,
            custom_id="user_limit_button"
        )
        self.bot: VitalSuper = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Check if user is a booster
            if not interaction.user.premium_since:
                await interaction.followup.send("This feature is only available for server boosters!", ephemeral=True)
                return
                
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only set the user limit for your own voice channel!", ephemeral=True)
                return
                
            # Create modal for user limit input
            modal = UserLimitModal(channel)
            await interaction.followup.send("Enter the user limit (0-99):", view=modal, ephemeral=True)
            
        except Exception as e:
            logging.error(f"User limit button error: {e}")
            await interaction.followup.send("Failed to show user limit input. Please try again.", ephemeral=True)

class ServerMuteButton(discord.ui.Button):
    def __init__(self, bot):
        super().__init__(
            style=ButtonStyle.gray,
            emoji=Emote.Interface.mute,
            custom_id="server_mute_button"
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            # Check if user is a booster
            if not interaction.user.premium_since:
                await interaction.followup.send("This feature is only available for server boosters!", ephemeral=True)
                return
                
            # Get user's voice channel
            if not interaction.user.voice:
                await interaction.followup.send("You must be in a voice channel to use this!", ephemeral=True)
                return
                
            channel = interaction.user.voice.channel
            
            # Check if user owns the channel
            channel_owner = await self.bot.db.fetchval(
                """
                SELECT owner_id FROM voicemaster.channels
                WHERE channel_id = $1
                """,
                interaction.user.voice.channel.id,
                )
            if channel_owner != interaction.user.id:
                await interaction.followup.send("You can only server mute users in your own voice channel!", ephemeral=True)
                return
                
            # Create user select menu
            select_menu = UserSelect(channel, "server_mute")
            await interaction.followup.send("Select a user to server mute:", view=discord.ui.View().add_item(select_menu), ephemeral=True)
            
        except Exception as e:
            logging.error(f"Server mute button error: {e}")
            await interaction.followup.send("Failed to show user selection. Please try again.", ephemeral=True)

class UserSelect(discord.ui.UserSelect):
    def __init__(self, channel, action_type: str):
        super().__init__(placeholder="Select a user...")
        self.channel = channel
        self.action_type = action_type
        
    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            selected_user = self.values[0]
            
            if self.action_type == "permit":
                await self.channel.set_permissions(selected_user, connect=True)
                await interaction.followup.send(f"Permitted {selected_user.mention} to join the channel!", ephemeral=True)
                
            elif self.action_type == "disconnect":
                if selected_user.voice and selected_user.voice.channel == self.channel:
                    await selected_user.move_to(None)
                    await interaction.followup.send(f"Disconnected {selected_user.mention} from the channel!", ephemeral=True)
                else:
                    await interaction.followup.send(f"{selected_user.mention} is not in your channel!", ephemeral=True)
                    
            elif self.action_type == "server_mute":
                if selected_user.voice and selected_user.voice.channel == self.channel:
                    await selected_user.edit(mute=True)
                    await interaction.followup.send(f"Server muted {selected_user.mention}!", ephemeral=True)
                else:
                    await interaction.followup.send(f"{selected_user.mention} is not in your channel!", ephemeral=True)
                    
        except Exception as e:
            logging.error(f"User select error: {e}")
            await interaction.followup.send("Failed to perform the action. Please try again.", ephemeral=True)

class UserLimitModal(discord.ui.Modal):
    def __init__(self, channel):
        super().__init__(title="Set User Limit")
        self.channel = channel
        
        self.limit = discord.ui.TextInput(
            label="User Limit (0-99)",
            placeholder="Enter a number between 0 and 99",
            min_length=1,
            max_length=2,
            required=True
        )
        self.add_item(self.limit)
        
    async def on_submit(self, interaction: discord.Interaction):
        try:
            limit = int(self.limit.value)
            if 0 <= limit <= 99:
                await self.channel.edit(user_limit=limit)
                await interaction.response.send_message(f"User limit set to {limit}!", ephemeral=True)
            else:
                await interaction.response.send_message("Please enter a number between 0 and 99!", ephemeral=True)
        except ValueError:
            await interaction.response.send_message("Please enter a valid number!", ephemeral=True) 