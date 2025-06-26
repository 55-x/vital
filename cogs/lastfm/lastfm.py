"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import pylast
import asyncio
import discord
import typing
import time
import logging
from datetime import datetime, timedelta

from functools import lru_cache
from collections import defaultdict

from discord.ext import commands, tasks
from discord import Embed, Message, Member, ButtonStyle, Interaction
from discord.ext.commands import Cog, command, group, has_permissions, Greedy, cooldown, BucketType, CheckFailure
from discord.utils import format_dt
from discord.ui import Button, View
from typing import Union, Optional, Dict, Any, List, Tuple

from library.vital import VitalSuper
from library import config
from library.utilities.context import VitalContext

from pylast import LastFMNetwork, WSError, NetworkError, MalformedResponseError

# Setup logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class LastFMError(Exception):
    """Base exception for LastFM errors"""
    pass

class RateLimitError(LastFMError):
    """Exception raised when rate limit is hit"""
    pass

class NetworkConnectionError(LastFMError):
    """Exception raised when network connection fails"""
    pass

class LastFMRatelimiter:
    def __init__(self, rate: int, per: float):
        self.rate = rate
        self.per = per
        self.tokens = defaultdict(lambda: self.rate)
        self.last_update = defaultdict(float)
        self.lock = asyncio.Lock()

    async def acquire(self, key: str) -> Optional[float]:
        """Thread-safe token acquisition"""
        async with self.lock:
            now = time.time()
            # Reset tokens if enough time has passed
            if now - self.last_update[key] >= self.per:
                self.tokens[key] = self.rate
                self.last_update[key] = now

            if self.tokens[key] <= 0:
                return self.per - (now - self.last_update[key])

            self.tokens[key] -= 1
            return None

    def release(self, key: str):
        """Release a token back to the pool"""
        asyncio.create_task(self._release(key))

    async def _release(self, key: str):
        """Internal method to release a token"""
        async with self.lock:
            self.tokens[key] = min(self.tokens[key] + 1, self.rate)

class LastFMCache:
    def __init__(self, ttl: int = 30):
        self.cache: Dict[str, Tuple[Any, float]] = {}
        self.ttl = ttl
        self.lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        """Get a value from cache if not expired"""
        async with self.lock:
            if key not in self.cache:
                return None
            value, timestamp = self.cache[key]
            if time.time() - timestamp > self.ttl:
                del self.cache[key]
                return None
            return value

    async def set(self, key: str, value: Any):
        """Set a value in cache with current timestamp"""
        async with self.lock:
            self.cache[key] = (value, time.time())

    async def cleanup(self):
        """Remove expired entries"""
        async with self.lock:
            now = time.time()
            expired = [k for k, (_, ts) in self.cache.items() if now - ts > self.ttl]
            for key in expired:
                del self.cache[key]

class ConfirmLastFMRemovalView(View):
    def __init__(self, ctx: VitalContext, callback):
        super().__init__(timeout=30)
        self.ctx = ctx
        self.callback = callback
        self.message: Optional[Message] = None

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.delete()
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Approve", style=ButtonStyle.green)
    async def approve(self, interaction: Interaction, button: Button):
        if interaction.user != self.ctx.author:
            await interaction.response.send_message(
                "You can't interact with this!",
                ephemeral=True
            )
            return

        try:
            await interaction.response.defer()
            await self.callback(approved=True)
        except Exception as e:
            logger.error(f"Error in LastFM removal approval: {e}", exc_info=True)
            await interaction.followup.send(
                "An error occurred processing your request.",
                ephemeral=True
            )
        finally:
            self.stop()

    @discord.ui.button(label="Decline", style=ButtonStyle.danger)
    async def decline(self, interaction: Interaction, button: Button):
        if interaction.user != self.ctx.author:
            await interaction.response.send_message(
                "You can't interact with this!",
                ephemeral=True
            )
            return

        try:
            await interaction.response.defer()
            await self.callback(approved=False)
        except Exception as e:
            logger.error(f"Error in LastFM removal decline: {e}", exc_info=True)
            await interaction.followup.send(
                "An error occurred processing your request.",
                ephemeral=True
            )
        finally:
            self.stop()

class LastFM(Cog, name="LastFM"):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.network = pylast.LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )
        # Add rate limiters
        self.global_ratelimiter = LastFMRatelimiter(rate=200, per=60.0)  # 200 requests per minute
        self.user_ratelimiter = LastFMRatelimiter(rate=5, per=10.0)  # 5 requests per 10 seconds per user
        self.error_counts: Dict[int, int] = defaultdict(int)
        self.cache = LastFMCache(ttl=30)  # 30 second cache TTL
        self.cleanup_task.start()
        self.cache_cleanup_task.start()

    def cog_unload(self):
        """Cleanup when cog is unloaded"""
        self.cleanup_task.cancel()
        self.cache_cleanup_task.cancel()

    @tasks.loop(hours=1)
    async def cleanup_task(self):
        """Cleanup error counts periodically"""
        try:
            self.error_counts.clear()
            logger.debug("Cleared error counts")
        except Exception as e:
            logger.error(f"Error in cleanup task: {e}", exc_info=True)

    @tasks.loop(minutes=5)
    async def cache_cleanup_task(self):
        """Cleanup expired cache entries"""
        try:
            await self.cache.cleanup()
            logger.debug("Cleaned up expired cache entries")
        except Exception as e:
            logger.error(f"Error in cache cleanup task: {e}", exc_info=True)

    async def handle_lastfm_error(self, ctx: VitalContext, error: Exception) -> bool:
        """
        Handle LastFM API errors
        Returns True if error was handled, False if it should be re-raised
        """
        error_msg = None
        
        if isinstance(error, WSError):
            if "rate limit" in str(error).lower():
                error_msg = "Last.fm API rate limit reached. Please try again in a few minutes."
                raise RateLimitError(error_msg)
            else:
                error_msg = "Last.fm API error occurred. Please try again later."
        elif isinstance(error, NetworkError):
            error_msg = "Unable to connect to Last.fm. Please try again later."
            raise NetworkConnectionError(error_msg)
        elif isinstance(error, MalformedResponseError):
            error_msg = "Received invalid response from Last.fm. Please try again later."
        elif isinstance(error, ValueError):
            if "user not linked" in str(error):
                error_msg = "Your Last.fm account is not properly linked. Please try logging in again with `lastfm login`."
        elif isinstance(error, (RateLimitError, NetworkConnectionError)):
            error_msg = str(error)
        
        if error_msg:
            self.error_counts[ctx.author.id] += 1
            if self.error_counts[ctx.author.id] >= 5:
                error_msg += "\n\nTip: You seem to be having persistent issues. Try reconnecting your account with `lastfm login`."
            
            await ctx.warn(error_msg)
            logger.warning(f"LastFM error for user {ctx.author.id}: {str(error)}")
            return True
            
        return False

    async def fetch_lastfm_data(self, username: str, include_track: bool = True) -> Dict[str, Any]:
        """Fetch LastFM data with caching"""
        cache_key = f"{username}:{include_track}"
        
        # Try to get from cache first
        if cached_data := await self.cache.get(cache_key):
            return cached_data
            
        try:
            user = self.network.get_user(username)
            if user is None:
                raise ValueError("user not linked")

            result: Dict[str, Any] = {
                "username": user.name,
                "icon": user.get_image(3),  # Extra Large (Higher Quality)
                "registered": user.get_registered(),
                "scrobbles": user.get_playcount(),
            }

            if include_track:
                np_track = user.get_now_playing()
                if not np_track:
                    result.update({
                        "nowplaying": None,
                        "nowplaying_url": None,
                        "nowplaying_artist": None,
                        "nowplaying_artist_url": None,
                        "nowplaying_album": None,
                        "nowplaying_cover": None,
                        "playcount": None
                    })
                else:
                    result.update({
                        "nowplaying": np_track.get_name(),
                        "nowplaying_url": np_track.get_url(),
                        "nowplaying_artist": np_track.get_artist().get_name(),
                        "nowplaying_artist_url": np_track.get_artist().get_url(),
                        "nowplaying_album": np_track.get_album().get_name() if np_track.get_album() else None,
                        "nowplaying_cover": np_track.get_cover_image(3),  # Extra Large
                        "playcount": np_track.get_userplaycount(),
                    })

            # Cache the result
            await self.cache.set(cache_key, result)
            return result
            
        except Exception as e:
            logger.error(f"Error fetching LastFM data for {username}: {str(e)}")
            raise

    async def get_lastfm_user(
            self,
            user: discord.User | discord.Member | None = None,
            all_data: bool = False
        ) -> Optional[dict]:
        """Get LastFM user data with rate limiting and error handling"""
        if user is None:
            return "Please **provide** a user."

        # Check rate limits
        if retry_after := await self.user_ratelimiter.acquire(str(user.id)):
            raise commands.CommandOnCooldown(commands.Cooldown(5, 10.0), retry_after)

        if retry_after := await self.global_ratelimiter.acquire("global"):
            raise commands.CommandOnCooldown(commands.Cooldown(200, 60.0), retry_after)

        try:
            username = await self.bot.db.fetchval(
                "SELECT username FROM lastfm WHERE user_id = $1",
                user.id
            )
            
            if not username:
                return None
                
            return await self.fetch_lastfm_data(username, all_data)
            
        except Exception as e:
            logger.error(f"Error getting LastFM user data: {e}", exc_info=True)
            raise
        finally:
            # Release rate limit tokens
            self.user_ratelimiter.release(str(user.id))
            self.global_ratelimiter.release("global")

    @group(
        name='lastfm',
        usage="<subcommand> (args)",
        example="login",
        aliases=[
            "fm",
            "lfm"
        ],
        invoke_without_command=True
    )
    @cooldown(1, 2.5, BucketType.user)
    async def lastfm(self, ctx: VitalContext, user: discord.User | discord.Member = None):
        """
        View your Last.fm statistics.
        """

        if not user:
            return await ctx.send_help()
        
    @lastfm.command(
        name="login",
        usage="login",
        example="login",
        aliases=["connect", "signin"]
    )
    @cooldown(1, 30, BucketType.user)
    async def lastfm_login(self, ctx: VitalContext):
        """
        Login and authenticate the bot to use your Last.fm account
        """

        await ctx.message.add_reaction("📩")

        network = pylast.LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )
        skg = pylast.SessionKeyGenerator(network)

        auth_url = skg.get_web_auth_url()
        try:
            await ctx.author.send(
                embed=Embed(
                    title="Connect your Last.FM account",
                    description=(
                        f"Authorize **{self.bot.user.name}** to use your Last.fm account [here]({auth_url}). Your library's data will be indexed to power whoknows commands and others.\n\n"
                        f"If you want to remove your account, run `lastfm logout` and visit your [Last.fm settings](https://last.fm/settings/applications)."
                    ),
                    colour=config.Color.info,
                ).set_author(
                    name=ctx.author.name,
                    icon_url=ctx.author.display_avatar
                ).set_footer(
                    icon_url="https://cdn.discordapp.com/emojis/1362874894223806667.png",
                    text="Reconnecting your account will not fix sync issues"
                )
            )
        except discord.Forbidden:
            return await ctx.warn("Please enable direct messages to use this command.")

        message = await ctx.author.send(embed=Embed(
            colour=0xD51007,
            description=f"{config.Emote.loading} Waiting for Last.fm authorization..."
        ))

        for _ in range(45):
            try:
                key = skg.get_web_auth_session_key_username(auth_url)
                if key:
                    break
            except pylast.WSError:
                await asyncio.sleep(2)

        if not key:
            await ctx.warn("You didn't authorize in time. Please try `,lastfm login` again.")
            return

        await self.bot.db.execute(
            """
            INSERT INTO lastfm (user_id, username, session_key)
            VALUES ($1, $2, $3)
            """,
            ctx.author.id,
            key[1],
            key[0]
        )

        await asyncio.sleep(2)
        await message.edit(
            embed=Embed(
                colour=0xD51007,
                description=f"{config.Emote.Music.lastfm} {ctx.author.mention}: Your **Last.fm** username has been set to [`{key[1]}`](https://www.last.fm/user/{key[1]})"
            )
        )
    
    @lastfm.command(
        name="logout",
        aliases=["reset", "disconnect", "signout"]
    )
    @cooldown(1, 30, BucketType.user)
    async def lastfm_logout(self, ctx: VitalContext):
        """
        Remove your Last.fm account with weed's internal system
        """

        check = await self.bot.db.fetchrow(
            """SELECT * FROM lastfm WHERE user_id = $1""",
            ctx.author.id
        )
        if not check:
            return await ctx.deny("You aren't connected to Last.fm.")

        embed = Embed(
            colour=config.Color.warn,
            description=(
                f"{config.Emote.warn} {ctx.author.mention}: Are you sure that you would like to remove your **Last.FM** account?\n"
                f"Crowns that you have in other servers will be **removed** and **not restored**!"
            )
        )

        async def handle_response(approved: bool):
            if approved:
                await self.bot.db.execute(
                    """DELETE FROM lastfm WHERE user_id = $1""", ctx.author.id
                )
                await view.message.edit(
                    view=None,
                    embed=Embed(
                        colour=config.Color.approve,
                        description=(
                            f"{config.Emote.approve} {ctx.author.mention}: Your account has been removed. Unauthorize [{self.bot.user.name}](https://www.last.fm/settings/applications) here."
                        )
                    )
                )
            else:
                await view.message.edit(
                    embed=discord.Embed(
                        description=f"{config.Emote.Music.lastfm} {ctx.author.mention}: Remember to unauthorize [{self.bot.user.name}](https://www.last.fm/settings/applications) here."
                    ),
                    view=None
                )
                await asyncio.sleep(5)
                await ctx.message.delete()
                return await view.message.delete()

        view = ConfirmLastFMRemovalView(ctx, handle_response)
        view.message = await ctx.send(embed=embed, view=view)

    @lastfm.command(
        name="nowplaying",
        usage="(user)",
        example="@ozu",
        aliases=["np", "playing"]
    )
    @cooldown(1, 2.5, BucketType.user)
    async def lastfm_nowplaying(self, ctx: VitalContext, user: discord.Member | discord.User = None):
        """
        View a user's or your currently playing track.
        """

        if not user:
            user = ctx.author
            message_type = "your"
        else:
            message_type = f"{user.name}'s"
            
        start_time = time.time()

        username = await self.bot.db.fetchval(
            "SELECT username FROM lastfm WHERE user_id = $1",
            user.id,
        )
        if not username:
            raise CheckFailure(f"**{user.display_name}** isn't connected to Last.fm!")
        
        message = await ctx.send(
            embed=Embed(
                colour=config.Color.default,
                description=f"{config.Emote.loading} {ctx.author.mention}: Loading {message_type} currently playing track..."
            ).set_footer(
                text="Estimated time: 3-4 seconds due to API latency."
            )
        )

        x = await self.get_lastfm_user(user)
        
        if not x:
            if user == ctx.author:
                user_type = "You aren't" 
            else:
                user_type = f"{user.mention} isn't"
            return await message.edit(
                embed=Embed(
                    color=config.Color.warn,
                    description=f"{config.Emote.warn} {ctx.author.mention}: {user_type} currently playing anything."
                )
            )
        
        username = x["username"]
        icon = x["icon"]
        track = x["nowplaying"] # Gets the now playing track name.
        track_cover = x["nowplaying_cover"]
        artist = x["nowplaying_artist"]
        album = x["nowplaying_album"]
        url = x["nowplaying_url"]
        artist_url = x["nowplaying_artist_url"]
        playcount = x["playcount"]
        scrobbles = x["scrobbles"]

        if not track:
            return await ctx.deny(f"{username} isn't playing anything.")

        embed = discord.Embed(
            colour=await ctx.dominant(ctx, image=track_cover)
        )

        embed.add_field(
            name="Track",
            value=f"[{track}]({url})",
            inline=True
        )

        embed.add_field(
            name="Artist",
            value=f"[{artist}]({artist_url})",
            inline=True
        )

        load_time = time.time() - start_time
        load_time_str = f"{load_time:.2f} seconds"

        embed.set_footer(
            text=f"Playcount: {playcount} ∙ Total Scrobbles: {scrobbles} ∙ Album: {album} ∙ Loaded in {load_time_str}"
        )

        embed.set_author(
            name=f"Last.fm: {username}",
            icon_url=icon
        )

        embed.set_thumbnail(
            url=track_cover
        )

        embed.description = None

        e = await message.edit(embed=embed)

        await e.add_reaction("👍")
        await e.add_reaction("👎")

        await asyncio.sleep(2.5)

        embed.set_footer(
            text=f"Playcount: {playcount} ∙ Total Scrobbles: {scrobbles} ∙ Album: {album}"
        )

        await message.edit(embed=embed)

    @lastfm.command(
        name="profile",
        usage="(user)",
        example="@user",
        aliases=["stats", "info"]
    )
    @cooldown(1, 5, BucketType.user)
    async def lastfm_profile(self, ctx: VitalContext, user: discord.Member | discord.User = None):
        """View detailed Last.fm profile statistics"""
        if not user:
            user = ctx.author

        try:
            data = await self.get_lastfm_user(user, all_data=True)
            if isinstance(data, str):
                return await ctx.warn(data)

            registered_date = datetime.fromtimestamp(data["registered"])
            days_registered = (datetime.now() - registered_date).days
            avg_scrobbles = data["scrobbles"] / max(days_registered, 1)

            embed = discord.Embed(
                colour=config.Color.default,
                title=f"Last.fm Profile: {data['username']}"
            )
            
            embed.add_field(
                name="Registration Date",
                value=format_dt(registered_date, "D"),
                inline=True
            )
            embed.add_field(
                name="Days on Last.fm",
                value=f"{days_registered:,} days",
                inline=True
            )
            embed.add_field(
                name="Total Scrobbles",
                value=f"{data['scrobbles']:,}",
                inline=True
            )
            embed.add_field(
                name="Average Daily Scrobbles",
                value=f"{avg_scrobbles:.1f}",
                inline=True
            )
            
            if data.get("nowplaying"):
                embed.add_field(
                    name="Currently Playing",
                    value=f"[{data['nowplaying']}]({data['nowplaying_url']}) by [{data['nowplaying_artist']}]({data['nowplaying_artist_url']})",
                    inline=False
                )

            embed.set_thumbnail(url=data["icon"])
            await ctx.send(embed=embed)

        except Exception as e:
            if not await self.handle_lastfm_error(ctx, e):
                raise

    @lastfm.command(
        name="recent",
        usage="(user)",
        example="@user",
        aliases=["history", "tracks"]
    )
    @cooldown(1, 5, BucketType.user)
    async def lastfm_recent(self, ctx: VitalContext, user: discord.Member | discord.User = None):
        """View recently played tracks"""
        if not user:
            user = ctx.author

        try:
            username = await self.bot.db.fetchval(
                "SELECT username FROM lastfm WHERE user_id = $1",
                user.id
            )
            if not username:
                return await ctx.warn(f"**{user.display_name}** isn't connected to Last.fm!")

            # Check rate limits
            if retry_after := self.user_ratelimiter.is_ratelimited(str(user.id)):
                raise commands.CommandOnCooldown(commands.Cooldown(5, 10.0), retry_after)

            lastfm_user = self.network.get_user(username)
            recent_tracks = lastfm_user.get_recent_tracks(limit=5)

            if not recent_tracks:
                return await ctx.warn(f"**{user.display_name}** hasn't played any tracks recently!")

            embed = discord.Embed(
                colour=config.Color.default,
                title=f"Recent Tracks for {username}"
            )

            for i, track in enumerate(recent_tracks, 1):
                played_at = format_dt(datetime.fromtimestamp(int(track.timestamp))) if track.timestamp else "Now Playing"
                embed.add_field(
                    name=f"{i}. {track.track.title}",
                    value=f"By {track.track.artist}\n{played_at}",
                    inline=False
                )

            embed.set_footer(text=f"Total Scrobbles: {lastfm_user.get_playcount():,}")
            await ctx.send(embed=embed)

        except Exception as e:
            if not await self.handle_lastfm_error(ctx, e):
                raise

    @lastfm.command(
        name="topartists",
        usage="(user) (period)",
        example="@user weekly",
        aliases=["artists", "ta"]
    )
    @cooldown(1, 5, BucketType.user)
    async def lastfm_topartists(
        self, 
        ctx: VitalContext, 
        user: Optional[discord.Member | discord.User] = None,
        period: str = "overall"
    ):
        """View top artists (period: overall, 7day, 1month, 3month, 6month, 12month)"""
        if not user:
            user = ctx.author

        valid_periods = {
            "overall": "Overall",
            "7day": "Weekly",
            "1month": "Monthly",
            "3month": "3 Months",
            "6month": "6 Months",
            "12month": "Yearly"
        }

        if period not in valid_periods:
            return await ctx.warn(f"Invalid period! Choose from: {', '.join(valid_periods.keys())}")

        try:
            username = await self.bot.db.fetchval(
                "SELECT username FROM lastfm WHERE user_id = $1",
                user.id
            )
            if not username:
                return await ctx.warn(f"**{user.display_name}** isn't connected to Last.fm!")

            # Check rate limits
            if retry_after := self.user_ratelimiter.is_ratelimited(str(user.id)):
                raise commands.CommandOnCooldown(commands.Cooldown(5, 10.0), retry_after)

            lastfm_user = self.network.get_user(username)
            top_artists = lastfm_user.get_top_artists(period=period, limit=10)

            if not top_artists:
                return await ctx.warn(f"**{user.display_name}** hasn't listened to any artists in this period!")

            embed = discord.Embed(
                colour=config.Color.default,
                title=f"Top Artists for {username} ({valid_periods[period]})"
            )

            for i, artist in enumerate(top_artists, 1):
                embed.add_field(
                    name=f"{i}. {artist.item.name}",
                    value=f"Plays: {artist.weight:,}",
                    inline=False
                )

            await ctx.send(embed=embed)

        except Exception as e:
            if not await self.handle_lastfm_error(ctx, e):
                raise

    @lastfm.command(
        name="toptracks",
        usage="(user) (period)",
        example="@user weekly",
        aliases=["tracks", "tt"]
    )
    @cooldown(1, 5, BucketType.user)
    async def lastfm_toptracks(
        self, 
        ctx: VitalContext, 
        user: Optional[discord.Member | discord.User] = None,
        period: str = "overall"
    ):
        """View top tracks (period: overall, 7day, 1month, 3month, 6month, 12month)"""
        if not user:
            user = ctx.author

        valid_periods = {
            "overall": "Overall",
            "7day": "Weekly",
            "1month": "Monthly",
            "3month": "3 Months",
            "6month": "6 Months",
            "12month": "Yearly"
        }

        if period not in valid_periods:
            return await ctx.warn(f"Invalid period! Choose from: {', '.join(valid_periods.keys())}")

        try:
            username = await self.bot.db.fetchval(
                "SELECT username FROM lastfm WHERE user_id = $1",
                user.id
            )
            if not username:
                return await ctx.warn(f"**{user.display_name}** isn't connected to Last.fm!")

            # Check rate limits
            if retry_after := self.user_ratelimiter.is_ratelimited(str(user.id)):
                raise commands.CommandOnCooldown(commands.Cooldown(5, 10.0), retry_after)

            lastfm_user = self.network.get_user(username)
            top_tracks = lastfm_user.get_top_tracks(period=period, limit=10)

            if not top_tracks:
                return await ctx.warn(f"**{user.display_name}** hasn't listened to any tracks in this period!")

            embed = discord.Embed(
                colour=config.Color.default,
                title=f"Top Tracks for {username} ({valid_periods[period]})"
            )

            for i, track in enumerate(top_tracks, 1):
                embed.add_field(
                    name=f"{i}. {track.item.title}",
                    value=f"By {track.item.artist}\nPlays: {track.weight:,}",
                    inline=False
                )

            await ctx.send(embed=embed)

        except Exception as e:
            if not await self.handle_lastfm_error(ctx, e):
                raise

    async def cog_command_error(self, ctx: VitalContext, error: Exception):
        """Handle LastFM-specific command errors"""
        if isinstance(error, commands.CommandOnCooldown):
            await ctx.warn(f"This command is on cooldown. Try again in {error.retry_after:.1f} seconds.")
            return
            
        elif isinstance(error, commands.MissingPermissions):
            await ctx.warn("You don't have permission to use this command.")
            return
            
        elif isinstance(error, commands.CheckFailure):
            await ctx.warn(str(error))
            return
            
        elif isinstance(error, (WSError, NetworkError, MalformedResponseError)):
            if not await self.handle_lastfm_error(ctx, error):
                await ctx.warn("An error occurred while communicating with Last.fm. Please try again later.")
            return
            
        # Log unexpected errors
        logger.error(f"Unexpected error in LastFM cog: {str(error)}", exc_info=error)
        await ctx.warn("An unexpected error occurred. Please try again later.")