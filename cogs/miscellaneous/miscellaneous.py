"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
import re
import asyncio
import io
import random
import asyncpg

from datetime import timedelta
from discord.ext import commands, tasks
from discord.ext.commands import Cog, command, group, cooldown, BucketType, has_permissions, CheckFailure, Command, Group
from discord import Embed
from time import time, monotonic
from discord.utils import format_dt, utcnow
import datetime
from datetime import timezone
from typing import Union, List, Optional


from discord.ui import View, Button
from discord import ButtonStyle



from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools import human_timedelta, shorten, format_duration, parse_eta, ratelimiter

from library import config

class LinkView(View):
    def __init__(self):
        super().__init__()
        # Add a button with your link
        self.add_item(Button(
            style=ButtonStyle.link,
            label="Join VC",  # Text shown on the button
            url="https://discord.gg/KbdNHuYeRF"  # Your link here
        ))

class Miscellaneous(Cog, name="Miscellaneous"):
    def __init__(
        self: "Miscellaneous",
        bot: VitalSuper
    ) -> None:
        self.bot: VitalSuper = bot
        self.delete_snipe_task.start()
        self.check_giveaways.start()
        self.moving_members = {}
        self.cooldowns = {}
        self.message_queue = asyncio.Queue()  # Queue of messages to process
        self.processing = False
        self.processing_lock = asyncio.Lock() # Ensure only one processing loop is running
        
    def cog_unload(self):
        self.check_giveaways.cancel()
        
    @Cog.listener("on_member_join")
    async def welcome_message(self, member: discord.Member):

        if member.guild.id == 1369108084953452574:

            channel = member.guild.get_channel(1383760515842707507)
            if not channel:
                return
            
            embed = discord.Embed(
                color=config.Color.default,
                title=f"Welcome to {member.guild.name}",
                description=(
                    "<a:009rock:1371100864105939025>・Checkout https://discord.com/channels/1369108084953452574/1383826645508558888 to get roles\n"
                    "<a:03dance:1371100873941454848>・Put **/late** in status for Picture & Screenshare roles.\n"
                    "<a:009jump:1371100854265974794>・Join [VC](https://discord.gg/zdqrUmxr2X) and chill!."
                )
            ).set_footer(
                text="/late in status = stream & cam perms",
                icon_url=member.guild.icon
            ).set_thumbnail(
                url=member.display_avatar
            )

            await channel.send(
                content=f"{member.mention}",
                embed=embed,
                view=LinkView()
            )


    @Cog.listener("on_message")
    async def auto_heart(self, message: discord.Message) -> None:
        if message and message.channel.id == 1372110345325252638:
            try:
                await message.add_reaction("<:12_PinkBow:1372568687487483948>")
            except discord.errors.Forbidden:
                # Handle case where bot doesn't have permission to react
                pass

    @command(
        name="botinfo",
        aliases=["system", "bi"]
    )
    async def botinfo(self, ctx: VitalContext):
        """
        View information about vital.
        """

        return await ctx.send("go away!")
    
    @command(
        name="poop"
    )
    @cooldown(1, 5, BucketType.guild)
    async def poop(self, ctx: VitalContext):
        """
        someone asked for this in chat.
        """

        return await ctx.send("💩")

    @group(
        name="giveaway",
        usage="<subcommand> (args)",
        example="start 10m 1 True True $10 nitro",
        aliases=['giveaways', 'g', 'gw'],
        invoke_without_command=True,
    )
    async def giveaway(self, ctx: VitalContext):
        """
        Start a giveaway in your server.
        """
        if ctx.invoked_subcommand is None:
            await ctx.send_help()

    @giveaway.command(
        name="start",
        usage="<duration> <winners> vanity(true/false) voice(true/false) <prize>",
        example="10m 1 True True $10 nitro",
        aliases=['s'],
    )
    @has_permissions(manage_guild=True)
    @cooldown(1, 10, BucketType.guild)
    async def giveaway_start(
        self, ctx: VitalContext,
        duration: str,
        winners: int,
        repping_vanity: Optional[bool] = False,
        in_voice_channel: Optional[bool] = False,
        *,
        prize: str
        ):
        """
        Start a giveaway with optional repping vanity and VC requirements.
        """

        channel = ctx.channel

        if winners <= 0 or not prize:
            return await ctx.send_help()

        try:
            duration_delta = parse_eta(duration)
        except Exception:
            return await ctx.send("Invalid duration format. Use something like `10m`, `2h`, `1d`.")

        end_time = utcnow() + duration_delta
        current_time_str = utcnow().strftime("Today at %I:%M %p")

        description_lines = [
            "React with 🎉 to enter the giveaway.",
            f"**Ends**: {format_dt(end_time, 'f')} ({format_dt(end_time, 'R')})",
            f"**Winners**: {winners}",
            f"**Hosted by**: {ctx.author.mention}",
            f"**Entries**: 0"
        ]

        if repping_vanity:
            description_lines.append(f"**Requirement**: Must be boosting or repping the {ctx.guild.name}'s vanity to be eligible.")
        if in_voice_channel:
            description_lines.append("**Requirement**: Must be in a voice channel to be eligible.")

        embed = discord.Embed(
            title=f"{shorten(prize, 30)}",
            description="\n".join(description_lines),
            color=config.Color.default
        )
        embed.set_footer(text=f"{current_time_str}")

        message = await channel.send(embed=embed)
        await message.add_reaction("🎉")

        await self.bot.db.execute(
            """
            INSERT INTO giveaways (guild_id, channel_id, message_id, prize, winners, end_time, repping_vanity, in_voice_channel, is_ended, is_cancelled)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, FALSE, FALSE)
            """,
            ctx.guild.id, channel.id, message.id, prize, winners, end_time, repping_vanity, in_voice_channel
        )

        await ctx.send(f"Giveaway created in {channel.mention}!")

    @giveaway.command(
        name="reroll",
        usage="(message id)",
        example="13684076293...",
        aliases=['r'],
    )
    @has_permissions(manage_guild=True)
    @cooldown(1, 2.5, BucketType.guild)
    async def giveaway_reroll(self, ctx: VitalContext, message_id: Optional[int] = None):  # Changed argument type
        """
        Reroll a giveaway to pick new winners.
        """

        channel = ctx.channel  # Get the current channel

        if message_id is None:
            # Find the most recent giveaway in this channel
            giveaway = await self.bot.db.fetchrow(
                "SELECT * FROM giveaways WHERE channel_id = $1 AND is_cancelled = FALSE ORDER BY end_time DESC LIMIT 1", #is_ended does not matter
                channel.id
            )
            if not giveaway:
                return await ctx.send("No active giveaways found in this channel.")
            message_id = giveaway["message_id"]  # Use the message ID from the DB.
        else:
            giveaway = await self.bot.db.fetchrow("SELECT * FROM giveaways WHERE message_id = $1 AND is_cancelled = FALSE", message_id) #is_ended does not matter
            if not giveaway:
                return await ctx.send("Giveaway not found or has already cancelled.")

        repping_vanity = giveaway["repping_vanity"] #Get repping_vanity requirement from database
        in_voice_channel_required = giveaway["in_voice_channel"]  # Get voice channel requirement from the database

        try:
            message = await channel.fetch_message(message_id)
        except discord.NotFound:
            return await ctx.send("Giveaway message not found.")

        reaction = discord.utils.get(message.reactions, emoji="🎉")
        if not reaction:
            return await ctx.send("🎉 reaction not found on the giveaway message.")

        users: List[discord.User] = []  # Type hint for users
        async for user in reaction.users():
            if user.id != self.bot.user.id:
                users.append(user)

        if not users:
            return await ctx.send("No one entered the giveaway.")

        valid_users: List[discord.User] = users[:]
        if repping_vanity:
            valid_users = []
            for user in users:
                try:
                    member = await ctx.guild.fetch_member(user.id) 
                    if member:
                      if member.premium_since:
                          valid_users.append(user)
                          continue
                      if ctx.guild.vanity_url:
                          vanity_code = ctx.guild.vanity_url[8:] if ctx.guild.vanity_url else None

                          for activity in member.activities:
                              if isinstance(activity, discord.CustomActivity) and activity.name and (channel.guild.vanity_url.lower() in activity.name.lower() or (vanity_code and vanity_code in activity.name.lower())):
                                  valid_users.append(user)
                                  break
                except discord.NotFound:
                    pass

            if not valid_users:
                return await ctx.send("No eligible users entered the giveaway (vanity rep or boost requirement).")

        eligible_users: List[discord.User] = valid_users[:]
        if in_voice_channel_required:
            eligible_users = []
            for user in valid_users:
                try:
                    member = await ctx.guild.fetch_member(user.id)
                    if member and member.voice and member.voice.channel:
                      eligible_users.append(user)
                except discord.NotFound:
                    pass

            if not eligible_users:
                return await ctx.send("No eligible users entered the giveaway (voice channel requirement).")

        users = eligible_users

        winners_count = giveaway["winners"]
        if len(users) < winners_count:
            winners_count = len(users)

        previous_winners: List[discord.Member] = list(message.mentions)

        winners: List[discord.User] = []

        available_users = users[:]

        for _ in range(winners_count):
            if not available_users:
                break

            winner = random.choice(available_users)
            while winner in previous_winners and len(available_users) > 1:
                available_users.remove(winner)
                if not available_users:
                  break
                winner = random.choice(available_users)

            if not available_users:
              break

            winners.append(winner)

            if winner in available_users:
              available_users.remove(winner)

        if not winners:
            return await ctx.send("No eligible users available to reroll.")

        winners_mention = ", ".join(winner.mention for winner in winners)

        old_embed = message.embeds[0]

        new_embed = discord.Embed(
                title=old_embed.title,
                description=old_embed.description,
            )

        new_embed.set_footer(text=f"Giveaway ended • {old_embed.footer.text.split('•')[1] if '•' in old_embed.footer.text else ''}")

        desc_lines = new_embed.description.split('\n')
        updated_desc_lines = []

        for line in desc_lines:
            if line.startswith("React with 🎉"):
                updated_desc_lines.append("Giveaway ended! 🎊")
            elif line.startswith("**Ends**:"):
                updated_desc_lines.append(f"**Ended**: {format_dt(utcnow(), 'R')}")
            else:
                updated_desc_lines.append(line)

        updated_desc_lines.append(f"\n**Winners**: {winners_mention}")

        new_embed.description = '\n'.join(updated_desc_lines)

        await message.edit(embed=new_embed)

        for winner in winners:
            await self.bot.db.execute(
                "INSERT INTO giveaway_winners (giveaway_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                giveaway['message_id'], winner.id
            )

        await ctx.send(f"Congratulations to the new winners: {winners_mention} for the **{giveaway['prize']}**!")
        await channel.send(f"Reroll Winners: {winners_mention}")

    @tasks.loop(seconds=1)
    async def check_giveaways(self):
        """Check for expired giveaways and select winners"""
        now = utcnow()

        expired_giveaways = await self.bot.db.fetch(
            """
            SELECT guild_id, channel_id, message_id, prize, winners, repping_vanity, in_voice_channel
            FROM giveaways
            WHERE end_time <= $1
            AND is_ended = false
            AND is_cancelled = false
            """,
            now
        )

        for giveaway in expired_giveaways:
            await self.end_giveaway(giveaway)

    @check_giveaways.before_loop
    async def before_check_giveaways(self):
        """Wait until the bot is ready before starting the task"""
        await self.bot.wait_until_ready()

    async def end_giveaway(self, giveaway):
        """End a giveaway and select winners"""
        try:
            channel = self.bot.get_channel(giveaway['channel_id'])
            if not channel:
                channel = await self.bot.fetch_channel(giveaway['channel_id'])

            message = await channel.fetch_message(giveaway['message_id'])

            reaction = discord.utils.get(message.reactions, emoji="🎉")
            users: List[discord.User] = []
            if reaction:
                async for user in reaction.users():
                    if user.id != self.bot.user.id:
                        users.append(user)

            valid_users: List[discord.User] = users[:]
            if giveaway['repping_vanity']:
                valid_users = []
                for user in users:
                    try:
                        member = await channel.guild.fetch_member(user.id)
                        if member:
                            if member.premium_since:
                                valid_users.append(user)
                                continue
                            if channel.guild.vanity_url:
                                 vanity_code = channel.guild.vanity_url[8:] if channel.guild.vanity_url else None

                                 for activity in member.activities:
                                     if isinstance(activity, discord.CustomActivity) and activity.name and (channel.guild.vanity_url.lower() in activity.name.lower() or (vanity_code and vanity_code in activity.name.lower())):
                                         valid_users.append(user)
                                         break
                    except discord.NotFound:
                        pass

            eligible_users: List[discord.User] = valid_users[:]
            if giveaway['in_voice_channel']:
                eligible_users = []
                for user in valid_users:
                    try:
                        if member and member.voice and member.voice.channel:
                            eligible_users.append(user)
                    except discord.NotFound:
                        pass

            entrants = eligible_users  # The final list of valid entrants


            old_embed = message.embeds[0]

            new_embed = discord.Embed(
                title=old_embed.title,
                description=old_embed.description,
            )

            new_embed.set_footer(text=f"Giveaway ended • {old_embed.footer.text.split('•')[1] if '•' in old_embed.footer.text else ''}")
            winner_count = min(giveaway['winners'], len(entrants))

            if len(entrants) == 0:
                winner_text = "No one entered the giveaway or no-one met the requirements.😢"
                winners = []
            else:
                winners = random.sample(entrants, winner_count)
                winner_mentions = [f"<@{winner.id}>" for winner in winners]

                if winner_count == 1:
                    winner_text = f"Winner: {''.join(winner)}"
                else:
                    winner_text = f"Winners: {', '.join(winner_mentions)}"

            desc_lines = new_embed.description.split('\n')
            updated_desc_lines = []

            for line in desc_lines:
                if line.startswith("React with 🎉"):
                    updated_desc_lines.append("Giveaway ended! 🎊")
                elif line.startswith("**Ends**:"):
                    updated_desc_lines.append(f"**Ended**: {format_dt(utcnow(), 'R')}")
                else:
                    updated_desc_lines.append(line)

            updated_desc_lines.append(f"\n**{winner_text}**")

            new_embed.description = '\n'.join(updated_desc_lines)

            await message.edit(embed=new_embed)

            await self.bot.db.execute(
                "UPDATE giveaways SET is_ended = true WHERE message_id = $1",
                giveaway['message_id']
            )

            for winner in winners:
                await self.bot.db.execute(
                    "INSERT INTO giveaway_winners (giveaway_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    giveaway['message_id'], winner.id
                )

            if winners:
                prize = giveaway['prize']
                winner_mentions = [f"<@{winner.id}>" for winner in winners]

                announce_embed = discord.Embed(
                    title="🎉 Giveaway Ended!",
                    description=f"**Prize**: {prize}\n\n**{'Winner' if len(winners) == 1 else 'Winners'}**: <@1370390605443760218>",
                    color=config.Color.approve
                )

                announce_embed.add_field(
                    name="Original Giveaway",
                    value=f"[Jump to giveaway]({message.jump_url})",
                    inline=False
                )

                await channel.send(
                    f"Congratulations <@1370390605443760218>! You won the giveaway for **{prize}**!",
                    embed=announce_embed, delete_after=30
                )

                for winner in winners:
                    try:
                        user = self.bot.get_user(winner.id)
                        if not user:
                            user = await self.bot.fetch_user(winner.id)

                        dm_embed = discord.Embed(
                            title="🎉 You won a giveaway!",
                            description=f"Congratulations! You won the giveaway in {channel.guild.name}!",
                            color=config.Color.approve
                        )

                        dm_embed.add_field(name="Prize", value=prize, inline=False)
                        dm_embed.add_field(
                            name="Giveaway Link",
                            value=f"[Click here to go to the giveaway]({message.jump_url})",
                            inline=False
                        )

                        await user.send(embed=dm_embed)
                    except (discord.Forbidden, discord.HTTPException):
                        pass
            else:
                await channel.send(
                    embed=discord.Embed(
                        title="Giveaway Ended",
                        description=f"No one entered the giveaway for **{giveaway['prize']}** 😢",
                        color=discord.Color.red()
                    )
                )

        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"Error ending giveaway {giveaway['message_id']}: {e}")
            await self.bot.db.execute(
                "UPDATE giveaways SET is_ended = true WHERE message_id = $1",  #Changed id to message_id
                giveaway['message_id']
            )

    @Cog.listener()
    async def on_raw_reaction_add(self, payload):
        """Updates entries count when someone reacts to a giveaway"""
        if payload.user_id == self.bot.user.id:
            return

        channel = self.bot.get_channel(payload.channel_id)
        if not channel:
            return

        try:
            giveaway = await self.bot.db.fetchrow(
                """
                SELECT message_id, repping_vanity, in_voice_channel, prize, winners
                FROM giveaways
                WHERE message_id = $1 AND is_ended = false AND is_cancelled = false
                """,
                payload.message_id
            )
            if not giveaway:
                return

            if payload.emoji.name != "🎉":
                return

            try:
                member = await channel.guild.fetch_member(payload.user_id)
            except discord.NotFound:
                return

            valid_user = True
            if giveaway['repping_vanity']:
                if not member.premium_since:
                    valid_user = False
                if channel.guild.vanity_url:
                  vanity_code = channel.guild.vanity_url[8:] if channel.guild.vanity_url else None #added
                  has_vanity_url = False

                  for activity in member.activities:
                    if isinstance(activity, discord.CustomActivity) and activity.name and (channel.guild.vanity_url.lower() in activity.name.lower() or (vanity_code and vanity_code in activity.name.lower())): #added support
                      has_vanity_url = True
                      break

                  if not has_vanity_url:
                    valid_user = False

            if giveaway['in_voice_channel']:
                if not (member.voice and member.voice.channel):
                    valid_user = False

            if not valid_user:
              return

            message = await channel.fetch_message(payload.message_id)

            if not message:
                return

            await self.bot.db.execute(
                "INSERT INTO giveaway_entries (giveaway_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                payload.message_id, payload.user_id
            )

            users: List[discord.User] = []
            reaction = discord.utils.get(message.reactions, emoji="🎉")

            if reaction:
              async for user in reaction.users():
                if user.id != self.bot.user.id:
                  users.append(user)

            entry_count = len(users)

            embed = message.embeds[0]
            if embed:
                desc_lines = embed.description.split('\n')
                for i, line in enumerate(desc_lines):
                    if line.startswith("**Entries**:"):
                        desc_lines[i] = f"**Entries**: {entry_count:,}"
                        embed.description = '\n'.join(desc_lines)
                        break
                await message.edit(embed=embed)

        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"Error updating giveaway entry count: {e}")


    @Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        """Updates entries count when someone removes their reaction from a giveaway"""

        channel = self.bot.get_channel(payload.channel_id)
        if not channel:
            return

        try:
            giveaway = await self.bot.db.fetchrow(
                """
                SELECT message_id, repping_vanity, in_voice_channel, prize, winners
                FROM giveaways
                WHERE message_id = $1 AND is_ended = false AND is_cancelled = false
                """,
                payload.message_id
            )

            if not giveaway:
                return

            if payload.emoji.name != "🎉":
              return


            message = await channel.fetch_message(payload.message_id)

            if not message:
                return

            await self.bot.db.execute(
                "DELETE FROM giveaway_entries WHERE giveaway_id = $1 AND user_id = $2",
                payload.message_id, payload.user_id
            )

            users: List[discord.User] = []
            reaction = discord.utils.get(message.reactions, emoji="🎉")

            if reaction:
              async for user in reaction.users():
                if user.id != self.bot.user.id:
                  users.append(user)

            entry_count = len(users) #Get new count

            embed = message.embeds[0]
            if embed:
                desc_lines = embed.description.split('\n')
                for i, line in enumerate(desc_lines):
                    if line.startswith("**Entries**:"):
                        desc_lines[i] = f"**Entries**: {entry_count:,}"
                        embed.description = '\n'.join(desc_lines) #Update
                        break
                await message.edit(embed=embed)

        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            print(f"Error updating giveaway entry count: {e}")

    @tasks.loop(hours=2)
    async def delete_snipe_task(self):
        """
        Deletes all snipes from the database every 2 hours.
        """
        
        try:
            await self.bot.db.execute(
                """
                DELETE FROM message_snipe WHERE timestamp < NOW() - INTERVAL '2 hours'
                """
            )
            print("Deleted all snipes older than 2 hours.")
        except Exception as e:
            print(f"An error occurred while deleting snipes: {e}")

    @delete_snipe_task.before_loop
    async def before_delete_snipe_task(self):
        """
        Wait until the bot is ready before starting the task.
        """
        await self.bot.wait_until_ready()

    @Cog.listener("on_message_delete")
    async def snipe_add(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        attachments = []
        if message.attachments:
            attachments = [attachment.url for attachment in message.attachments]

        try:
            await self.bot.db.execute(
                """
                INSERT INTO message_snipe (guild_id, user_id, username, content, channel_id, attachments)
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                message.guild.id,
                message.author.id,
                message.author.name,
                message.content,
                message.channel.id,
                attachments
            )
        except asyncpg.UniqueViolationError:
            return
 
    @Cog.listener("on_message")
    async def check_afk(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        
        author_afk_since = await self.bot.db.fetchval(
            """
            DELETE FROM afk
            WHERE user_id = $1
            RETURNING date
            """,
            message.author.id,
        )

        if author_afk_since:
            await message.channel.send(
                embed=discord.Embed(
                    description=f"👋 Welcome back, {message.author.mention}! You were away for **{human_timedelta(author_afk_since, suffix=False)}**."
                )
            )

        ctx = await self.bot.get_context(message)
        if ctx and ctx.command:
            return

        if len(message.mentions) == 1 and (user := message.mentions[0]):
            user_afk = await self.bot.db.fetchrow(
                "SELECT status, date FROM afk WHERE user_id = $1", user.id
            )
            if user_afk:
                await message.channel.send(
                    embed=discord.Embed(
                        description=f"{user.mention} is AFK: **{user_afk['status']}** – {human_timedelta(user_afk['date'], suffix=False)}"
                    )
                )

        await self.bot.process_commands(message)

    @command(
        name="help",
        usage="(command/category)",
        example="lastfm",
        aliases=["commands", "h", "cmds"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def help(
        self,
        ctx: VitalContext,
        *,
        command: str = None
    ) -> discord.Message:
        """
        View command information and categories
        """

        if not command:
            embeds = []
    
            welcome_embed = discord.Embed(
                color=config.Color.default,
                title=f"Vital Help",
                description=(
                    f"**Commands**: `{len(self.bot.all_commands)}`\n"
                    f"**Default Prefix**: `{ctx.prefix}`\n"
                    f"**Uptime**: `{human_timedelta(self.bot.uptime, suffix=False)}`\n"
                )
            ).set_author(
                name=self.bot.user.name,
                icon_url=self.bot.user.avatar
            ).add_field(
                name="Categories",
                value=f"`Information`, `Moderation`, `Miscellaneous`\n`Music`, `VoiceMaster`, `Antinuke`",
                inline=False
            ).set_thumbnail(
                url=self.bot.user.avatar
            )

            embeds.append(welcome_embed)

            # Group commands by cog and sort alphabetically
            commands_by_cog = {}
            for command in self.bot.commands:
                if command.hidden:
                    continue
                cog_name = command.cog_name or "No Category"
                if cog_name not in commands_by_cog:
                    commands_by_cog[cog_name] = []
                commands_by_cog[cog_name].append(command)

            # Sort cogs alphabetically
            sorted_cogs = sorted(commands_by_cog.keys())

            for cog_name in sorted_cogs:
                commands = sorted(commands_by_cog[cog_name], key=lambda x: x.name)
                
                for command in commands:
                    embed = discord.Embed(
                        color=config.Color.default,
                        title=("Group Command: " if isinstance(command, Group) else "Command: ") + command.qualified_name,
                        description=command.help or "No description provided.",
                    ).add_field(
                        name="Aliases",
                        value=", ".join(command.aliases) if command.aliases else "N/A",
                        inline=True,
                    ).add_field(
                        name="Parameters", 
                        value=", ".join(command.clean_params) if command.clean_params else "N/A",
                        inline=True,
                    )

                    information = {}
                    if cooldown := command.cooldown:
                        information["cooldown"] = f"{int(cooldown.per)} seconds"

                    if command.qualified_name.startswith("antinuke"):
                        information["permissions"] = "Server Owner"
                    elif command.cog_name == "developer":
                        information["permissions"] == "Developer Only"

                    embed.add_field(
                        name="Information",
                        value="\n".join(
                            [getattr(config.Emote, key) + " " + value for key, value in information.items()]
                        ) if information else "N/A",
                        inline=True,
                    ).add_field(
                        name="Usage",
                        value=(
                            f"```\nSyntax: {ctx.prefix}{command.qualified_name} {command.usage or ''}"
                            + (f"\nExample: {ctx.prefix}{command.qualified_name} {command.example}"
                               if command.example else "")
                            + "```"
                        ),
                        inline=False,
                    ).set_author(
                        name=f"Category: {cog_name.lower()}",
                        icon_url=self.bot.user.avatar
                    ).set_footer(
                        text=f"Module: {cog_name.lower()}",
                    )

                    embeds.append(embed)

            return await ctx.paginate(embeds)

        # Check if input matches a category name
        categories = {cog.qualified_name.lower(): cog for cog in self.bot.cogs.values()}
        if command.lower() in categories:
            cog = categories[command.lower()]
            embeds = []
            
            # Create category overview embed
            category_embed = discord.Embed(
                color=config.Color.default,
                title=f"{cog.qualified_name} Commands",
                description=cog.__doc__ or "No category description available."
            ).set_author(
                name=self.bot.user.name,
                icon_url=self.bot.user.avatar
            )
            
            embeds.append(category_embed)

            # Add individual command embeds
            for cmd in sorted(cog.get_commands(), key=lambda x: x.name):
                if cmd.hidden:
                    continue
                    
                embed = discord.Embed(
                    color=config.Color.default,
                    title=("Group Command: " if isinstance(cmd, Group) else "Command: ") + cmd.qualified_name,
                    description=cmd.help or "No description provided."
                ).add_field(
                    name="Aliases",
                    value=", ".join(cmd.aliases) if cmd.aliases else "N/A",
                    inline=True,
                ).add_field(
                    name="Parameters",
                    value=", ".join(cmd.clean_params) if cmd.clean_params else "N/A",
                    inline=True,
                )

                information = {}
                if cooldown := cmd.cooldown:
                    information["cooldown"] = f"{int(cooldown.per)} seconds"

                if cmd.qualified_name.startswith("antinuke"):
                    information["permissions"] = "Server Owner"

                embed.add_field(
                    name="Information",
                    value="\n".join(
                        [getattr(config.Emote, key) + " " + value for key, value in information.items()]
                    ) if information else "N/A",
                    inline=True,
                ).add_field(
                    name="Usage",
                    value=(
                        f"```\nSyntax: {ctx.prefix}{cmd.qualified_name} {cmd.usage or ''}"
                        + (f"\nExample: {ctx.prefix}{cmd.qualified_name} {cmd.example}"
                           if cmd.example else "")
                        + "```"
                    ),
                    inline=False,
                ).set_footer(
                    text=f"Module: {cog.qualified_name.lower()}"
                )

                embeds.append(embed)
                
                # If it's a group command, add subcommands
                if isinstance(cmd, Group):
                    for subcmd in cmd.walk_commands():
                        if subcmd.hidden:
                            continue
                        sub_embed = discord.Embed(
                            color=config.Color.default,
                            title=f"Subcommand: {subcmd.qualified_name}",
                            description=subcmd.help or "No description provided."
                        ).add_field(
                            name="Aliases",
                            value=", ".join(subcmd.aliases) if subcmd.aliases else "N/A",
                            inline=True,
                        ).add_field(
                            name="Parameters",
                            value=", ".join(subcmd.clean_params) if subcmd.clean_params else "N/A",
                            inline=True,
                        ).add_field(
                            name="Usage",
                            value=(
                                f"```\nSyntax: {ctx.prefix}{subcmd.qualified_name} {subcmd.usage or ''}"
                                + (f"\nExample: {ctx.prefix}{subcmd.qualified_name} {subcmd.example}"
                                   if subcmd.example else "")
                                + "```"
                            ),
                            inline=False,
                        ).set_footer(
                            text=f"Module: {cog.qualified_name.lower()}"
                        )
                        embeds.append(sub_embed)
            
            return await ctx.paginate(embeds)

        # Regular command help
        command_obj: Command | Group = self.bot.get_command(command)
        if not command_obj:
            return await ctx.warn(f"Command or category `{command}` does not exist!")

        embeds = []
        for cmd in [command_obj] + ([] if not isinstance(command_obj, Group) else list(command_obj.walk_commands())):
            embed = discord.Embed(
                title=("Group Command: " if isinstance(cmd, Group) else "Command: ") + cmd.qualified_name,
                description=cmd.help,
            ).add_field(
                name="Aliases",
                value=", ".join(cmd.aliases) if cmd.aliases else "N/A",
                inline=True,
            ).add_field(
                name="Parameters",
                value=", ".join(cmd.clean_params) if cmd.clean_params else "N/A",
                inline=True,
            )

            information = {}
            if cooldown := cmd.cooldown:
                information["cooldown"] = f"{int(cooldown.per)} seconds"

            if cmd.qualified_name.startswith("antinuke"):
                information["permissions"] = "Server Owner"

            embed.add_field(
                name="Information",
                value="\n".join(
                    [getattr(config.Emote, key) + " " + value for key, value in information.items()]
                ) if information else "N/A",
                inline=True,
            ).add_field(
                name="Usage",
                value=(
                    f"```\nSyntax: {ctx.prefix}{cmd.qualified_name} {cmd.usage or ''}"
                    + (f"\nExample: {ctx.prefix}{cmd.qualified_name} {cmd.example}"
                       if cmd.example else "")
                    + "```"
                ),
                inline=False,
            ).set_author(
                name=f"Category: {cmd.cog_name.lower() if cmd.cog_name else 'N/A'}",
                icon_url=self.bot.user.avatar
            ).set_footer(
                text=f"Module: {cmd.cog_name.lower() if cmd.cog_name else 'N/A'}"
            )

            embeds.append(embed)

        await ctx.paginate(embeds)

    @command(
        name="afk",
        usage="<status>",
        example="sleeping...(slart)",
    )
    @cooldown(1, 2.5, BucketType.user)
    async def afk(
        self,
        ctx: VitalContext,
        *, 
        status: str = "AFK"
    ) -> discord.Message:
        """
        Set an AFK status for when you are mentioned.
        """

        status = shorten(status, 100)
        await self.bot.db.execute(
            """
            INSERT INTO afk (
                user_id,
                status
            ) VALUES ($1, $2)
            ON CONFLICT (user_id)
            DO NOTHING;
            """,
            ctx.author.id,
            status,
        )

        await ctx.approve(f"You're now AFK with the status: **{status}**")

    @command(
        name="ping",
        aliases=[
            'latency',
            'rtt'
        ]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def ping(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View vital's network latency.
        """

        start = time()
        message = await ctx.send(
            embed=discord.Embed(
                description=f"Pinging **Vital's** network node..."
            )
        )
        finished = time() - start

        return await message.edit(
            embed=discord.Embed(
                description=f"**Vital's** latency: `{int(self.bot.latency * 1000)}ms` (edit: `{finished:.2f}ms`)"
            )
        )
    
    @command(
        name="uptime",
        aliases=["onlinefor"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def uptime_cmd(
        self, 
        ctx: VitalContext
    ) -> discord.Message:
        """
        View vital's server uptime.
        """

        return await ctx.send(
            embed=discord.Embed(
                description=(
                    f"⏰ **vital** has been up for: **{human_timedelta(self.bot.uptime, suffix=False)}**"
                )
            )
        )
    
    @group(
        name="prefix",
        invoke_without_command=True,
    )
    @cooldown(1, 2.5, BucketType.user)
    async def prefix(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View your guild prefix.
        """

        prefix = (
            await self.bot.db.fetchval(
                """
            SELECT prefix FROM config
            WHERE guild_id = $1
            """,
                ctx.guild.id,
            )
            or config.prefix
        )
        if prefix == "disabled":
            return await ctx.warn(
                f"Your guild doesn't have a **prefix set!** Set it using `@{self.bot.user} prefix add (prefix)`"
            )

        return await ctx.neutral(f"Guild Prefix: `{prefix}`")

    @prefix.command(
        name="remove",
        aliases=[
            "delete",
            "del",
            "clear",
        ],
    )
    @cooldown(1, 5, BucketType.guild)
    @has_permissions(administrator=True)
    async def prefix_remove(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        Remove command prefix for the guild.
        """

        await self.bot.db.execute(
            """
            UPDATE config SET
                prefix = $2
            WHERE guild_id = $1
            """,
            ctx.guild.id,
            "disabled",
        )

        return await ctx.approve(
            f"Your guild's prefix has been **removed**. You can set a **new prefix** using `@{self.bot.user} prefix add (prefix)`"
        )

    @prefix.command(
        name="set",
        usage="(prefix)",
        example=",",
        aliases=["add"],
    )
    @has_permissions(administrator=True)
    @cooldown(1, 5, BucketType.guild)
    async def prefix_set(
        self,
        ctx: VitalContext,
        prefix: str
    ) -> discord.Message:
        """
        Set command prefix for the guild.
        """

        if len(prefix) > 10:
            return await ctx.warn(
                "Your **prefix** cannot be longer than **10 characters**!"
            )

        await self.bot.db.execute(
            """
            INSERT INTO config (
                guild_id,
                prefix
            ) VALUES ($1, $2)
            ON CONFLICT (guild_id)
            DO UPDATE SET
                prefix = EXCLUDED.prefix;
            """,
            ctx.guild.id,
            prefix.lower(),
        )

        return await ctx.approve(
            f"{'Set' if prefix == config.prefix else 'Replaced'} your current guild's prefix to `{prefix.lower()}`"
        )

    @group(
        name="crypto",
        usage="<subcommand> (args)",
        example="price eth"
    )
    async def crypto(
        self,
        ctx: VitalContext
    ):
        """
        View the current price of a crypto currency.
        """

        return await ctx.warn("I've disabled this command.")

        return await ctx.send_help()
    
    @crypto.command(
        name="price",
        usage="(type)",
        example="eth",
        aliases=["currentprice"]
    )
    async def crypto_price(
        self,
        ctx: VitalContext,
        type: str = None
    ):
        """
        View the current price of any crypto currency.
        """

        return await ctx.warn("I've disabled this command.")

        if not type:
            return await ctx.send_help()
        
        # https://coinmarketcap.com/api/documentation/v1/#operation/getV2CryptocurrencyInfo


    @crypto.command(
        name="listings",
        aliases=['latest']
    )
    async def crypto_listings(
        self,
        ctx: VitalContext
    ):
        """
        View the current crypto listings.
        """

        return await ctx.warn("I've disabled this command.")

        return 
    
        # https://coinmarketcap.com/api/documentation/v1/#operation/getV1CryptocurrencyListingsLatest


    @group(
        name='sticker',
        usage="<subcommand> (args)",
        example="steal <attachment/sticker>",
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def sticker(
        self,
        ctx: VitalContext
    ):
        """
        Manage stickers in your server.
        """

        await ctx.send_help()


    @sticker.command(
        name="add",
        usage="<attachment>",
        aliases=["create", "steal", "clone"]
    )
    @has_permissions(manage_emojis_and_stickers=True)
    async def sticker_add(
        self,
        ctx: VitalContext
    ):
        """
        Add a sticker to the server.
        """

        if len(ctx.guild.stickers) == ctx.guild.sticker_limit:
            return await ctx.warn("This server has **reached** the limit for adding stickers.")

        if ctx.guild.vanity_url_code:
            vanity = f" - {ctx.guild.vanity_url_code}"
        else:
            vanity = " "

        if ctx.message.attachments:
            attachment = ctx.message.attachments[0]
            filename = attachment.filename
            if "/" in filename:
                filename = filename.split("/")[0]

            try:
                await ctx.guild.create_sticker(
                    file=discord.File(fp=await attachment.read(), filename=filename),
                    name=f"{filename} {vanity}",
                    emoji="🆕",
                    reason=f"Vital Sticker: Added {filename} by {ctx.author.name} ({ctx.author.id})",
                    description=f"Sticker added to {ctx.guild.name}"
                )
                await ctx.approve(f"Added **{filename}** to {ctx.guild.name}")
            except discord.errors.HTTPException as e:
                await ctx.send(f"Error creating sticker: {e}")
        else:

            async for message in ctx.channel.history(limit=50):
                if message.stickers:
                    sticker_url = message.stickers[0].url
                    sticker_name = message.stickers[0].name

                    if "/" in sticker_name:
                        sticker_name = sticker_name.split("/")[0]

                    try:
                        async with self.bot.session.get(sticker_url) as resp:
                            if resp.status != 200:
                                return await ctx.send(f"Could not download sticker: {resp.status}")
                            image_bytes = await resp.read()

                        await ctx.guild.create_sticker(
                            file=discord.File(io.BytesIO(image_bytes), filename=f"{sticker_name}.png"),
                            name=f"{sticker_name} {vanity}",
                            emoji="🆕",
                            reason=f"Vital Sticker: Added {sticker_name} by {ctx.author.name} ({ctx.author.id}) from last sticker",
                            description=f"Sticker added to {ctx.guild.name} - from last sticker."
                        )
                        await ctx.approve(f"Added last sticker **{sticker_name}** to {ctx.guild.name}.")
                        return

                    except discord.errors.HTTPException as e:
                        raise CheckFailure()
                    except Exception as e:
                        raise CheckFailure(f"An error occured, [Contact Support]({config.support_server})")

            await ctx.warn(f"No **attachments** found and no **recent** stickers in **{ctx.channel.name}**.")
    
    @sticker.command(
        name="remove",
        usage="(args)",
        example="sticker",
        aliases=['delete']
    )
    @has_permissions(manage_emojis_and_stickers=True)
    async def sticker_delete(self, ctx: VitalContext):
        """
        Delete a sticker from a server.
        """
        return

    @sticker.command("stripvanity")
    @has_permissions(manage_guild=True)
    async def sticker_stripvanity(self, ctx: VitalContext):
        """
        Strip current server stickers and add you own vanity to it.
        """

        if ctx.guild.vanity_url_code:
            vanity = f" - /{ctx.guild.vanity_url_code}"
        else:
            vanity = " "

        stickers = await ctx.guild.fetch_stickers()  # Get ALL stickers.

        fixed_count = 0
        failed_count = 0

        for sticker in stickers:
            if "/" in sticker.name:
                original_name = sticker.name
                new_name = sticker.name.split("/")[0] + vanity
                try:
                    await sticker.edit(name=new_name, reason="Fixing sticker name to remove / and add vanity URL.")
                    fixed_count += 1
                    print(f"Fixed sticker: {original_name} -> {new_name}")
                except discord.errors.HTTPException as e:
                    failed_count += 1
                    print(f"Failed to fix sticker: {original_name} - {e}")

        if failed_count == 0:
            check = ""
        else:
            check = f"Failed to fix {failed_count} stickers."

        if fixed_count == 0:
            return await ctx.warn("All stickers are already fixed.")

        await ctx.approve(f"Fixed {fixed_count} stickers.\n{check}")


    @group(
        name='emoji',
        usage="<subcommand> (emoji)",
        example="steal <emoji> | emoji <emoji>",
        aliases=['emote'],
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def emoji(self, ctx: VitalContext, emoji: Union[discord.PartialEmoji | discord.Emoji | str]):
        """
        Enlarge an emoji.
        """

        if isinstance(emoji, (discord.PartialEmoji, discord.Emoji)):
            url = emoji.url
            if not url:
                return await ctx.send_help()
        elif isinstance(emoji, str):
            codepoints = '-'.join(f"{ord(char):x}" for char in emoji)
            url = f"https://cdn.jsdelivr.net/gh/twitter/twemoji@latest/assets/72x72/{codepoints}.png"
        else:
            return await ctx.warn("Invalid emoji provided.")
        dominant = await ctx.dominant(ctx, url)
        embed = discord.Embed(title="Enlarged Emoji", color=dominant or config.Color.default)
        embed.set_image(url=url)
        embed.description = f"[Download Image]({url})"
        await ctx.send(embed=embed)

    @emoji.command(
        name='steal',
        usage="<emoji> (name)",
        example="<emoji> hi",
        aliases=['add', "create", "clone"]
    )
    @cooldown(1, 10, BucketType.guild)
    @has_permissions(manage_emojis_and_stickers=True)
    async def emoji_steal(self, ctx: VitalContext, emoji: discord.PartialEmoji | discord.Emoji, name: str = None):
        """
        Steal (copy) an emoji from another server into this one.
        """

        if not ctx.guild.me.guild_permissions.manage_emojis_and_stickers:
            return await ctx.warn("I need the **Manage Emojis and Stickers** permission to do this!")

        try:
            async with self.bot.session.get(emoji.url) as resp:
                if resp.status != 200:
                    return await ctx.warn("Failed to download the emoji.")
                data = await resp.read()

            if not name:
                name = emoji.name

            created = await ctx.guild.create_custom_emoji(name=name, image=data)
        except discord.HTTPException as e:
            return await ctx.warn(f"Failed to add the emoji: {e}")
        except Exception as e:
            return await ctx.warn(f"Something went wrong: {e}")

        await ctx.approve(f"Added new emoji {created} (`:{created.name}:`) successfully!")

    @emoji.command(
        name='stealmany',
        usage="<emojis>",
        example="<emoji><emoji><emoji>",
        aliases=['addmany']
    )
    @has_permissions(manage_emojis_and_stickers=True)
    @cooldown(1, 10, BucketType.guild)
    async def emoji_steal(self, ctx: VitalContext):
        """
        Steal (copy) multiple emojis from other servers into this one.
        """

        if not ctx.guild.me.guild_permissions.manage_emojis_and_stickers:
            return await ctx.warn("I need the **Manage Emojis and Stickers** permission to do this!")

        emoji_pattern = r"<(a?):(\w+):(\d+)>"
        matches = re.findall(emoji_pattern, ctx.message.content)

        if not matches:
            return await ctx.warn("Provide me an emoji to STEALL!!!")

        per_emoji_delay = 1.5
        estimated_time = len(matches) * per_emoji_delay

        pending_message = await ctx.send(
            embed=discord.Embed(
                description=f"{config.Emote.loading} Adding {len(matches)} emoji(s)...\n"
                            f"Estimated time: **{estimated_time:.1f} seconds**",
                color=config.Color.default
            )
        )

        success = []
        failed = []

        start_time = monotonic()

        for index, (animated, name, emoji_id) in enumerate(matches, start=1):
            try:
                percentage = (index / len(matches)) * 100
                await pending_message.edit(
                    embed=discord.Embed(
                        description=f"{config.Emote.loading} Adding {len(matches)} emoji(s)...\n"
                                    f"Estimated time: **{estimated_time:.1f} seconds**\n"
                                    f"Progress: **{index}/{len(matches)}** ({percentage:.1f}%)"
                        ,
                        color=config.Color.default
                    )
                )
                url = f"https://cdn.discordapp.com/emojis/{emoji_id}.{'gif' if animated else 'png'}"
                async with self.bot.session.get(url) as resp:
                    if resp.status != 200:
                        failed.append(f"<{'a' if animated else ''}:{name}:{emoji_id}>")
                        continue
                    data = await resp.read()

                created = await ctx.guild.create_custom_emoji(name=name, image=data)
                success.append(f"{created} (`:{created.name}:`)")

                await asyncio.sleep(per_emoji_delay)
            except discord.HTTPException as e:
                if e.code == 30008:
                    await pending_message.edit(
                        embed=discord.Embed(
                            description=f"{config.Emote.deny} Server has reached the maximum number of emojis.",
                            color=discord.Color.red()
                        )
                    )
                    return
                failed.append(f"<{'a' if animated else ''}:{name}:{emoji_id}>")
            except Exception:
                failed.append(f"<{'a' if animated else ''}:{name}:{emoji_id}>")

        elapsed_time = monotonic() - start_time

        result = ""
        if success:
            result += f"{config.Emote.approve} Successfully added {len(success)} emoji(s):\n" + "\n".join(success) + "\n"
        if failed:
            result += f"{config.Emote.deny} Failed to add {len(failed)} emoji(s):\n" + " ".join(failed) + "\n"

        result += f"\n⏱️ Finished in **{elapsed_time:.1f} seconds**."

        await pending_message.edit(
            embed=discord.Embed(
                description=result,
                color=config.Color.default
            )
        )


    @Cog.listener("on_member_update")
    async def boost_role(self, before: discord.Member, after: discord.Member):
        """Give a role to members when they boost the server"""
        
        if before.premium_since is None and after.premium_since is not None:
            # Member just boosted
            
            booster_role = discord.utils.get(after.guild.roles, "pic")
            if not booster_role:
                return
            
            try:
                await after.add_roles(
                    booster_role,
                    reason="Member boosted the server"
                )
            except discord.Forbidden:
                pass


    @command(
        name="snipe",
        aliases=["s"],
        usage="[index]",
        example="1",
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def snipe(self, ctx: VitalContext, index: Optional[int] = None):
        """
        Snipe recently deleted messages in the channel.
        If no index is provided, shows the most recent message.
        """
        
        # Get either specific message or last 10 deleted messages
        if index:
            snipes = await self.bot.db.fetch(
                """
                SELECT * FROM message_snipe 
                WHERE guild_id = $1 AND channel_id = $2 AND id = $3
                ORDER BY timestamp DESC
                """,
                ctx.guild.id, ctx.channel.id, index
            )
        else:
            snipes = await self.bot.db.fetch(
                """
                SELECT * FROM message_snipe 
                WHERE guild_id = $1 AND channel_id = $2
                ORDER BY timestamp DESC
                LIMIT 10
                """, 
                ctx.guild.id, ctx.channel.id
            )

        if not snipes:
            return await ctx.warn("No deleted messages found in the past 2 hours!")

        embeds = []
        for i, snipe in enumerate(snipes, 1):
            try:
                author = ctx.guild.get_member(snipe['user_id'])
                if not author:
                    # Try to fetch member if not in cache
                    try:
                        author = await ctx.guild.fetch_member(snipe['user_id'])
                    except discord.NotFound:
                        author = None

                embed = discord.Embed(
                    color=config.Color.default,
                    description=snipe['content'] or "*No content*"
                )

                if author:
                    embed.set_author(
                        name=author.display_name,
                        icon_url=author.display_avatar
                    )
                else:
                    embed.set_author(
                        name=f"Unknown User ({snipe['user_id']})",
                        icon_url=ctx.guild.icon or discord.Embed.Empty
                    )

                # Handle attachments
                attachments = snipe['attachments']
                if attachments:
                    image_attachments = []
                    other_attachments = []
                    
                    for url in attachments:
                        if any(url.lower().endswith(ext) for ext in ('.png', '.jpg', '.jpeg', '.gif', '.webp')):
                            image_attachments.append(url)
                        else:
                            other_attachments.append(url)
                    
                    if image_attachments:
                        embed.set_image(url=image_attachments[0])
                        if len(image_attachments) > 1:
                            embed.add_field(
                                name="Additional Images",
                                value="\n".join(f"[Image {i+1}]({url})" for i, url in enumerate(image_attachments[1:])),
                                inline=False
                            )
                    
                    if other_attachments:
                        embed.add_field(
                            name="Attachments",
                            value="\n".join(f"[Attachment {i+1}]({url})" for i, url in enumerate(other_attachments, 1)),
                            inline=False
                        )

                total = await self.bot.db.fetchval(
                    "SELECT COUNT(*) FROM message_snipe WHERE guild_id = $1 AND channel_id = $2",
                    ctx.guild.id, ctx.channel.id
                )

                embed.set_footer(
                    text=(
                        f"Deleted {human_timedelta(snipe['timestamp'], suffix=True)}"
                        f" • Message {i}/{total}"
                    )
                )
                
                embeds.append(embed)

            except Exception as e:
                print(f"Error creating snipe embed: {e}")
                continue

        if not embeds:
            return await ctx.warn("Failed to load any deleted messages!")

        # If specific index was requested, just send that embed
        if index:
            return await ctx.send(embed=embeds[0])
            
        # Otherwise paginate all embeds
        return await ctx.paginate(embeds)

    @command(
        name="clearsnipe",
        aliases=["purgesnipe", "prunesnipe", "cs"]
    )
    @has_permissions(manage_messages=True)
    @cooldown(1, 10, BucketType.guild)
    async def snipe_clear(self, ctx: VitalContext):
        """
        Clear all results for reactions, edits and messages
        """
        result = await self.bot.db.execute(
            """
            DELETE FROM message_snipe
            WHERE guild_id = $1 AND channel_id = $2
            """,
            ctx.guild.id, ctx.channel.id
        )

        if result:
            await self.bot.db.execute(
                """
                ALTER SEQUENCE message_snipe_id_seq RESTART WITH 1
                """
            )

            snipe_count = await self.bot.db.fetchval(
                """
                SELECT COUNT(*) FROM message_snipe WHERE guild_id = $1 AND channel_id = $2
                """,
                ctx.guild.id, ctx.channel.id
            )

            if snipe_count == 0:
                await ctx.approve("Deleted the server's deleted messages.")
            else:
                await ctx.approve("Deleted the server's deleted messages, but some still exist in the database.")
        else:
            await ctx.send(
                embed=discord.Embed(
                    color=config.Color.warn,
                    description=f"🔎 {ctx.author.mention}: No **deleted messages** found in the past **2 hours!**"
                )
            )


    @command(
        name="donate"
    )
    @cooldown(1, 2.5, BucketType.user)
    async def donate(self, ctx: VitalContext):
        """
        Donate to the bot's hosting expenses
        """
        
        embed = Embed(
            color=config.Color.default,
            description=(
                f"We accept **only crypto** donations at the moment."
            ),
            title="Donate"
        )

        embed.add_field(
            name="Accepting:",
            value=(
                f"ETH: [0x13D8b759257ccE4737424414361A60A198Bd5604](https://etherscan.io/address/0x13D8b759257ccE4737424414361A60A198Bd5604)\n"
                f"BTC: [bc1q5z8xh2mdt8upgqmte38z7v4heryc45cxn60y6s](https://mempool.space/address/bc1q5z8xh2mdt8upgqmte38z7v4heryc45cxn60y6s)\n"
                f"LTC: [LgDp27ea2XJaR8v3RTQLA7E9FZ2FxnKRbo](https://live.blockcypher.com/ltc/address/LgDp27ea2XJaR8v3RTQLA7E9FZ2FxnKRbo)\n"
                f"SOL: [BzLKdYwb2sjCnByf6Nb3aK55VvWxweEVDwVecpXUdHYy](https://solscan.io/account/BzLKdYwb2sjCnByf6Nb3aK55VvWxweEVDwVecpXUdHYy)\n"
                f"USDT: [0x13D8b759257ccE4737424414361A60A198Bd5604](https://etherscan.io/address/0x13D8b759257ccE4737424414361A60A198Bd5604)"
            ),
            inline=False
        )

        embed.add_field(
            name="Donator Role",
            value=(
                f"Join the [Discord Server]({config.support_server})"
            )
        )

        embed.set_footer(
            text="Thank you to everyone who donates!"
        )

        await ctx.send(embed=embed)


    @command(
        name='dragfrom',
        aliases=['af']
    )
    @has_permissions(manage_guild=True)
    @cooldown(2, 5, BucketType.guild)
    async def drag_allfrom(self, ctx: VitalContext, channel: discord.VoiceChannel | discord.StageChannel = None):
        """
        Drag all members in the current voice channel to your voice channel or to a specified one.
        """

        author = ctx.author
        guild_id = ctx.guild.id

        if not author.voice or not author.voice.channel:
            return await ctx.warn("You're not in a voice channel.")

        origin_channel = author.voice.channel
        destination_channel = channel or author.voice.channel

        moved = 0
        failed = 0
        total_members_to_move = 0

        if not origin_channel:
            return await ctx.warn("You are not in a voice channel.")

        for member in origin_channel.members:
             if member != author:
                 total_members_to_move += 1

        if total_members_to_move == 0:
            return await ctx.warn("No members to move from your current channel.")

        start_time = monotonic()
        self.moving_members[guild_id] = 0

        try:
            for member in origin_channel.members:
                 if member == author:
                     continue
                 if member.voice and member.voice.channel == destination_channel:
                      continue

                 try:
                      await member.move_to(destination_channel, reason=f"Voicemaster: Dragged user from {origin_channel.name} to {destination_channel.name} by {ctx.author.name} ({ctx.author.id})")
                      
                      moved += 1
                      self.moving_members[guild_id] = moved 
                 except discord.Forbidden:
                      failed += 1
                 except discord.HTTPException as e:
                      failed += 1
                 await asyncio.sleep(0.5)  # Ratelimit (adjust as needed)

        finally:
            end_time = monotonic()
            elapsed_time = end_time - start_time
            moves_per_second = moved / elapsed_time if elapsed_time > 0 else 0
            remaining_members = total_members_to_move - moved - failed
            estimated_time_remaining = remaining_members / moves_per_second if moves_per_second > 0 else float('inf')

            if guild_id in self.moving_members:
                del self.moving_members[guild_id]

            if estimated_time_remaining == float('inf'):
                 eta_string = "Calculating..."
            elif estimated_time_remaining < 60:
                eta_string = f"{estimated_time_remaining:.2f} seconds"
            elif estimated_time_remaining < 3600:
                eta_string = f"{estimated_time_remaining // 60:.0f} minutes {estimated_time_remaining % 60:.0f} seconds"
            else:
                eta_string = f"{estimated_time_remaining // 3600:.0f} hours { (estimated_time_remaining % 3600) // 60:.0f} minutes"


            await ctx.approve(f"Moved {moved} member(s) from {origin_channel.mention} to {destination_channel.mention}.\nFailed to move {failed} member(s).\nEstimated time remaining: {eta_string}")

    @command(
        name="blacktea"
    )
    @cooldown(1, 2.5, BucketType.user)
    async def blacktea(self, ctx: VitalContext):
        """
        Play a game of blacktea!
        """

        return await ctx.warn("This command is currently disabled, it will be released after beta is finished.")
    
    @command(
        name='quickpoll',
        usage="<message>",
        example="is dar famous?",
        aliases=['qp']
    )
    @cooldown(1, 5, BucketType.user)
    @has_permissions(manage_messages=True)
    async def quickpoll(self, ctx: VitalContext, *, message: str = None):
        """
        Create a quick poll
        """

        if not message:
            return await ctx.send_help()

        if message:

            x = await ctx.send(
                embed=Embed(
                    description=message
                )
            )
            await x.add_reaction("⬆️")
            await x.add_reaction("⬇️")

        else:
            raise CheckFailure("Failed to add reaction to message.")
        

    @command(name='timeouts')
    @cooldown(1, 2.5, BucketType.user)
    async def timeouts(self, ctx: VitalContext):
        """
        View the list of people who are timed out.
        """

        members = []

        for member in ctx.guild.members:
            if member.is_timed_out():
                members.append(member)

        if not members:
            return await ctx.warn("No members are currently timed out.")

        description = "\n".join(f"{member.mention} - `{human_timedelta(member.timed_out_until, suffix=True)}`" for member in members)

        embed = discord.Embed(
            title="Members in Timeout",
            description=description,
            color=config.Color.warn
        )

        return await ctx.paginate(embed)
    
    @command(name='servermuted')
    @cooldown(1, 2.5, BucketType.user)
    async def servermuted(self, ctx: VitalContext):
        """
        View the list of people who are server muted.
        """

        members = []

        for member in ctx.guild.members:
            if member.voice.mute():
                members.append(member)

        if not members:
            return await ctx.warn("No members are currently server muted.")

        description = "\n".join(f"{member.mention} - is server muted" for member in members)

        embed = discord.Embed(
            title="Server Muted Members",
            description=description,
            color=config.Color.warn
        )

        return await ctx.paginate(embed)
    
    @commands.Cog.listener("on_message")
    async def on_responder(self, message: discord.Message):
        if message.author.bot or not message.content or not message.guild:
            return
        
        return

        user_id = message.author.id
        guild_id = message.guild.id
        now = time()
        cooldown_period = 2  # seconds

        # Check if user is on cooldown
        if user_id in self.cooldowns:
            time_since_last = now - self.cooldowns[guild_id]
            if time_since_last < cooldown_period:
                return  # Ignore message due to cooldown

        content = message.content.lower()

        # Fetch all trigger-response pairs for this guild
        rows = await self.bot.db.fetch(
            """
            SELECT trigger, response 
            FROM autoresponder 
            WHERE guild_id = $1
            """,
            message.guild.id
        )

        for row in rows:
            trigger = row["trigger"].lower()
            if trigger in content:
                await message.reply(row["response"], delete_after=5)
                self.cooldowns[guild_id] = now
                break

    @group(
        name="autoresponder",
        usage="<subcommand> (args)",
        example="<trigger> <response>",
        aliases=["ar"],
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def autoresponder(self, ctx: VitalContext):
        """
        Set up automatic replies to messages matching a trigger.
        """

        await ctx.send_help()

    @autoresponder.command(
        name="update",
        usage="<trigger> <response>",
        example="ozu hi ozu",
        aliases=["change"]
    )
    @cooldown(1, 2.5, BucketType.guild)
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autoresponder_update(self, ctx: VitalContext, trigger: str = None, *, response: str = None):
        """
        Update a trigger with an updated response.
        """
        if not trigger or not response:
            return await ctx.send_help()

        updated = await self.bot.db.execute(
            """
            UPDATE autoresponder 
            SET response = $1 
            WHERE guild_id = $2 AND trigger = $3
            """,
            response, ctx.guild.id, trigger.lower()
        )

        if updated == "UPDATE 0":
            return await ctx.warn("No such trigger found to update.")

        await ctx.approve(f"Updated auto-response for `{trigger}` to `{response}`.")

    @autoresponder.command(
        name="add",
        usage="<trigger> <response>",
        example="ozu @ozu someone wants u!",
        aliases=["set"]
    )
    @cooldown(1, 5, BucketType.guild)
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autoresponder_set(
        self,
        ctx: VitalContext,
        trigger: str = None,
        *,
        response: str = None
        ):
        """
        Create a reply for a trigger word.
        """

        if not trigger:
            return await ctx.send_help()
        
        if not response:
            return await ctx.warn(
                "You need to have a response message."
            )
        
        if len(trigger) > 50:
            return await ctx.warn("Trigger message is too large!")
        
        if len(response) > 50:
            return await ctx.warn("Response message is too large!")
        
        check = await self.bot.db.fetchrow(
            """
            SELECT trigger FROM autoresponder WHERE guild_id = $1 AND trigger = $2
            """,
            ctx.guild.id, trigger
        )
        if check:
            return await ctx.warn("There is already a trigger set.")
        
        await self.bot.db.execute(
            """
            INSERT INTO autoresponder (guild_id, trigger, response) VALUES ($1, $2, $3)
            """,
            ctx.guild.id, trigger, response
        )

        await ctx.approve(f"Added `{trigger}` trigger and vital will reply with `{response}`\n-# There is a two second cooldown per message.")


    @autoresponder.command(
        name="remove",
        aliases=["delete"],
        usage="<trigger>",
        example="ozu"
    )
    @cooldown(1, 5, BucketType.guild)
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autoresponder_remove(self, ctx: VitalContext, trigger: str = None):
        """
        Remove a set autoresponder trigger.
        """
        if not trigger:
            return await ctx.send_help()

        deleted = await self.bot.db.execute(
            "DELETE FROM autoresponder WHERE guild_id = $1 AND trigger = $2",
            ctx.guild.id, trigger.lower()
        )

        if deleted == "DELETE 0":
            return await ctx.warn("No such trigger to remove.")

        await ctx.approve(f"Removed trigger `{trigger}`.")

    @autoresponder.command(
        name="reset",
        aliases=["resetall"]
    )
    @cooldown(1, 30, BucketType.guild)
    @has_permissions(administrator=True)
    async def autoresponder_reset(self, ctx: VitalContext):
        """
        Reset all server autoresponders.
        """

        await self.bot.db.execute("DELETE FROM autoresponder WHERE guild_id = $1", ctx.guild.id)
        await ctx.approve("All autorresponders have been reset.")

    @autoresponder.command(name="list")
    @cooldown(1, 2.5, BucketType.user)
    @has_permissions(manage_guild=True, manage_roles=True)
    async def autoresponder_list(self, ctx: VitalContext):
        """
        View a list of auto-reply triggers in guild.
        """

        records = await self.bot.db.fetch(
            "SELECT trigger, response FROM autoresponder WHERE guild_id = $1", ctx.guild.id
        )

        if not records:
            return await ctx.warn("No **auto-responders** found in the server.")

        return await ctx.paginate(
            discord.Embed(
                title="List of Auto-Responders",
                description="\n".join(
                    f"**Trigger:** `{r['trigger']}` **Response:** {r['response']}" for r in records
                )
            )
        )
    
    @command(
        name='allcommands'
    )
    async def allcommands(self, ctx: VitalContext):

        commands = []
        for command in self.bot.commands:
            name = command.name
            commands.append(name)
            

        return await ctx.paginate(
            Embed(
                description="\n".join(commands)
            )
        )
        
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Queue incoming messages for processing."""
        if message.author.bot:
            return

        await self.message_queue.put(message)
        if not self.processing:
            async with self.processing_lock:
                if not self.processing:
                    self.processing = True
                    asyncio.create_task(self.process_messages())

    async def process_messages(self):
        """Process messages from the queue, limiting the rate of sending."""
        try:
            while not self.message_queue.empty():
                message = await self.message_queue.get()
                self.message_queue.task_done()

                await self.handle_sticky_reactions(message)

        finally:
            self.processing = False

    async def handle_sticky_reactions(self, message: discord.Message):
        """Handle the sticky reaction logic for a given message."""

        sticky_messages = await self.bot.db.fetch(
            """
            SELECT message_id, reaction, roles 
            FROM sticky_reaction 
            WHERE guild_id = $1 AND channel_id = $2
            """,
            message.guild.id, message.channel.id
        )

        if not sticky_messages:
            return

        if retry_after := ratelimiter(bucket="stickyreaction:response", key=message.channel, rate=2, per=10):
            print(f"Rate limited in {message.channel.name}: {message.channel.id}. Retrying in {retry_after:.2f} seconds.")
            return

        for record in sticky_messages:
            try:
                original_msg = await message.channel.fetch_message(record['message_id'])

                if original_msg.embeds:
                    new_message = await message.channel.send(embed=original_msg.embeds[0])
                else:
                    new_message = await message.channel.send(embed=discord.Embed(
                        description=original_msg.content
                    ))

                for reaction in record['reaction']:
                    try:
                        await new_message.add_reaction(reaction)
                    except discord.HTTPException:
                        continue

                await self.bot.db.execute(
                    """
                    UPDATE sticky_reaction 
                    SET message_id = $1 
                    WHERE message_id = $2
                    """,
                    new_message.id, record['message_id']
                )

                try:
                    await original_msg.delete()
                except discord.HTTPException:
                    pass

            except discord.NotFound:
                continue
            except discord.HTTPException:
                continue

    @Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if payload.user_id == self.bot.user.id:
            return

        if retry_after := ratelimiter("stickyreaction:add", key=payload.user_id, rate=2, per=2):
            return

        try:
            data = await self.bot.db.fetchrow(
                """
                SELECT reaction, roles, message_id 
                FROM sticky_reaction 
                WHERE message_id = $1 OR original_message_id = $1
                """,
                payload.message_id
            )
            
            if not data:
                return
                    
            reaction_str = str(payload.emoji)
            if reaction_str not in data['reaction']:
                return
                    
            index = data['reaction'].index(reaction_str)
            role_id = int(data['roles'][index])
            
            guild = self.bot.get_guild(payload.guild_id)
            if not guild:
                return
                    
            member = await guild.fetch_member(payload.user_id)
            if not member:
                return
                    
            role = guild.get_role(role_id)
            if not role:
                return
            
            if retry_after := ratelimiter(bucket="meow:bucket", key=role.guild, rate=2, per=5):
                try:
                    return
                except discord.HTTPException:
                    pass
                return

            if retry_after:
                print(f"Ratelimited leaderboard update for guild {role.guild.id}. Retrying in {retry_after:.2f} seconds.")
                return
                    
            await member.add_roles(role, reason="Vital Module: Sticky Reaction Role")
                
        except Exception as e:
            print(f"Error in reaction add: {str(e)}")

    @Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        if payload.user_id == self.bot.user.id:
            return

        data = await self.bot.db.fetchrow(
            """
            SELECT reaction, roles 
            FROM sticky_reaction 
            WHERE message_id = $1 OR original_message_id = $1
            """,
            payload.message_id
        )
        
        if not data:
            return
                
        reaction_str = str(payload.emoji)
        if reaction_str not in data['reaction']:
            return
                
        index = data['reaction'].index(reaction_str)
        role_id = int(data['roles'][index])
        
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
                
        member = await guild.fetch_member(payload.user_id)
        if not member:
            return
                
        role = guild.get_role(role_id)
        if not role:
            return
        
        if retry_after := ratelimiter(bucket="meow:bucket", key=role.guild, rate=2, per=5):
            try:
                return
            except discord.HTTPException:
                pass
            return

        if retry_after:
            print(f"Ratelimited leaderboard update for guild {role.guild.id}. Retrying in {retry_after:.2f} seconds.")
            return
                
        try:
            await member.remove_roles(role, reason="Sticky Reaction Role")
        except discord.HTTPException:
            pass

    
    @group(
        name='stickyreaction',
        usage="<subcommand> (args)",
        example="list",
        aliases=[
            "stickyreact",
            "sreaction"
        ],
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    @has_permissions(manage_guild=True)
    async def stickyreaction(self, ctx: VitalContext) -> discord.Message:
        """
        Sticky reaction which gives you a role when reacting!
        """

        return await ctx.send_help()

    @stickyreaction.command(
        name="set",
        usage="(message) (reaction) (role)",
        example="137124... 💀 @skull"
    )
    @cooldown(1, 2.5, BucketType.user)
    @has_permissions(manage_guild=True)
    async def stickyreaction_set(
        self,
        ctx: VitalContext,
        message: discord.PartialMessage,
        reaction: Union[discord.PartialEmoji, str],
        role: discord.Role
    ) -> discord.Message:
        try:
            msg = await message.fetch()
            reaction_str = str(reaction)
            
            existing = await self.bot.db.fetchrow(
                """
                SELECT reaction, roles, original_message_id 
                FROM sticky_reaction 
                WHERE message_id = $1 OR original_message_id = $1
                """,
                message.id
            )
            
            if existing:
                if reaction_str in existing['reaction']:
                    return await ctx.send("This reaction is already set up for this message")
                    
                new_reactions = existing['reaction'] + [reaction_str]
                new_roles = existing['roles'] + [str(role.id)]
                
                await self.bot.db.execute(
                    """
                    UPDATE sticky_reaction 
                    SET reaction = $1, roles = $2
                    WHERE message_id = $3 OR original_message_id = $3
                    """,
                    new_reactions, new_roles, message.id
                )
            else:
                await self.bot.db.execute(
                    """
                    INSERT INTO sticky_reaction (
                        guild_id, channel_id, message_id, 
                        original_message_id, reaction, roles
                    )
                    VALUES ($1, $2, $3, $3, $4, $5)
                    """,
                    ctx.guild.id, ctx.channel.id, message.id, 
                    [reaction_str], [str(role.id)]
                )
            
            await msg.add_reaction(reaction)
            
            embed = Embed(
                description=(
                    f"Successfully set up reaction role:\n"
                    f"Message: {message.jump_url}\n"
                    f"Reaction: {reaction}\n"
                    f"Role: {role.mention}"
                )
            )
            
            return await ctx.send(embed=embed)
            
        except Exception as e:
            return await ctx.send(f"An error occurred: {str(e)}")

    @stickyreaction.command(
        name="remove",
        usage="(message) [reaction]",
        example="137124... 💀"
    )
    @cooldown(1, 2.5, BucketType.user)
    @has_permissions(manage_guild=True)
    async def stickyreaction_remove(
        self,
        ctx: VitalContext,
        message: discord.PartialMessage = None,
        reaction: Union[discord.PartialEmoji, str] = None
    ) -> discord.Message:
        if not message:
            return await ctx.send("Please provide a message ID")
        
        try:
            msg = await message.fetch()
        except discord.NotFound:
            return await ctx.send("Message not found")
        
        data = await self.bot.db.fetchrow(
            """
            SELECT reaction, roles 
            FROM sticky_reaction 
            WHERE message_id = $1 OR original_message_id = $1
            """,
            message.id
        )
        
        if not data:
            return await ctx.send("This message has no sticky reactions set up")
        
        if reaction:
            reaction_str = str(reaction)
            if reaction_str not in data['reaction']:
                return await ctx.send("This reaction is not set up for this message")
                
            index = data['reaction'].index(reaction_str)
            new_reactions = list(data['reaction'])
            new_roles = list(data['roles'])
            new_reactions.pop(index)
            new_roles.pop(index)
            
            if new_reactions:
                await self.bot.db.execute(
                    """
                    UPDATE sticky_reaction 
                    SET reaction = $1, roles = $2
                    WHERE message_id = $3 OR original_message_id = $3
                    """,
                    new_reactions, new_roles, message.id
                )
                try:
                    await msg.clear_reaction(reaction)
                except discord.HTTPException:
                    pass
                
                return await ctx.send(f"Successfully removed the reaction {reaction}")
            else:
                await self.bot.db.execute(
                    """
                    DELETE FROM sticky_reaction 
                    WHERE message_id = $1 OR original_message_id = $1
                    """,
                    message.id
                )
                try:
                    await msg.clear_reactions()
                except discord.HTTPException:
                    pass
                
                return await ctx.send("Successfully removed all reactions")
        else:
            await self.bot.db.execute(
                """
                DELETE FROM sticky_reaction 
                WHERE message_id = $1 OR original_message_id = $1
                """,
                message.id
            )
            try:
                await msg.clear_reactions()
            except discord.HTTPException:
                pass
            
            return await ctx.send("Successfully removed all reactions")

    @stickyreaction.command(
        name="list"
    )
    @cooldown(1, 2.5, BucketType.user)
    @has_permissions(manage_guild=True)
    async def stickyreaction_list(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        data = await self.bot.db.fetch(
            """
            SELECT message_id, original_message_id, reaction, roles 
            FROM sticky_reaction 
            WHERE guild_id = $1
            """,
            ctx.guild.id
        )
        
        if not data:
            return await ctx.warn("No **sticky reactions** are currently set up!")

        entries = []
        for record in data:
            message_id = record['original_message_id'] or record['message_id']
            reactions = record['reaction']
            roles = record['roles']
            
            message_entries = []
            for reaction, role_id in zip(reactions, roles):
                role = ctx.guild.get_role(int(role_id))
                role_mention = role.mention if role else f"Unknown Role ({role_id})"
                message_entries.append(f"{reaction} → {role_mention}")
                
            entries.append(
                f"**Message:** [Jump](https://discord.com/channels/{ctx.guild.id}/{ctx.channel.id}/{message_id})\n"
                + "\n".join(message_entries)
            )

        return await ctx.paginate(
            discord.Embed(
                title="Sticky Reactions",
                description="\n\n".join(entries)
            )
        )