import pylast
import asyncio
import discord

from discord.ext import commands
from discord import Embed, Message, Member
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType
from discord.utils import format_dt
from typing import Union, Optional

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext
from library.tools import shorten, human_timedelta

class Moderation(Cog, name="Moderation"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot


    @command(
        name='kick',
        usage='<member> (reason)',
        example='@network spamming images',
        aliases=['k']
    )
    @commands.has_permissions(kick_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def kick(self, ctx: VitalContext, member: Member, reason: str = None) -> None:
        """
        Kick a member from the server
        """

        if member.id == ctx.author.id:
            return await ctx.deny("You can't kick yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't kick me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't kick someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot kick vital developers.")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't kick a member that is pending.")
            
            await member.kick(reason=reason or f"Vital: Kicked by {ctx.author.name} ({ctx.author.id}).")
            await ctx.send(embed=Embed(description=f"**{member}** has been kicked."))

    @command(
        name='ban',
        usage='<member> (reason)',
        example='@network abusing members',
        aliases=['b']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def ban(self, ctx: VitalContext, member: Member, reason: str = None) -> None:
        """
        Ban a member from the server
        """

        if member.id == ctx.author.id:
            return await ctx.deny("You can't ban yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't ban me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't ban someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot ban vital developers.")

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't ban a member that is pending.")
            
            await member.ban(reason=reason or f"Vital: Banned by {ctx.author.name} ({ctx.author.id}).")
            await ctx.send(embed=Embed(description=f"**{member}** has been banned."))

    @command(
        name='unban',
        usage='<user_id> (reason)',
        example='123456789012345678 no reason',
        aliases=['ub']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unban(self, ctx: VitalContext, user_id: int, reason: str = None) -> None:
        """
        Unban a member from the server
        """

        if user_id == ctx.author.id:
            return await ctx.deny("You can't unban yourself.")
        
        if user_id == self.bot.user.id:
            return await ctx.deny("You can't unban me.")
        
        if user_id in self.bot.owner_ids:
            return await ctx.deny("🙍‍♂️")
        

        try:
            user = await self.bot.fetch_user(user_id)
        except discord.NotFound:
            return await ctx.deny("User not found.")

        try:
            await ctx.guild.unban(user, reason=reason or f"Vital: Unbanned by {ctx.author.name} ({ctx.author.id}).")
            await ctx.send(embed=Embed(description=f"**{user}** has been unbanned."))
        except discord.NotFound:
            return await ctx.deny("User not found in the ban list.")

    @command(
        name='massunban',
        usage='(reason)',
        example='feeling generous',
        aliases=['mub', 'unbanall']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 30, commands.BucketType.guild)
    async def massunban(self, ctx: VitalContext, *, reason: str = None) -> None:
        """
        Unbans everyone currently banned from the server.
        """

        bans = [ban async for ban in ctx.guild.bans()]
        if not bans:
            return await ctx.warn("There are no banned members.")

        estimated_seconds = round(len(bans) * 1.5)
        estimated_time = f"{estimated_seconds // 60}m {estimated_seconds % 60}s" if estimated_seconds >= 60 else f"{estimated_seconds}s"

        message = await ctx.send(embed=Embed(
            description=f"🔄 Starting to unban {len(bans)} user(s)...\nEstimated time to complete: **{estimated_time}**"
        ))

        successful = []
        failed = []

        for ban_entry in bans:
            user = ban_entry.user

            if user.id in (ctx.author.id, self.bot.user.id, *self.bot.owner_ids):
                failed.append((user.id, "Skipped protected user."))
                continue

            try:
                await ctx.guild.unban(user, reason=reason or f"Vital: Mass unban by {ctx.author} ({ctx.author.id})")
                successful.append(str(user))
            except discord.Forbidden:
                failed.append((user.id, "Missing permissions."))
            except Exception as e:
                failed.append((user.id, f"Error: {e}"))

            await asyncio.sleep(1.5)

        summary = f"{config.Emote.approve} Unbanned {len(successful)} user(s).\n"
        if failed:
            summary += f"\n{config.Emote.deny} Failed to unban {len(failed)}:\n" + "\n".join(f"- `{uid}`: {error}" for uid, error in failed)

        await message.edit(embed=Embed(description=summary))

    
    @command(
        name='timeout',
        usage='<member> <duration> (reason)',
        example='@network 1h spamming',
        aliases=['tm']
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def timeout(self, ctx: VitalContext, member: Member, duration: str, reason: str = None) -> None:
        """
        Timeout a member from the server.
        """

        if member.id == ctx.author.id:
            return await ctx.deny("You can't timeout yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't timeout me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't timeout someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot timeout vital developers.")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't timeout a member that is pending.")
            
            try:
                duration = human_timedelta(duration)
            except ValueError:
                return await ctx.deny("Invalid duration.")

            await member.timeout(duration, reason=reason or f"Vital: Timeout by {ctx.author.name} ({ctx.author.id}).")
            await ctx.send(embed=Embed(description=f"**{member}** has been timed out for {duration}."))

    @command(
        name='untimeout',
        usage='<member> (reason)',
        example='@network feeling generous',
        aliases=['ut']
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def untimeout(self, ctx: VitalContext, member: Member, reason: str = None) -> None:
        """
        Untimeout a member from the server
        """

        if member.id == ctx.author.id:
            return await ctx.deny("You can't untimeout yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't untimeout me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't untimeout someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("🙍‍♂️")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't untimeout a member that is pending.")
            
            await member.timeout(None, reason=reason or f"Vital: Untimeout by {ctx.author.name} ({ctx.author.id}).")
            await ctx.send(embed=Embed(description=f"**{member}** has been untimed out."))

    @command(
        name='purge',
        usage='<amount>',
        example='100'
    )
    @commands.has_permissions(manage_messages=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def purge(self, ctx: VitalContext, amount: int) -> None:
        """
        Purge messages from the channel
        """

        if amount < 1:
            return await ctx.deny("You must purge at least 1 message.")
        
        if amount > 100:
            return await ctx.deny("You can only purge up to 100 messages at a time.")
        
        deleted = await ctx.channel.purge(limit=amount + 1)
        await ctx.send(embed=Embed(description=f"Purged {len(deleted)} messages."), delete_after=5)

    @command(
        name='lock',
        usage='<channel> (reason)',
        example='#general too much spam',
        aliases=['l']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def lock(self, ctx: VitalContext, channel: discord.TextChannel = None, reason: str = None) -> None:
        """
        Lock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=False, reason=reason or f"Vital: Locked by {ctx.author.name} ({ctx.author.id}).")
        await ctx.send(embed=Embed(description=f"**{channel}** has been locked."))

    @command(
        name='unlock',
        usage='<channel> (reason)',
        example='#general no more spam',
        aliases=['ul']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unlock(self, ctx: VitalContext, channel: discord.TextChannel = None, reason: str = None) -> None:
        """
        Unlock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=True, reason=reason or f"Vital: Unlocked by {ctx.author.name} ({ctx.author.id}).")
        await ctx.send(embed=Embed(description=f"**{channel}** has been unlocked."))
    
    @group(
        name='role',
        usage='<member> <role(s)> (reason)',
        example='@network owners @developers',
        aliases=['r'],
        invoke_without_command=True,
        information={
            "note": "Multiple Roles Allowed"
        }
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def role(self, ctx: VitalContext, member: discord.Member, roles: Greedy[Union[discord.Role, str]], *, reason: str = None) -> None:
        """
        Add or remove roles from a member.
        """
        if not roles:
            return await ctx.send_help()

        resolved_roles = []
        for role in roles:
            if isinstance(role, str):
                role = ctx.find_role(role)
                if not role:
                    continue
            resolved_roles.append(role)

        if not resolved_roles:
            return await ctx.warn("No valid roles were found.")

        added = []
        removed = []

        for role in resolved_roles:
            if role in member.roles:
                await member.remove_roles(role, reason=reason or f"Vital Moderation: Removed by {ctx.author}")
                removed.append(role)

        for role in resolved_roles:
            if role not in member.roles and role not in removed:
                await member.add_roles(role, reason=reason or f"Vital Moderation: Added by {ctx.author}")

                if role not in member.roles:
                    continue

                added.append(role)

        added_mentions = ", ".join(role.mention for role in added)
        removed_mentions = ", ".join(role.mention for role in removed)

        messages = []
        if added_mentions:
            messages.append(f"{config.Emote.approve} Added {added_mentions} to {member.mention}")
        if removed_mentions:
            messages.append(f"{config.Emote.approve} Removed {removed_mentions} from {member.mention}")

        if messages:
            return await ctx.send(embed=Embed(
                colour=config.Color.approve,
                description="\n".join(messages)
            ))
        else:
            return await ctx.warn("No roles were added or removed.")
        
    @role.command(
        name='create',
        usage='<name> <color> (hoist)',
        example='admin #ff0000 hoist',
        aliases=['c'],
        information={
            "note": "Hex Allowed"
        }
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def create_role(self, ctx: VitalContext, name: str, color: str, hoist: bool = False) -> None:
        """
        Create a new role in the server.
        """

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't create a role with a higher or equal role.")

        try:
            color = discord.Color.from_str(color)
        except ValueError:
            return await ctx.deny("Invalid color format. Use hex format (#RRGGBB).")
        
        if role.name == ctx.guild.default_role.name:
            return await ctx.deny("You can't create a role with the same name as the @everyone role.")

        role = await ctx.guild.create_role(name=name, color=color, hoist=hoist, reason=f"Vital Moderation: Created by {ctx.author} ({ctx.author.id})")
        await ctx.send(embed=Embed(description=f"Created role {role.mention}"))

    @role.command(
        name='delete',
        usage='<role> (reason)',
        example='@admin no longer needed',
        aliases=['d']
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def delete_role(self, ctx: VitalContext, role: discord.Role, reason: str = None) -> None:
        """
        Delete a role from the server.
        """

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't delete a role with a higher or equal role.")

        if role == ctx.guild.default_role:
            return await ctx.deny("You can't delete the @everyone role.")
        
        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")

        await role.delete(reason=reason or f"Vital Moderation: Deleted by {ctx.author} ({ctx.author.id})")
        await ctx.send(embed=Embed(description=f"Deleted role **{role.name}**"))

    @role.group(
        name='edit',
        usage='<role> <name> <color> (hoist)',
        example='@admin admin #ff0000 hoist',
        aliases=['e'],
        invoke_without_command=True
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def edit_role(self, ctx: VitalContext):
        """
        Edit a role in the server.
        """
        
        return await ctx.send_help()
    
    @edit_role.command(
        name='name',
        usage='<role> <name>',
        example='@admin admin',
        aliases=['n']
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def edit_role_name(self, ctx: VitalContext, role: discord.Role, name: str) -> None:
        """
        Edit the name of a role in the server.
        """

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't edit a role with a higher or equal role.")

        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")
        
        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")

        await role.edit(name=name, reason=f"Vital Moderation: Edited by {ctx.author} ({ctx.author.id})")
        await ctx.send(embed=Embed(description=f"Edited role {role.mention}"))

    @edit_role.command(
        name='color',
        usage='<role> <color>',
        example='@admin #ff0000',
        aliases=['c']
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def edit_role_color(self, ctx: VitalContext, role: discord.Role, color: str) -> None:
        """
        Edit the color of a role in the server.
        """

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't edit a role with a higher or equal role.")

        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")
        
        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")

        try:
            color = discord.Color.from_str(color)
        except ValueError:
            return await ctx.deny("Invalid color format. Use hex format (#RRGGBB).")
        
        await role.edit(color=color, reason=f"Vital Moderation: Edited by {ctx.author} ({ctx.author.id})")
        await ctx.send(embed=Embed(description=f"Edited role {role.mention}"))

    @edit_role.command(
        name='hoist',
        usage='<role> <true/false>',
        example='@admin true',
        aliases=['h']
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def edit_role_hoist(self, ctx: VitalContext, role: discord.Role, hoist: bool) -> None:
        """
        Edit the hoist of a role in the server.
        """

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't edit a role with a higher or equal role.")

        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")
        
        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")

        await role.edit(hoist=hoist, reason=f"Vital Moderation: Edited by {ctx.author} ({ctx.author.id})")
        await ctx.send(embed=Embed(description=f"Edited role {role.mention}"))

    @command(
        name='nuke',
        usage='<channel>',
        example='general',
        aliases=['n']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def nuke(self, ctx: VitalContext, channel: discord.TextChannel = None) -> None:
        """
        Nuke a channel by deleting and recreating it.
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        get_category = channel.category
        if get_category is None:
            return await ctx.deny("Channel has no category.")
        
        await channel.delete(reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).")
        new_channel = await ctx.guild.create_text_channel(name=channel.name, category=get_category, reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).", position=channel.position, topic=channel.topic, nsfw=channel.nsfw, slowmode_delay=channel.slowmode_delay, overwrites=channel.overwrites)
        await asyncio.sleep(0.01)
        await new_channel.send("first")
