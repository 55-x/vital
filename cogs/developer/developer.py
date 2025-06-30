"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import discord
import sys
import os
import asyncio
import subprocess
import json

from discord import HTTPException
from discord.ext.commands import command, Cog, CommandError, group
from discord.utils import format_dt, utcnow

from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools import ratelimiter, dangerous_permissions
from library import config


class Developer(Cog, name="Developer"):
    def __init__(self: "Developer", bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot

    async def cog_check(self, ctx: VitalContext) -> bool:
        """Only allow the bot owner to use these commands."""
        return await self.bot.is_owner(ctx.author)
        
    @command(
        name="usage",
        usage="(command) (days)",
        example="ban 7"
    )
    async def usage(self, ctx: VitalContext, command_name: str = None, days: int = 7):
        """
        Check command usage statistics
        """
        
        if command_name:
            # Query for specific command
            query = """
            SELECT COUNT(*) as uses,
                COUNT(DISTINCT user_id) as unique_users
            FROM command_usage 
            WHERE command_name = $1
            AND timestamp > NOW() - ($2 || ' days')::INTERVAL
            AND guild_id = $3
            """
            row = await self.bot.db.fetchrow(query, command_name, str(days), ctx.guild.id)
            
            embed = discord.Embed(
                title="Command Usage Statistics",
                description=f"Statistics for command `{command_name}` in the last {days} days",
                color=config.Color.default
            )
            embed.add_field(name="Total Uses", value=f"`{row['uses']:,}`", inline=True)
            embed.add_field(name="Unique Users", value=f"`{row['unique_users']:,}`", inline=True)
            embed.set_footer(text=f"Requested by {ctx.author}", icon_url=ctx.author.display_avatar.url)
            embed.timestamp = utcnow()
            
        else:
            # Query for all commands
            query = """
            SELECT command_name,
                COUNT(*) as uses,
                COUNT(DISTINCT user_id) as unique_users
            FROM command_usage
            WHERE timestamp > NOW() - ($1 || ' days')::INTERVAL
            AND guild_id = $2
            GROUP BY command_name
            ORDER BY uses DESC
            LIMIT 10
            """
            rows = await self.bot.db.fetch(query, str(days), ctx.guild.id)
            
            embed = discord.Embed(
                title="Command Usage Statistics",
                description=f"Top {len(rows)} most used commands in the last {days} days",
                color=config.Color.default
            )
            
            # Format the data into a nice table-like structure
            for i, row in enumerate(rows, 1):
                name = f"#{i} {row['command_name']}"
                value = f"Uses: `{row['uses']:,}`\nUnique Users: `{row['unique_users']:,}`"
                embed.add_field(name=name, value=value, inline=False)

            embed.set_footer(text=f"Requested by {ctx.author}", icon_url=ctx.author.display_avatar.url)
            embed.timestamp = utcnow()
        
        await ctx.send(embed=embed)
    

    @group(
        name="git",
        usage="<subcommand> (args)",
        example="commit",
        aliases=["github"],
        invoke_without_command=True,
        hidden=True
    )
    async def git(self, ctx: VitalContext):
        """
        Display the git information.
        """

        return await ctx.send("https://github.com/440c/vital")
    
    
    @git.command(
        name='pull',
        hidden=True
    )
    async def git_pull(self, ctx: VitalContext):
        """
        Pull from github and report the results.
        """

        try:
            process = await asyncio.create_subprocess_exec(
                'git', 'pull',
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )

            stdout, stderr = await process.communicate()

            stdout_decoded = stdout.decode('utf-8').strip()
            stderr_decoded = stderr.decode('utf-8').strip()

            if process.returncode == 0:
                message = f"Git pull successful:\n```{stdout_decoded}```"
            else:
                message = f"Git pull failed (exit code {process.returncode}):\nStdout:\n```{stdout_decoded}```\nStderr:\n```{stderr_decoded}```"

            await ctx.send(message)

        except FileNotFoundError:
            await ctx.send("Error: 'git' command not found.  Make sure Git is installed and in your PATH.")
        except Exception as e:
            await ctx.send(f"An unexpected error occurred: {e}")

    @command(
        name="removeserver",
        hidden=True
    )
    async def remove_server(self, ctx: VitalContext, server: int):
        """
        Remove a server.
        """

        s = self.bot.get_guild(server)
        await s.leave()

    @git.command(
        name='commit',
        hidden=True
    )
    async def git_commit(self, ctx: VitalContext, message: str):
        """
        Commit changes to the git repository.

        Args:
            message: The commit message.
        """

        try:
            add_process = await asyncio.create_subprocess_exec(
                'git', 'add', '.',
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            add_stdout, add_stderr = await add_process.communicate()
            add_stdout_decoded = add_stdout.decode('utf-8').strip()
            add_stderr_decoded = add_stderr.decode('utf-8').strip()

            if add_process.returncode != 0:
                await ctx.send(f"Git add failed (exit code {add_process.returncode}):\nStdout:\n```{add_stdout_decoded}```\nStderr:\n```{add_stderr_decoded}```")
                return  # Stop if 'git add' fails

            # Commit the changes
            commit_process = await asyncio.create_subprocess_exec(
                'git', 'commit', '-m', message,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            commit_stdout, commit_stderr = await commit_process.communicate()

            commit_stdout_decoded = commit_stdout.decode('utf-8').strip()
            commit_stderr_decoded = commit_stderr.decode('utf-8').strip()

            if commit_process.returncode == 0:
                commit_message = f"Git commit successful:\n```{commit_stdout_decoded}```"
            else:
                commit_message = f"Git commit failed (exit code {commit_process.returncode}):\nStdout:\n```{commit_stdout_decoded}```\nStderr:\n```{commit_stderr_decoded}```"

            # Split the message if it's too long
            if len(commit_message) > 2000:
                parts = [commit_message[i:i + 2000] for i in range(0, len(commit_message), 2000)]
                for part in parts:
                    await ctx.send(part)  # Send each part as a separate message
            else:
                await ctx.send(commit_message)

        except FileNotFoundError:
            await ctx.send("Error: 'git' command not found.  Make sure Git is installed and in your PATH.")
        except Exception as e:
            await ctx.send(f"An unexpected error occurred: {e}")
    

    @command(
        name="traceback",
        aliases=["trace", "tb"],
        hidden=True
    )
    async def traceback(self, ctx: VitalContext, error_code: str = None) -> discord.Message:
        """Show traceback information for errors based on an optional error code."""

        if not error_code:
            error = await self.bot.db.fetchrow(
                "SELECT * FROM traceback ORDER BY id DESC LIMIT 1"
            )
        else:
            error = await self.bot.db.fetchrow(
                "SELECT * FROM traceback WHERE lower(error_code) = $1",
                error_code.lower(),
            )
            if not error:
                return await ctx.warn(
                    f"No error found matching code `{error_code}`."
                )

        embed = discord.Embed(
            title=f"Error #{error['id']} - {error['command']}",
            description=(
                f"**User:** {self.bot.get_user(error['user_id']) or 'Unknown User'} (`{error['user_id']}`)\n"
                f"**Guild:** {self.bot.get_guild(error['guild_id']) or 'Unknown Server'} (`{error['guild_id']}`)\n"
                f"**Channel:** {self.bot.get_channel(error['channel_id']) or 'Unknown Channel'} (`{error['channel_id']}`)\n"
                f"**Timestamp:** {format_dt(error['date'])}\n"
                f"**Error:** `{error['error_code']}`\n"
                f"```\n{error['error_message']}```"
            ),
        )

        return await ctx.send(embed=embed)

    @command(
        name="me",
        aliases=["m"],
        hidden=True
    )
    async def me(self, ctx: VitalContext, amount: int = 100) -> None:
        """Delete a specific number of your messages in the channel."""
        
        await ctx.message.delete()
        await ctx.channel.purge(limit=amount, check=lambda m: m.author == ctx.author)

    @command(
        name="reload",
        aliases=["rl"],
        hidden=True
    )
    async def reload(self, ctx: VitalContext, cog: str) -> None:
        """Reload a specified cog."""
        
        await ctx.message.delete()

        if cog == "~":
            return await ctx.deny(
                "Please use jishaku to reload all cogs."
            )
        
        try:
            await self.bot.reload_extension(f"cogs.{cog.lower()}")
            await ctx.send(
                embed=discord.Embed(
                    colour=config.Color.approve,
                    description=f"Successfully reloaded: `vital/cogs.{cog.lower()}`."
                ),
                delete_after=5
            )
            print(f"[INFO] 🔄️ - Reloaded cogs.{cog.lower()}.")
        except CommandError as e:
            await ctx.warn(
                f"Failed to reload `vital/cogs.{cog.lower()}`: {str(e)}", delete_after=5
            )
            print(f"[WARN] ⚠️ - Failed to reload cogs.{cog.lower()}")

    @command(
        name="cachemembers"
    )
    async def cachemembers(self, ctx: VitalContext):
        """
        Caches member IDs to a JSON and TXT file, organized by guild.
        """

        guild_name = ctx.guild.name
        guild_id = ctx.guild.id
        member_ids = [member.id for member in ctx.guild.members]

        data_dir = "library/data"
        if not os.path.exists(data_dir):
            os.makedirs(data_dir)

        json_file_path = os.path.join(data_dir, "users.json")

        try:
            with open(json_file_path, "r") as f:
                try:
                    user_data = json.load(f)
                except json.JSONDecodeError:
                    user_data = {}
        except FileNotFoundError:
            user_data = {}

        user_data[str(guild_id)] = {
            "guild_name": guild_name,
            "member_ids": member_ids
        }

        with open(json_file_path, "w") as f:
            json.dump(user_data, f, indent=4)


        txt_file_path = os.path.join(data_dir, "users.txt")

        with open(txt_file_path, "a") as f:
            f.write(f"Guild Name: {guild_name}\n")
            f.write(f"Guild ID: {guild_id}\n")
            f.write("Member IDs:\n")
            for member_id in member_ids:
                f.write(str(member_id) + "\n")
            f.write("-" * 20 + "\n")

        await ctx.send(f"Cached member IDs for guild '{guild_name}' ({guild_id}) to '{json_file_path}' and '{txt_file_path}'.")

    @command(
        name="cacheRoles"
    )
    async def cacheRoles(self, ctx: VitalContext):
        """
        Caches role IDs and names to a JSON and TXT file, organized by guild.
        """

        guild_name = ctx.guild.name
        guild_id = ctx.guild.id
        role_data = [{"id": role.id, "name": role.name} for role in ctx.guild.roles]  # Changed to role data
        
        data_dir = "library/data"
        if not os.path.exists(data_dir):
            os.makedirs(data_dir)

        json_file_path = os.path.join(data_dir, "roles.json")

        try:
            with open(json_file_path, "r") as f:
                try:
                    guild_data = json.load(f)
                except json.JSONDecodeError:
                    guild_data = {}
        except FileNotFoundError:
            guild_data = {}

        guild_data[str(guild_id)] = {
            "guild_name": guild_name,
            "roles": role_data  # Changed to roles data
        }

        with open(json_file_path, "w") as f:
            json.dump(guild_data, f, indent=4)


        txt_file_path = os.path.join(data_dir, "roles.txt")

        with open(txt_file_path, "a") as f:
            f.write(f"Guild Name: {guild_name}\n")
            f.write(f"Guild ID: {guild_id}\n")
            f.write("Roles:\n")
            for role in role_data:
                f.write(f"  Name: {role['name']}, ID: {role['id']}\n")  # Improved formatting
            f.write("-" * 20 + "\n")

        await ctx.send(f"Cached role IDs and names for guild '{guild_name}' ({guild_id}) to '{json_file_path}' and '{txt_file_path}'.")

    @command(
        name="listroles"
    )
    async def listroles(self, ctx: VitalContext):
        """
        Displays the cached role information in a list format.
        """
        data_dir = "library/data"
        json_file_path = os.path.join(data_dir, "roles.json")

        try:
            with open(json_file_path, "r") as f:
                try:
                    guild_data = json.load(f)
                except json.JSONDecodeError:
                    await ctx.send("Error: Could not decode roles data from JSON.")
                    return
        except FileNotFoundError:
            await ctx.send("Error: Roles data file not found.  Run 'cacheRoles' first.")
            return

        guild_id = str(ctx.guild.id)
        if guild_id not in guild_data:
            await ctx.send("Error: No role data found for this guild. Run 'cacheRoles' first.")
            return

        roles = guild_data[guild_id]["roles"]
        guild_name = guild_data[guild_id]["guild_name"]

        if not roles:
            await ctx.send(f"No roles found for guild '{guild_name}'.")
            return

        # Format the roles into a list for display
        role_list = [f"**{role['name']}**: (ID: {role['id']})" for role in roles]  # Use bold for role name

        # Combine the list into a single string
        output = f"**Roles for {guild_name}:**\n" + "\n".join(role_list)

        await ctx.send(output)