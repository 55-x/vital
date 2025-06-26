"""UI components for the voice master interface."""

import discord
from discord import ButtonStyle
from typing import Optional, Tuple
import logging
from library.config import Emote
from library import config
from library.vital import VitalSuper

class InterfaceEmoji:
    """Emoji constants for the interface."""
    LOCK = Emote.Interface.lock
    UNLOCK = Emote.Interface.unlock
    PERMIT = Emote.Interface.permit
    REJECT = Emote.Interface.reject
    DISCONNECT = Emote.Interface.disconnect
    ACTIVITY = Emote.Interface.activity
    RENAME = Emote.Interface.rename
    USER_LIMIT = Emote.Interface.limit
    SERVER_MUTE = Emote.Interface.mute
    HIDE = Emote.Interface.ghost
    UNHIDE = Emote.Interface.reveal

async def check_voice_permissions(interaction: discord.Interaction, bot: VitalSuper) -> Tuple[bool, Optional[discord.VoiceChannel]]:
    """Check if user has required voice permissions."""
    if not interaction.user.voice:
        await interaction.response.send_message(
            embed=discord.Embed(
                color=config.Color.warn,
                description=f"{Emote.warn} {interaction.user.mention}: You need to be in a **Voice Channel**."
            ), ephemeral=True
        )
        return False, None
        
    channel = interaction.user.voice.channel
    channel_owner = await bot.db.fetchval(
        "SELECT owner_id FROM voicemaster.channels WHERE channel_id = $1",
        channel.id
    )
    
    if channel_owner != interaction.user.id:
        await interaction.response.send_message(
            embed=discord.Embed(
                color=config.Color.warn,
                description=f"{Emote.warn} {interaction.user.mention}: You must be in your own **Voice Channel**."
            ), ephemeral=True
        )
        return False, None
        
    return True, channel

def create_error_embed(interaction: discord.Interaction, error_message: str) -> discord.Embed:
    """Create a standard error embed."""
    return discord.Embed(
        color=config.Color.warn,
        description=f"{Emote.warn} {interaction.user.mention}: {error_message}"
    )

class VoiceControlsView(discord.ui.View):
    """Main view for voice control buttons."""
    def __init__(self, bot: VitalSuper, channel_id: Optional[int] = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.channel_id = channel_id
        self.custom_id = f"voice_controls_{channel_id}" if channel_id else "voice_controls"
        
        self.add_item(LockButton(bot))
        self.add_item(UnlockButton(bot))
        self.add_item(PermitButton(bot))
        self.add_item(DisconnectButton(bot))
        self.add_item(UserLimitButton(bot))
        self.add_item(RenameButton(bot))

class BoosterControlsView(discord.ui.View):
    """View for booster-only controls."""
    def __init__(self, bot: VitalSuper, channel_id: Optional[int] = None):
        super().__init__(timeout=None)
        self.bot = bot
        self.channel_id = channel_id
        self.custom_id = f"booster_controls_{channel_id}" if channel_id else "booster_controls"
        
        self.add_item(ServerMuteButton(bot))

class BaseVoiceButton(discord.ui.Button):
    """Base class for voice control buttons."""
    def __init__(self, bot: VitalSuper, style: ButtonStyle, emoji: str, custom_id: str):
        super().__init__(style=style, emoji=emoji, custom_id=custom_id)
        self.bot = bot

    async def check_permissions(self, interaction: discord.Interaction) -> Tuple[bool, Optional[discord.VoiceChannel]]:
        return await check_voice_permissions(interaction, self.bot)
    
class LockButton(BaseVoiceButton):
    """Button to lock the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.LOCK, "lock_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            await channel.set_permissions(interaction.guild.default_role, connect=False)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.approve,
                    description=f"{Emote.Interface.lock} {interaction.user.mention}: I've locked your **Voice Channel**."
                ), ephemeral=True
            )
            
        except Exception as e:
            logging.error(f"Lock button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, "Failed to lock your **Voice Channel**."),
                ephemeral=True
            )

class UnlockButton(BaseVoiceButton):
    """Button to unlock the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.UNLOCK, "unlock_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            await channel.set_permissions(interaction.guild.default_role, connect=None)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.approve,
                    description=f"{Emote.Interface.unlock} {interaction.user.mention}: I've unlocked your **Voice Channel**."
                ), ephemeral=True
            )
            
        except Exception as e:
            logging.error(f"Unlock button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, "Failed to unlock your **Voice Channel**."),
                ephemeral=True
            )

class PermitButton(BaseVoiceButton):
    """Button to permit users to join the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.PERMIT, "permit_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            select_menu = UserSelect(channel, "permit")
            view = discord.ui.View()
            view.add_item(select_menu)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.default,
                    description="Select a user to permit to your voice channel."
                ), view=view, ephemeral=True
            )
            
        except Exception as e:
            logging.error(f"Permit button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, f"Failed to send the selection menu. Contact [Support]({config.support_server})"),
                ephemeral=True
            )

class DisconnectButton(BaseVoiceButton):
    """Button to disconnect users from the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.REJECT, "disconnect_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            select_menu = UserSelect(channel, "disconnect")
            view = discord.ui.View()
            view.add_item(select_menu)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.default,
                    description="Select a user to disconnect from your voice channel."
                ), view=view, ephemeral=True
            )
            
        except Exception as e:
            logging.error(f"Disconnect button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, f"Failed to send the selection menu. Contact [Support]({config.support_server})"),
                ephemeral=True
            )

class UserLimitButton(BaseVoiceButton):
    """Button to set user limit for the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.USER_LIMIT, "user_limit_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            modal = UserLimitModal(channel)
            await interaction.response.send_modal(modal)
            
        except Exception as e:
            logging.error(f"User limit button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, f"Failed to send the limit modal. Contact [Support]({config.support_server})"),
                ephemeral=True
            )

class RenameButton(BaseVoiceButton):
    """Button to rename the voice channel."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.RENAME, "rename_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            modal = RenameModal(channel)
            await interaction.response.send_modal(modal)
            
        except Exception as e:
            logging.error(f"Rename button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, f"Failed to send the rename modal. Contact [Support]({config.support_server})"),
                ephemeral=True
            )

class ServerMuteButton(BaseVoiceButton):
    """Button to server mute users in the voice channel (booster only)."""
    def __init__(self, bot: VitalSuper):
        super().__init__(bot, ButtonStyle.gray, InterfaceEmoji.SERVER_MUTE, "server_mute_button")

    async def callback(self, interaction: discord.Interaction):
        try:
            if not interaction.user.premium_since:
                await interaction.response.send_message(
                    embed=discord.Embed(
                        color=config.Color.warn,
                        description=f"{Emote.warn} {interaction.user.mention}: This feature is only available for server boosters!"
                    ), ephemeral=True
                )
                return

            has_perms, channel = await self.check_permissions(interaction)
            if not has_perms:
                return
                
            select_menu = UserSelect(channel, "server_mute")
            view = discord.ui.View()
            view.add_item(select_menu)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.default,
                    description="Select a user to **Server Mute** in your voice channel."
                ), view=view, ephemeral=True
            )
            
        except Exception as e:
            logging.error(f"Server mute button error: {e}")
            await interaction.response.send_message(
                embed=create_error_embed(interaction, f"Failed to send the selection menu. Contact [Support]({config.support_server})"),
                ephemeral=True
            )

class UserSelect(discord.ui.UserSelect):
    """Select menu for user-targeted actions."""
    def __init__(self, channel: discord.VoiceChannel, action_type: str):
        super().__init__(
            placeholder="Select a user...",
            min_values=1,
            max_values=1
        )
        self.channel = channel
        self.action_type = action_type
        
    async def handle_permit(self, interaction: discord.Interaction, selected_user: discord.Member) -> discord.Embed:
        await self.channel.set_permissions(selected_user, connect=True)
        return discord.Embed(
            color=config.Color.approve,
            description=f"{Emote.approve} {interaction.user.mention}: Permitted {selected_user.mention} to join the channel!"
        )
        
    async def handle_disconnect(self, interaction: discord.Interaction, selected_user: discord.Member) -> discord.Embed:
        if not selected_user.voice or selected_user.voice.channel != self.channel:
            return discord.Embed(
                color=config.Color.deny,
                description=f"{Emote.deny} {interaction.user.mention}: {selected_user.mention} is not in your channel!"
            )
            
        await selected_user.move_to(None)
        await self.channel.set_permissions(selected_user, connect=False)
        return discord.Embed(
            color=config.Color.approve,
            description=f"{Emote.approve} Disconnected {selected_user.mention} from the channel!"
        )

    async def handle_server_mute(self, interaction: discord.Interaction, selected_user: discord.Member) -> discord.Embed:
        if not selected_user.voice or selected_user.voice.channel != self.channel:
            return discord.Embed(
                color=config.Color.deny,
                description=f"{Emote.deny} {interaction.user.mention}: {selected_user.mention} is not in your channel!"
            )
            
        await selected_user.edit(mute=True)
        return discord.Embed(
            color=config.Color.approve,
            description=f"{Emote.approve} {interaction.user.mention}: I've **Server Muted** {selected_user.mention}!"
        )
    
class BaseModal(discord.ui.Modal):
    """Base class for voice control modals."""
    def __init__(self, channel: discord.VoiceChannel, title: str):
        super().__init__(title=title)
        self.channel = channel

    async def handle_error(self, interaction: discord.Interaction, error: Exception):
        logging.error(f"{self.__class__.__name__} error: {error}")
        await interaction.response.send_message(
            embed=create_error_embed(interaction, f"Failed to {self.title.lower()}."),
            ephemeral=True
        )

class RenameModal(BaseModal):
    """Modal for renaming the voice channel."""
    def __init__(self, channel: discord.VoiceChannel):
        super().__init__(channel, "Rename Channel")
        
        self.name = discord.ui.TextInput(
            label="New Channel Name",
            placeholder="Enter new channel name",
            min_length=1,
            max_length=100,
            required=True
        )
        self.add_item(self.name)
        
    async def on_submit(self, interaction: discord.Interaction):
        try:
            await self.channel.edit(name=self.name.value)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.approve,
                    description=f"{Emote.approve} {interaction.user.mention}: I've renamed your channel to `{self.name.value}`."
                ), ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=create_error_embed(interaction, "I don't have permission to rename this channel."),
                ephemeral=True
            )
        except Exception as e:
            await self.handle_error(interaction, e)

class UserLimitModal(BaseModal):
    """Modal for setting the user limit of the voice channel."""
    def __init__(self, channel: discord.VoiceChannel):
        super().__init__(channel, "Set User Limit")
        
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
            if not 0 <= limit <= 99:
                await interaction.response.send_message(
                    embed=create_error_embed(interaction, "Limit must be between 0 and 99."),
                    ephemeral=True
                )
                return

            await self.channel.edit(user_limit=limit)
            await interaction.response.send_message(
                embed=discord.Embed(
                    color=config.Color.approve,
                    description=f"{Emote.approve} {interaction.user.mention}: I've set the user limit to `{limit}`."
                ), ephemeral=True
            )
        except ValueError:
            await interaction.response.send_message(
                embed=create_error_embed(interaction, "Please enter a valid number."),
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=create_error_embed(interaction, "I don't have permission to set the user limit."),
                ephemeral=True
            )
        except Exception as e:
            await self.handle_error(interaction, e)

# Add error handling for the UserSelect callback
async def callback(self, interaction: discord.Interaction):
    try:
        selected_user = self.values[0]
        
        handlers = {
            "permit": self.handle_permit,
            "disconnect": self.handle_disconnect,
            "server_mute": self.handle_server_mute
        }
        
        handler = handlers.get(self.action_type)
        if not handler:
            raise ValueError(f"Invalid action type: {self.action_type}")
            
        embed = await handler(interaction, selected_user)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        
    except discord.Forbidden:
        await interaction.response.send_message(
            embed=create_error_embed(interaction, "I don't have permission to perform this action."),
            ephemeral=True
        )
    except Exception as e:
        logging.error(f"User select error: {e}")
        action_name = self.action_type.replace("_", " ").title()
        await interaction.response.send_message(
            embed=create_error_embed(
                interaction,
                f"Failed to {action_name}. Contact [Support]({config.support_server})"
            ),
            ephemeral=True
        )