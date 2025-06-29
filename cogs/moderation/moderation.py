"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import asyncio
import discord
import typing

from discord.ext import commands
from discord import Embed, Message, Member, HTTPException
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType, CheckFailure, BotMissingPermissions
from typing import Union

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext
from library.tools import human_timedelta, parse_eta, ratelimiter
from library.utilities.convertors.role import Role

async def strip_dangerous_roles(member: discord.Member, reason):
    """
    Removes all roles with dangerous permissions from a member.
    """

    DANGEROUS_PERMISSIONS = {
        'administrator',
        'manage_guild',
        'manage_roles',
        'manage_channels',
        'manage_messages',
        'manage_webhooks',
        'manage_nicknames',
        'moderate_members',
        'kick_members',
        'ban_members',
        'mention_everyone',
        'move_members',
        'deafen_members',
        'mute_members',
        'priority_speaker',
    }
    
    removed_roles = []
    kept_roles = []
    
    for role in member.roles:
        if role.is_default() or (role.managed and role == member.top_role):
            kept_roles.append(role)
            continue
            
        has_dangerous = any(
            getattr(role.permissions, perm, False)
            for perm in DANGEROUS_PERMISSIONS
        )
        
        if has_dangerous:
            removed_roles.append(role)
        else:
            kept_roles.append(role)
    
    if removed_roles:
        try:
            await member.remove_roles(*removed_roles, reason=reason)
        except discord.Forbidden:
            raise BotMissingPermissions(["manage_roles"])
        except discord.HTTPException as e:
            raise CheckFailure(f"Failed to remove roles for: {member.name} ({member.id})")
    
    return removed_roles, kept_roles

class Moderation(Cog, name="Moderation"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot


    @Cog.listener("on_member_join")
    async def auto_hardban(self, member: discord.Member):

        try:
            user = await self.bot.db.fetchrow(
                """
                SELECT user_id FROM hardbans
                WHERE guild_id = $1 AND user_id = $2
                """,
                member.guild.id, member.id
            )
            if not user:
                return
            
            await member.ban(
                reason=(
                    f"Banned due to Hardban Issued by an Antinuke Admin."
                )
            )

        except Exception as error:
            return


    @Cog.listener("on_member_join")
    async def autorole_add(self, member: discord.Member):
        """
        Automatically adds configured roles to new members when they join.
        """
        try:
            # Fetch autorole configuration for this guild
            query = "SELECT role_id FROM autorole WHERE guild_id = $1;"
            roles = await self.bot.db.fetchval(query, member.guild.id)
            
            if not roles:
                return
                
            roles_to_add = []
            for role_id in roles:
                try:
                    role = member.guild.get_role(role_id)
                except:
                    return
                if not role:
                    return
                if role in member.roles:
                    return
                if role:
                    roles_to_add.append(role)
            
            if roles_to_add:
                if retry_after := ratelimiter(bucket="meow:bucket", key=role.guild, rate=2, per=5):
                    try:
                        return
                    except discord.HTTPException:
                        pass
                    return

                if retry_after:
                    print(f"Ratelimited leaderboard update for guild {role.guild.id}. Retrying in {retry_after:.2f} seconds.")
                    return
                
                return 
                
                await member.add_roles(*roles_to_add, reason="Autorole")
                
        except Exception as e:
            print(f"Error in autorole: {e}")

        if not member:
            return await ctx.send_help()
        



    @command(
        name='kick',
        usage='<member> (reason)',
        example='@ozu spamming images',
        aliases=["k"]
    )
    @commands.has_permissions(kick_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def kick(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> None:
        """
        Kick a member from the server
        """

        if not member:
            return await ctx.send_help()

        if member.id == ctx.author.id:
            return await ctx.deny("You can't kick yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't kick me.")
        
        if member.top_role >= ctx.author.top_role:
            return await ctx.deny("You can't kick someone with a higher or equal role.")
        
        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot kick **vital** developers.")
        
        if member.id in config.admin_ids:
            return await ctx.deny("You cannot kick **vital** staff.")
        

        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't kick a member that is pending.")
            
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await member.kick(reason=x)
            await ctx.send(embed=Embed(description=f"**{member}** has been kicked."))

    @command(
        name='ban',
        usage='<member> (reason)',
        example='@ozu spamming',
        aliases=['b']
    )
    @has_permissions(ban_members=True)
    @cooldown(1, 5, BucketType.user)
    async def ban(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> None:
        """
        Ban a member from the server
        """
        if not member:
            return await ctx.send_help()

        # Standard permission checks 
        if member.id == ctx.author.id:
            return await ctx.deny("You can't ban yourself.")
        
        if member.id == self.bot.user.id:
            return await ctx.deny("You can't ban me.")
        
        if member.top_role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.deny("You can't ban someone with a higher or equal role.")

        if member.id in self.bot.owner_ids:
            return await ctx.deny("You cannot ban vital developers.")
        
        if member.id in config.admin_ids:
            return await ctx.deny("You cannot ban vital staff members.")

        # Check if member is in guild and not pending
        if member in ctx.guild.members:
            if member.pending:
                return await ctx.deny("You can't ban a member that is pending verification.")
            
            try:
                x = f"Vital Moderation: {ctx.author} ({ctx.author.id}): {reason}"
                await member.ban(reason=x, delete_message_days=0)
                
                embed = Embed(
                    color=config.Color.approve,
                    description=f"{config.Emote.approve} Successfully banned {member.mention}"
                )
                embed.set_footer(text=f"User ID: {member.id}")
                
                return await ctx.send(embed=embed)
                
            except discord.Forbidden:
                return await ctx.deny("I don't have permission to ban that member.")
            except discord.HTTPException as e:
                return await ctx.deny(f"Failed to ban member: {e}")

    @command(
        name='unban',
        usage='<user_id> (reason)',
        example='123456789012345678 no reason',
        aliases=['ub']
    )
    @commands.has_permissions(ban_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unban(self, ctx: VitalContext, user_id: int = None, *, reason: str = "No reason provided.") -> None:
        """
        Unban a member from the server
        """

        if not user_id:
            return await ctx.send_help()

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
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await ctx.guild.unban(user, reason=x)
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
    async def massunban(self, ctx: VitalContext, *, reason: str = "No reason provided.") -> discord.Message:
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
                x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
                await ctx.guild.unban(user, reason=x)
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
        example='@ozu 1h spamming',
        aliases=['tm', "to"]
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def timeout(self, ctx: VitalContext, member: Member = None, duration: str  = None, *, reason: str = "No reason provided") -> discord.Message:
        """
        Timeout a member from the server.
        """

        if not member:
            return await ctx.send_help()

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
            
            if not duration:
                duration = "10m"
            
            try:
                eta = parse_eta(duration)
            except ValueError:
                return await ctx.deny("Invalid duration.")

            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            await member.timeout(eta, reason=x)
            await ctx.send(embed=Embed(description=f"**{member}** has been timed out for {duration}."))

    @command(
        name='untimeout',
        usage='<member> (reason)',
        example='@ozu feeling generous',
        aliases=['ut', 'uto']
    )
    @commands.has_permissions(moderate_members=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def untimeout(self, ctx: VitalContext, member: Member = None, *, reason: str = "No reason provided.") -> discord.Message:
        """
        Untimeout a member from the server
        """

        if not member:
            return await ctx.send_help()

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
            
            x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
            
            await member.timeout(None, reason=x)
            await ctx.send(embed=Embed(description=f"**{member}** has been untimed out."))

    @group(
        name='purge',
        usage='<amount> (reason)',
        example='100 meow',
        invoke_without_command=True
    )
    @has_permissions(manage_messages=True)
    @cooldown(1, 5, commands.BucketType.channel)
    async def purge(self, ctx: VitalContext, amount: int, *, reason: str = "No reason provided.") -> None:
        """
        Purge messages from the channel
        """

        if not amount:
            return await ctx.send_help()
        
        if amount > 100:
            return await ctx.deny("You can only purge up to **100** messages at a time.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        deleted = await ctx.channel.purge(limit=amount + 1, reason=x)
        await ctx.send(embed=Embed(description=f"Purged {len(deleted)} messages."), delete_after=5)

    @purge.command(
        name="member",
        usage="<member> (amount) (reason)",
        example="@ozu 10 meow",
        aliases=["m"]
    )
    async def purge_member(
        self,
        ctx: VitalContext,
        member: discord.Member | Member = None,
        amount: int = 10,
        *,
        reason: str = "No reason provided."
    ):
        """
        Purge messages from a specified member.
        """

        if not member:
            return await ctx.send_help()

        if amount > 100:
            return await ctx.deny("You can only purge up to **100** messages at a time.")

        reason = f"Vital Moderation: {ctx.author} ({ctx.author.id}) — {reason}"

        def is_target_user(msg: discord.Message):
            return msg.author.id == member.id

        try:
            deleted = await ctx.channel.purge(limit=100, check=is_target_user, reason=reason)
            deleted = deleted[:amount]
            count = len(deleted)

            await ctx.approve(
                f"Successfully purged **{count}** messages from {member.mention}.",
                delete_after=5
            )

        except discord.Forbidden:
            await ctx.deny("I don't have permission to delete messages in this channel.")
        except discord.HTTPException as e:
            await ctx.deny(f"An error occurred while purging: `{e}`")

    @command(
        name='lock',
        usage='<channel> (reason)',
        example='#general too much spam',
        aliases=['l']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def lock(self, ctx: VitalContext, channel: discord.TextChannel = None, reason: str = "No reason provided.") -> None:
        """
        Lock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=False, reason=x)
        await ctx.send(embed=Embed(description=f"**{channel}** has been locked."))

    @command(
        name='unlock',
        usage='<channel> (reason)',
        example='#general no more spam',
        aliases=['ul']
    )
    @commands.has_permissions(manage_channels=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unlock(self, ctx: VitalContext, channel: discord.TextChannel = None, *, reason: str = "No reason provided.") -> None:
        """
        Unlock a channel for everyone except the bot
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
        
        await channel.set_permissions(ctx.guild.default_role, send_messages=True, reason=x)
        await ctx.send(embed=Embed(description=f"**{channel}** has been unlocked."))
    
    @group(
        name='role',
        usage='<member> <role(s)> (reason)',
        example='@ozu owners @developers',
        aliases=['r'],
        invoke_without_command=True,
        information={
            "note": "Multiple Roles Allowed"
        }
    )
    @has_permissions(manage_roles=True)
    @cooldown(1, 2.5, commands.BucketType.user)
    async def role(self, ctx: VitalContext, member: discord.Member = None, roles: Greedy[Union[discord.Role | Role]] = None, *, reason: str = "No reason provided.") -> None:
        """
        Add or remove roles from a member.
        """
        if not member:
            return await ctx.send_help()
        
        check = 0
        for role in roles:
            check += 1
            if role.position >= ctx.author.top_role.position:
                return await ctx.deny(f"You cannot manage the {role.mention} role as it is higher than or equal to your highest role.")
            if check > 1:
                return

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
                await member.remove_roles(role, reason=x)
                removed.append(role)

        for role in resolved_roles:
            if role not in member.roles and role not in removed:
                x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"
                await member.add_roles(role, reason=x)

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
    async def delete_role(self, ctx: VitalContext, role: discord.Role, reason: str = "No reason provided.") -> None:
        """
        Delete a role from the server.
        """

        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"

        if ctx.guild.me.top_role <= ctx.author.top_role:
            return await ctx.deny("You can't delete a role with a higher or equal role.")

        if role == ctx.guild.default_role:
            return await ctx.deny("You can't delete the @everyone role.")
        
        if role == ctx.guild.default_role:
            return await ctx.deny("You can't edit the @everyone role.")

        await role.delete(reason=x)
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
        aliases=['n', 'editname']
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
        aliases=['c', 'editcolor']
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
        aliases=['h', 'edithoist']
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

    @role.command(
        name="icon",
        usage="<role> (url|'none')",
        example="@admin https://... or @admin none",
        aliases=['editicon'],
        information={
            "note": "Attachments Available"
        }
    )
    @commands.has_permissions(manage_roles=True)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def role_icon(self, ctx: VitalContext, role: discord.Role = None, url: str = None):
        """
        Add or Remove the role icon from a role.
        """

        if "ROLE_ICONS" not in ctx.guild.features:
            return await ctx.warn("This guild **does not** have the role icons feature.")

        if not role:
            return await ctx.send_help()

        if not url:
            if ctx.message.attachments:
                url = ctx.message.attachments[0].url
            else:
                return await ctx.warn("You must provide an image URL, attach an image, or type 'none' to remove the icon.")

        if url.lower() in ("none", "remove", "clear"):
            try:
                await role.edit(display_icon=None)
            except Exception as e:
                return await ctx.warn(f"Failed to remove the icon from {role.mention}! Error: {e}")

            return await ctx.approve("Removed the role icon successfully.")

        try:
            async with self.bot.session.get(url) as resp:
                if resp.status != 200:
                    return await ctx.warn("Failed to download the image.")
                data = await resp.read()

            await role.edit(display_icon=data)
        except Exception as e:
            return await ctx.warn(f"Failed to set the icon for {role.mention}! Error: {e}")

        await ctx.approve("Set the role icon to the provided image.")

    @command(
        name='nuke',
        usage='<channel>',
        example='general',
        aliases=['n']
    )
    @has_permissions(manage_channels=True)
    @cooldown(1, 5, commands.BucketType.user)
    async def nuke(self, ctx: VitalContext, channel: discord.TextChannel = None) -> None:
        """
        Nuke a channel by deleting and recreating it.
        """

        if channel is None:
            channel = ctx.channel
        
        if channel.permissions_for(ctx.guild.me).manage_channels is False:
            return await ctx.deny("I don't have permission to manage channels.")
        get_category = channel.category
        
        await channel.delete(reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).")
        channel = await channel.clone(category=get_category or None, reason=f"Vital Moderation: Nuked by {ctx.author.name} ({ctx.author.id}).")
        await asyncio.sleep(0.01)
        await channel.send("first")

    @group(
        name='fakepermissions',
        usage='(subcommand) (args)',
        example='grant @ozu ban_members',
        aliases=['fp', 'fakepermission', 'fakeperms'],
        invoke_without_command=True
    )
    async def fakepermissions(self, ctx: VitalContext):
        """
        Set up fake permissions for role through the bot!
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        return await ctx.send_help()

    @fakepermissions.command(
        name='grant',
        usage="<role/member> <permission>",
        example="@ozu ban_members",
        aliases=['create', 'add']
    )
    async def fakepermissions_grant(self, ctx: VitalContext, target: Role, permission: str):
        """
        Grant a fake permission to a role
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission:
            perm = permission.replace(" ", "_")
            permission = perm.lower()

        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        if permission == 'administrator':
            return await ctx.warn('Cannot bind `administrator` permission to a role.')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, target.id, permission
        )
        
        if existing:
            if existing[0]['granted']:
                return await ctx.warn(f'The role **already has** the fake permission `{permission}`')
            else:
                await self.bot.db.execute(
                    'UPDATE fake_permissions SET granted = true WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
                    ctx.guild.id, target.id, permission
                )
        else:
            await self.bot.db.execute(
                'INSERT INTO fake_permissions (guild_id, role_id, permission, granted) VALUES ($1, $2, $3, true)',
                ctx.guild.id, target.id, permission
            )

        self.bot.cache.fakepermissions.setdefault(ctx.guild.id, {}).setdefault(target.id, set()).add(permission)

        return await ctx.approve(f'Successfully **granted** the fake permission `{permission}` to {target.mention}')

    @fakepermissions.command(
        name='deny',
        usage="<role> <permission>",
        example="@mod administrator",
        aliases=['forbid']
    )
    async def fakepermissions_deny(self, ctx: VitalContext, role: typing.Union[discord.Role, discord.Member], permission: str):
        """
        Deny a permission to a role
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission:
            perm = permission.replace(" ", "_")
            permission = perm.lower()

        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )
        
        if existing:
            if not existing[0]['granted']:
                return await ctx.warn(f'The role is **already denied** the permission `{permission}`')
            else:
                await self.bot.db.execute(
                    'UPDATE fake_permissions SET granted = false WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
                    ctx.guild.id, role.id, permission
                )
        else:
            await self.bot.db.execute(
                'INSERT INTO fake_permissions (guild_id, role_id, permission, granted) VALUES ($1, $2, $3, false)',
                ctx.guild.id, role.id, permission
            )

        self.bot.cache.fakepermissions.setdefault(ctx.guild.id, {}).setdefault(role.id, {}).add(f"deny_{permission}")

        return await ctx.approve(f'Successfully **denied** the permission `{permission}` to {role.mention}')

    @fakepermissions.command(
        name='remove',
        usage='(role) (permission)',
        example='@mod ban_members',
        aliases=['delete', 'del']
    )
    async def fakepermissions_remove(self, ctx: VitalContext, role: typing.Union[discord.Role, str], permission: str):
        """
        Remove a fake permission from a role (both granted and denied)
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        if permission not in discord.Permissions.VALID_FLAGS:
            return await ctx.warn('Please provide a **valid** permission')

        existing = await self.bot.db.fetch(
            'SELECT permission, granted FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )
        
        if not existing:
            return await ctx.warn(f'That role **has no settings** for the permission `{permission}`')

        await self.bot.db.execute(
            'DELETE FROM fake_permissions WHERE guild_id = $1 AND role_id = $2 AND permission = $3',
            ctx.guild.id, role.id, permission
        )

        if ctx.guild.id in self.bot.cache.fakepermissions and role.id in self.bot.cache.fakepermissions[ctx.guild.id]:
            self.bot.cache.fakepermissions[ctx.guild.id][role.id].discard(permission)
            self.bot.cache.fakepermissions[ctx.guild.id][role.id].discard(f"deny_{permission}")

        return await ctx.approve(f'Successfully **removed** all settings for the `{permission}` permission from {role.mention}')

    @fakepermissions.command(
        name='clear'
    )
    async def fakepermissions_clear(self, ctx: VitalContext):
        """
        Clear all fake permissions in the server
        """
        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        await self.bot.db.execute('DELETE FROM fake_permissions WHERE guild_id = $1', ctx.guild.id)
        self.bot.cache.fakepermissions.pop(ctx.guild.id, None)
        return await ctx.approve('Successfully **cleared** all fake permissions in this server')
    
    @fakepermissions.command(
        name='list',
        aliases=['show']
    )
    async def fakepermissions_list(self, ctx: VitalContext):
        """
        View the list of roles/users with fake permissions in the server
        """

        if ctx.author.id != ctx.guild.owner.id:
            return await ctx.warn("You're missing permissions: `Server Owner`")
        
        permissions_data = await self.bot.db.fetch(
            'SELECT role_id, permission, granted FROM fake_permissions WHERE guild_id = $1',
            ctx.guild.id
        )

        if not permissions_data:
            return await ctx.warn("There aren't any **fake permissions** in this server")

        roles_permissions = {}
        for row in permissions_data:
            status = "granted" if row['granted'] else "denied"
            roles_permissions.setdefault(row['role_id'], {"granted": [], "denied": []})
            roles_permissions[row['role_id']][status].append(row['permission'])

        lines = []
        for role_id, perms in roles_permissions.items():
            role = ctx.guild.get_role(role_id)
            if role:
                granted_perms = f"{config.Emote.approve} `{', '.join(perms['granted'])}`" if perms['granted'] else ""
                denied_perms = f"{config.Emote.deny} `{', '.join(perms['denied'])}`" if perms['denied'] else ""
                perm_text = "\n".join(filter(None, [granted_perms, denied_perms]))
                lines.append(f"{role.mention} (`{role.id}`)\n{perm_text}")

        if not lines:
            return await ctx.warn("No **fake permissions** are set")

        embed = discord.Embed(
            color=config.Color.info,
            title=f'Fake Permissions in {ctx.guild.name}',
            description="\n\n".join(lines)
        )

        return await ctx.paginate([embed])
    
    @Cog.listener()
    async def on_member_join(self, member: discord.Member):
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            member.guild.id,
        )
        
        if not row or not row["role_id"]:
            return
            
        role_ids = row["role_id"]
        roles_to_add = []

        for role_id in role_ids:
            role = member.guild.get_role(role_id)
            if role:
                roles_to_add.append(role)

        if not roles_to_add:
            return
            
        try:
            await member.add_roles(*roles_to_add, reason=f"Vital Moderation: Autorole added to {member} ({member.id})")
        except discord.Forbidden:
            pass
        except discord.HTTPException:
            pass
    
    @group(
        name="autorole",
        usage="(subcommand) <args>",
        example="add @mod",
        invoke_without_command=True,
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole(self, ctx: VitalContext) -> Message:
        """
        Set up autoroles for the server
        """
        return await ctx.send_help()

    @autorole.command(
        name="add",
        usage="(roles...)",
        example="@mod @member @newbie",
        aliases=["create", "set"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_add(self, ctx: VitalContext, roles: commands.Greedy[typing.Union[discord.Role, str]]) -> Message:
        """
        Add roles to the autorole list
        """
        if not roles:
            return await ctx.warn("Please provide at least one role")

        resolved_roles = []
        for role in roles:
            if isinstance(role, str):
                role = ctx.find_role(role)
                if not role:
                    continue
            resolved_roles.append(role)

        if not resolved_roles:
            return await ctx.warn("No valid roles were provided")

        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )
        current_ids = row["role_id"] if row and row["role_id"] else []

        new_ids = list(set(current_ids + [r.id for r in resolved_roles if r.id not in current_ids]))
        added_roles = [r for r in resolved_roles if r.id not in current_ids]

        if not added_roles:
            return await ctx.warn("All provided roles are **already** in the autorole list")

        await self.bot.db.execute(
            """
            INSERT INTO autorole (guild_id, role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id)
            DO UPDATE SET role_id = $2;
            """,
            ctx.guild.id,
            new_ids,
        )

        roles_text = ", ".join(role.mention for role in added_roles)
        return await ctx.approve(f"Added {roles_text} to the **autorole** list")


    @autorole.command(
        name="remove",
        usage="(roles...)",
        example="@mod @member @newbie",
        aliases=["delete", "del"],
    )
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_remove(self, ctx: VitalContext, roles: commands.Greedy[typing.Union[discord.Role, str]]) -> Message:
        """
        Remove roles from the autorole list
        """
        if not roles:
            return await ctx.warn("Please provide at least one role")

        removed_roles = []
        for role in roles:
            if isinstance(role, str):
                role = ctx.find_role(role)
                if role is None:
                    continue

            result = await self.bot.db.fetchval(
                """
                UPDATE autorole
                SET role_id = array_remove(role_id, $2)
                WHERE guild_id = $1 AND $2 = ANY(role_id)
                RETURNING $2;
                """,
                ctx.guild.id,
                role.id
            )

            if result:
                removed_roles.append(role)

        if not removed_roles:
            return await ctx.warn("No valid roles were provided or they weren't autoroles")

        roles_text = ", ".join(role.mention for role in removed_roles)
        return await ctx.approve(f"Removed {roles_text} from the **autorole** list")

    @autorole.command(
        name="list",
        aliases=["view", "show"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_list(self, ctx: VitalContext) -> Message:
        """
        View all autoroles in the server
        """
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )

        if not row or not row["role_id"]:
            return await ctx.warn("No **autoroles** are set")

        roles = []
        for role_id in row["role_id"]:
            role = ctx.guild.get_role(role_id)
            if role:
                roles.append(f"{role.mention} (`{role.id}`)")

        if not roles:
            return await ctx.warn("No **autoroles** are set")

        return await ctx.paginate(
            Embed(
                title="Autoroles",
                description="\n".join(roles),
            )
        )

    @autorole.command(
        name="clear",
        aliases=["deleteall", "delall"],
    )
    @commands.has_permissions(manage_guild=True, manage_roles=True)
    async def autorole_clear(self, ctx: VitalContext) -> Message:
        """
        Clear all autoroles in the server
        """
        await self.bot.db.execute(
            "DELETE FROM autorole WHERE guild_id = $1;",
            ctx.guild.id,
        )

        return await ctx.approve("Cleared all **autoroles** in the server")
    
    @command(
        name='stripstaff',
        usage="<member> (reason)",
        example="@ozu dar said so",
        aliases=['strip']
    )
    @has_permissions(administrator=True)
    @cooldown(1, 2.5, BucketType.user)
    async def stripstaff(self, ctx: VitalContext, member: Union[discord.Member | Member], *, reason: str = "No reason provided."):
        """
        Strip all permissions from a member.
        """ 

        if not member:
            return await ctx.send_help()
        
        x = f"Vital Moderation: {ctx.author.name} ({ctx.author.id}): {reason}"

        try:
            await strip_dangerous_roles(member, reason=x)
        except:
            return await ctx.warn(f"Failed to remove permissions from {member.mention}.")
        
        await ctx.approve(f"Removed Dangerous Permissions from: {member.mention}.")


    @commands.command(
        name='massuntimeout',
        usage="(reason)",
        example="dar said so",
        aliases=['muto']
    )
    @has_permissions(manage_guild=True)
    async def massuntimeout(self, ctx: VitalContext, *, reason: str = "No reason provided"):
        """
        Untimeout everyone in the server.
        """

        if ctx.author.get_role(1369844667444625479):

            await ctx.message.add_reaction("✅")

            try:
                confirmation_message = await ctx.send(
                    "Are you sure you want to untimeout **everyone** in this server? (yes/no)"
                )

                def check(message):
                    return message.author == ctx.author and message.channel == ctx.channel and message.content.lower() in ["yes", "no"]

                try:
                    confirmation = await self.bot.wait_for("message", timeout=30.0, check=check)
                except asyncio.TimeoutError:
                    try:
                        await confirmation_message.edit(content="Confirmation timed out.")
                    except discord.NotFound:
                        await ctx.send("Confirmation timed out.")
                    return

                if confirmation.content.lower() != "yes":
                    try:
                        await confirmation_message.edit(content="Untimeout cancelled.")
                    except discord.NotFound:
                        await ctx.send("Untimeout cancelled.")
                    return

                try:
                    await confirmation_message.edit(content="Untimeouting members...")
                except discord.NotFound:
                    confirmation_message = await ctx.send("Untimeouting members...")

                untimeouted_count = 0
                failed_count = 0
                total_members = len(ctx.guild.members)

                for member in ctx.guild.members:
                    if member.is_timed_out():
                        try:
                            await member.edit(timed_out_until=None, reason=reason)
                            untimeouted_count += 1 
                        except (discord.Forbidden, discord.HTTPException):
                            failed_count += 1

                if untimeouted_count == 0:
                    return await confirmation_message.edit(
                        content=None,
                        embed=discord.Embed(
                            color=config.Color.deny,
                            description=f"{config.Emote.deny} {ctx.author.mention}: There are no member's timed out."
                        )
                    )
                
                final_message = f"Untimeouted {untimeouted_count}/{total_members} members."
                if failed_count:
                    final_message += f"\nFailed to untimeout {failed_count} members due to missing permissions."

                try:
                    await confirmation_message.edit(content=final_message)
                except discord.NotFound:
                    await ctx.send(final_message)

            except Exception as e:
                await ctx.send(f"An error occurred: {str(e)}")

        else:
            return await ctx.warn(
                "You do not have an owner role."
            )