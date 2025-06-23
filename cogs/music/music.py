"""
Vita © 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
import json
import random
import asyncio
import pomice
import time
import pylast 
from asyncio import Queue, TimeoutError
from datetime import timedelta
from typing import Literal

from pylast import LastFMNetwork
from pylast import Node
from async_timeout import timeout
from discord import Attachment, Embed, Member, Message, VoiceState
from discord.ext.commands import Cog, CommandError, command, group, BucketType, cooldown, hybrid_command, CheckFailure
from pomice import NodePool, NoNodesAvailable, Player, Playlist, Track, Equalizer, Node
from discord.utils import utcnow

from library import config

from library.vital import VitalSuper
from library.utilities.context import VitalContext
from library.tools import shorten, human_timedelta, format_duration
from library.tools import Position, Percentage
from functools import partial
from asyncio import get_event_loop

import logging

class VitalPlayer(Player):
    def __init__(
            self,
            *args,
            **kwargs
        ) -> None:
        super().__init__(*args, **kwargs)
        self.queue: Queue = Queue()
        self.track: Track = None
        self.loop: Literal["track", "queue", False] = False
        self.waiting: bool = False
        self.invoke_id: int = None

    async def insert(self, track: Track, bump: bool = False) -> Track:
        if bump:
            queue = self.queue._queue
            queue.insert(0, track)
        else:
            await self.queue.put(track)

        return track

    async def next(self) -> Track:
        if self.is_playing or self.waiting:
            return

        self.waiting = True
        if self.loop == "track" and self.track:
            pass
        else:
            try:
                async with timeout(180):
                    self.track = await self.queue.get()
            except TimeoutError:
                if text_channel := self.guild.get_channel(self.invoke_id):
                    if self.channel.mention:

                        await text_channel.warn(
                            f"Vital has left {self.channel.mention} due to **3 minutes** of inactivity.",
                        )
                    else:
                        return

                return await self.destroy()

        self.waiting = False

        if self.loop == "queue":
            await self.queue.put(self.track)

        channel = self.guild.get_channel(self.invoke_id)

        message = await channel.send(
            embed=Embed(
                description=(
                    f"{config.Emote.search} Searching for the track..."
                )
            )
        )

        await self.play(self.track)

        if (
            text_channel := self.guild.get_channel(self.invoke_id)
        ) and self.loop != "track":
            
            if self.track.track_type.value == "spotify":
                emote = config.Emote.Music.spotify
            elif self.track.track_type.value == "apple_music":
                emote = config.Emote.Music.apple
            elif self.track.track_type.value == "soundcloud":
                emote = config.Emote.Music.soundcloud
            elif self.track.track_type.value == "youtube":
                emote = config.Emote.Music.youtube
            else:
                emote = "🎵"
        
            await message.edit(
                embed=Embed(
                    description=(
                        f"{emote} Now playing [**{self.track.title}**]({self.track.uri}) in {self.channel.mention} [{self.track.requester.mention}]"
                    )
                ).set_footer(
                    text="If you have LastFM connected, Vital will scrobble this song."
                )
            )

    async def skip(self) -> Track:
        if self.is_paused:
            await self.set_pause(False)

        return await self.stop()

logger = logging.getLogger()

class Music(Cog):
    def __init__(self, bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.network = pylast.LastFMNetwork(
            api_key=config.Authorization.LastFM.api_key,
            api_secret=config.Authorization.LastFM.client_secret
        )

    async def cog_load(self) -> None:
        if not hasattr(self.bot, "node"):
            self.bot.node = await NodePool().create_node(
                bot=self.bot,
                identifier="vital",
                host="lava-v4.ajieblogs.eu.org",
                password="https://dsc.gg/ajidevserver",
                port=443,
                secure=True
            )

    @Cog.listener()
    async def on_pomice_track_end(
        self,
        player: VitalPlayer,
        track: Track,
        reason: str,
    ) -> None:
        await player.next()

    @Cog.listener()
    async def on_voice_state_update(
        self, member: Member, before: VoiceState, after: VoiceState
    ) -> None:
        if not member.id == self.bot.user.id:
            return

        if not hasattr(self.bot, "node") or not (
            player := self.bot.node.get_player(member.guild.id)
        ):
            return

        if not after.channel:
            
            for member in self.channel.members:
                if not member.bot:
                    self.clear_now_playing(member)

            await player.destroy()

    async def scrobble_track(self, player: VitalPlayer, member: discord.User) -> None:
        try:
            record = await self.bot.db.fetchrow(
                """
                SELECT session_key FROM lastfm
                WHERE user_id = $1
                """,
                member.id
            )

            if not record:
                return

            session_key = record['session_key']

            user_network = LastFMNetwork(
                api_key=str(config.Authorization.LastFM.api_key),
                api_secret=str(config.Authorization.LastFM.client_secret),
                session_key=str(session_key)
            )

            loop = get_event_loop()
            await loop.run_in_executor(
                None,
                partial(
                    user_network.update_now_playing,
                    artist=str(player.current.author),
                    title=str(player.current.title),
                    duration=int(player.current.length)
                )
            )

            track_length = player.current.length / 1000
            scrobble_threshold = min(track_length * 0.5, 240)

            while player.current and player.is_playing:
                if player.position >= scrobble_threshold:
                    await loop.run_in_executor(
                        None,
                        partial(
                            user_network.scrobble,
                            artist=str(player.current.author),
                            title=str(player.current.title),
                            timestamp=int(time.time())
                        )
                    )
                    print(f"Added scrobble to user {member.name} ({member.id})")
                    break
                await asyncio.sleep(1)

        except Exception as e:
            logger.error(f"Failed to scrobble for user {member.id}: {e}")

    async def clear_now_playing(self, member: discord.User) -> None:
        try:
            record = await self.bot.db.fetchrow(
                """
                SELECT session_key FROM lastfm
                WHERE user_id = $1
                """,
                member.id
            )

            if not record:
                return

            session_key = record['session_key']

            user_network = LastFMNetwork(
                api_key=str(config.Authorization.LastFM.api_key),  # Convert to string
                api_secret=str(config.Authorization.LastFM.client_secret),  # Convert to string
                session_key=str(session_key)  # Convert to string
            )

            loop = get_event_loop()
            await loop.run_in_executor(
                None,
                partial(
                    user_network.update_now_playing,
                    artist=None,
                    title=None
                )
            )

        except Exception as e:
            logger.error(f"Failed to clear now playing for user {member.id}: {e}")

    async def get_player(self, ctx: VitalContext, *, connect: bool = False) -> VitalPlayer:
        if not hasattr(self.bot, "node"):
            raise CommandError(
                "The **connection** to the **node** hasn't been established!"
            )

        if not (voice := ctx.author.voice):
            raise CommandError("You're not connected to a **voice channel**!")

        elif (bot_voice := ctx.guild.me.voice) and (
            voice.channel.id != bot_voice.channel.id
        ):
            raise CommandError("You're not connected to my **voice channel**!")

        if not ctx.guild.me.voice or not (
            player := self.bot.node.get_player(ctx.guild.id)
        ):
            if not connect:
                raise CommandError("I'm not connected to a **Voice Channel**!")
            else:
                try:
                    await ctx.author.voice.channel.connect(
                        cls=VitalPlayer, self_deaf=True
                    )
                except NoNodesAvailable:
                    raise CommandError(
                        "The **connection** to the **node** hasn't been established!"
                    )

                player = self.bot.node.get_player(ctx.guild.id)
                player.invoke_id = ctx.channel.id
                await player.set_volume(65)

        return player
    
    @command(
        name='providers',
        aliases=['vitalproviders']
    )
    async def providers(self, ctx: VitalContext) -> Message:
        """
        View the accepted list of providers.
        """

        embed = Embed(
            title="Vital Music"
        ).add_field(
            name="Accepted Providers",
            value=(
                "[Soundcloud](https://soundcloud.com)\n"
                "[Spotify](https://spotify.com)\n"
                "[Youtube](https://youtube.com)\n"
                "[Apple Music](https://music.apple.com)\n"
                "[Deezer (Limited Usage)](https://deezer.com)\n"
                "[HTTP Streaming](https://en.wikipedia.org/wiki/HTTP_Live_Streaming)\n"
                "[Audio Attachment (MP4/MP3/WAV)](https://support.discord.com/hc/en-us/articles/25444343291031-File-Attachments-FAQ)\n"
                "Many More..."
            )
        ).set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.display_avatar
        ).set_footer(
            text="Youtube may be slower due to API restictions..."
        )

        await ctx.send(embed=embed)

    @command(
        name="current",
        aliases=['playing']
    )
    async def current(self, ctx: VitalContext) -> Message:
        """
        View the current track
        """
        player: VitalPlayer = await self.get_player(ctx)

        if not player.current:
            return await ctx.warn("There isn't a track **currently** playing.")
        
        # Emote selection logic
        if player.current.track_type.value == "spotify":
            emote = config.Emote.Music.spotify
        elif player.current.track_type.value == "apple_music":
            emote = config.Emote.Music.apple_music
        elif player.current.track_type.value == "soundcloud":
            emote = config.Emote.Music.soundcloud
        elif player.current.track_type.value == "youtube":
            emote = config.Emote.Music.youtube
        else:
            emote = "🎵"

        return await ctx.send(
            embed=Embed(
                description=f"{emote} Listening to: [**{shorten(player.current.title, 23)}**]({player.current.uri}) "
                    + (
                        f"by **[{player.current.author}]({player.current.uri})** "
                        if player.current.track_type.value == "spotify"
                        else ""
                    )
                    + f"[{player.current.requester.mention}] `{format_duration(player.position)}`/`{format_duration(player.track.length)}`"
            )       
        )

    @command(
        name="play",
        usage="(query/playlist name)",
        example="Caroline Sombr or pl:playlist1",
        aliases=["queue", "q", "p"],
    )
    async def play(self, ctx: VitalContext, *, query: str | Attachment = None) -> None:
        """
        Queue a track or playlist
        Use pl: prefix to play your playlists (e.g. pl:myplaylist)
        """
        player: VitalPlayer = await self.get_player(ctx, connect=True)

        # Handle queue display
        if not query and ctx.invoked_with in ("queue", "q"):
            return await self._display_queue(ctx, player)

        if not query:
            return await ctx.send_help()

        # Handle playlist playback
        if isinstance(query, str) and query.lower().startswith("pl:"):
            return await self._play_playlist(ctx, player, query[3:].strip())

        # Handle file attachment
        if not isinstance(query, str):
            query = query.url

        try:
            result: list[Track] | Playlist = await player.get_tracks(query=query, ctx=ctx)
        except:
            return await ctx.warn("No **results** were found")

        if not result:
            return await ctx.warn("No **results** were found")

        if isinstance(result, Playlist):
            for track in result.tracks:
                await player.insert(track)

            await ctx.channel.neutral(
                f"Enqueued **{result.track_count} tracks** from [**{result.name}**]({result.uri}) [{ctx.author.mention}]",
            )
        else:
            track = result[0]
            await player.insert(track)
            if player.is_playing:
                await ctx.channel.neutral(
                    f"Enqueued [**{track.title}**]({track.uri}) [{track.requester.mention}]",
                )

        if not player.is_playing:
            await player.next()
            if player.invoke_id != ctx.channel.id:
                await ctx.message.add_reaction(config.Emote.approve)

    async def _play_playlist(self, ctx: VitalContext, player: VitalPlayer, playlist_name: str) -> None:
        """Helper method to play tracks from a playlist"""
        
        # Fetch playlist
        playlist = await self.bot.db.fetchrow(
            """
            SELECT * FROM music.playlist
            WHERE (user_id = $1 OR visability = 'public')
            AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )

        if not playlist:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        if not playlist['tracks']:
            return await ctx.warn("This playlist is empty!")

        # Update play count
        await self.bot.db.execute(
            """
            UPDATE music.playlist
            SET total_plays = total_plays + 1
            WHERE playlist_name = $1
            """,
            playlist_name
        )

        # Add tracks to queue
        tracks_added = 0
        for track_data in playlist['tracks']:
            try:
                result = await player.get_tracks(query=track_data['uri'], ctx=ctx)
                if result and not isinstance(result, Playlist):
                    track = result[0]
                    await player.insert(track)
                    tracks_added += 1

                    # Log to history
                    await self.bot.db.execute(
                        """
                        INSERT INTO music.playlist_history 
                        (user_id, playlist_name, track)
                        VALUES ($1, $2, $3)
                        """,
                        ctx.author.id, playlist_name, json.dumps(track_data)
                    )
            except:
                continue

        if tracks_added == 0:
            return await ctx.warn("Failed to load any tracks from the playlist")

        await ctx.channel.neutral(
            f"Enqueued **{tracks_added} tracks** from playlist **{playlist_name}** [{ctx.author.mention}]"
        )

        if not player.is_playing:
            await player.next()
            if player.invoke_id != ctx.channel.id:
                await ctx.message.add_reaction(config.Emote.approve)

    async def _display_queue(self, ctx: VitalContext, player: VitalPlayer) -> None:
        """Helper method to display the current queue"""
        
        if not (queue := player.queue._queue):
            return await ctx.send_help()

        emote_map = {
            "spotify": config.Emote.Music.spotify,
            "apple_music": config.Emote.Music.apple_music,
            "soundcloud": config.Emote.Music.soundcloud,
            "youtube": config.Emote.Music.youtube
        }

        tracks = []
        
        # Add currently playing track
        if track := player.current:
            emote = emote_map.get(track.track_type.value, "🎵")
            current_track = (
                f"{emote} Listening to: [**{shorten(track.title, 23)}**]({track.uri}) "
                + (f"by **{track.author}** " if track.track_type.value == "spotify" else "")
                + f"[{track.requester.mention}]\n"
            )

            if not track.is_stream:
                remaining = int(track.length / 1000) - int(player.position / 1000)
                time_left = human_timedelta(utcnow() - timedelta(seconds=remaining), suffix=False)
                current_track += f"**{time_left}** left of this track `{format_duration(player.position)}`/`{format_duration(track.length)}`\n"

            tracks.append(current_track)

        # Add queued tracks
        for track in queue:
            emote = emote_map.get(track.track_type.value, "🎵")
            tracks.append(
                f"{emote} `{len(tracks)}.` [**{shorten(track.title, 23)}**]({track.uri}) - {track.requester.mention}\n"
            )

        return await ctx.paginate(
            Embed(
                title=f"Queue in {player.channel.name}",
                description="".join(tracks),
            ),
            chunk_after=11,
            entry_difference=1,
            display_entries=False,
            text="track queued|tracks queued",
        )

    @command(
        name="seek",
        usage="(position)",
        example="+30s",
        aliases=[
            "ff",
            "rw",
        ],
    )
    async def seek(self, ctx: VitalContext, position: str) -> None:
        """
        Seek to a specific position of a track.
        """
        
        player: VitalPlayer = await self.get_player(ctx)

        if not player.current:
            return await ctx.warn("There isn't a track **currently** playing.")

        await player.seek(max(0, min(position, player.current.length)))
        await ctx.message.add_reaction(config.Emote.approve)

    @command(
        name="skip",
        aliases=["sk"],
    )
    async def skip(self, ctx: VitalContext) -> None:
        """
        Skip the current track.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not player.queue._queue:
            return await ctx.warn("The **queue** is empty!")

        await player.skip()
        await ctx.message.add_reaction(config.Emote.Music.next)

    @command(name="pause", aliases=["stop"])
    async def pause(self, ctx: VitalContext) -> None:
        """
        Pause the track.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if player.is_paused:
            return await ctx.warn("There isn't a track **currently** playing.")

        await player.set_pause(True)
        await ctx.message.add_reaction("⏸️")

    @command(
        name="resume",
        aliases=["unpause"],
    )
    async def resume(self, ctx: VitalContext) -> None:
        """
        Resume the track.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not player.is_paused:
            return await ctx.warn("The **track** isn't paused")

        await player.set_pause(False)
        await ctx.message.add_reaction("⏯️")

    @command(
        name="shuffle",
        aliases=["mix"],
    )
    async def shuffle(self, ctx: VitalContext) -> None:
        """
        Shuffle the music queue.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not (queue := player.queue._queue):
            return await ctx.warn("The **queue** is empty!")

        random.shuffle(queue)
        await ctx.message.add_reaction("🔀")

    @command(
        name="movetrack",
        usage="(track index) (new index)",
        example="2 1",
    )
    async def move_track(self, ctx: VitalContext, index: int, new_index: int) -> Message:
        """
        Move a track in the queue.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not (queue := player.queue._queue):
            return await ctx.warn("The **queue** is empty!")

        if index < 1 or index > len(queue):
            return await ctx.warn(
                f"The **index** must be between `1` and `{len(queue)}`"
            )

        if new_index < 1 or new_index > len(queue):
            return await ctx.warn(
                f"The **new index** must be between `1` and `{len(queue)}`"
            )

        track = queue[index - 1]
        del queue[index - 1]
        queue.insert(new_index - 1, track)

        return await ctx.approve(
            f"Moved [**{track.title}**]({track.uri}) to index `{new_index}`"
        )

    @command(
        name="remove",
        usage="(track index)",
        example="2",
    )
    async def remove(self, ctx: VitalContext, index: int) -> Message:
        """
        Remove a track from the queue.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not (queue := player.queue._queue):
            return await ctx.warn("The **queue** is empty!")

        if index < 1 or index > len(queue):
            return await ctx.warn(
                f"The **index** must be between `1` and `{len(queue)}`"
            )

        track = queue[index - 1]
        del queue[index - 1]

        return await ctx.approve(
            f"Removed [**{track.title}**]({track.uri}) from the queue"
        )

    @hybrid_command(
        name="volume",
        usage="<percentage>",
        example="45%",
        aliases=[
            "vol",
            "v",
        ],
    )
    async def volume(self, ctx: VitalContext, volume: Percentage = None) -> Message:
        """
        Adjust the track volume
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not player.is_playing:
            return await ctx.warn("There isn't a track **currently** playing.")

        elif not volume:
            return await ctx.neutral(f"Volume: `{player.volume}%`")

        await player.set_volume(volume)
        await ctx.approve(f"Set the **volume** to `{volume}%`")

    @command(name="clear")
    async def clear(self, ctx: VitalContext) -> None:
        """
        Clear the queue.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not (queue := player.queue._queue):
            return await ctx.warn("The **queue** is empty!")

        queue.clear()
        await ctx.message.add_reaction("🧹")

    @command(name="disconnect", aliases=["dc"])
    async def disconnect(self, ctx: VitalContext) -> None:
        """
        Disconnect the player.
        """

        player: VitalPlayer = await self.get_player(ctx)

        await player.destroy()
        await ctx.message.add_reaction("👋")


    @group(
        name="playlist",
        usage="<subcommand> (args)",
        example="create myplaylist",
        aliases=["pl"],
        invoke_without_command=True
    )
    async def playlist(self, ctx: VitalContext):
        """
        Manage playlists with vital.
        """
        return await ctx.send_help()

    @playlist.command(
        name="create",
        usage="(name)",
        example="myplaylist",
        aliases=["new"]
    )
    async def playlist_create(self, ctx: VitalContext, *, name: str = None):
        """
        Create a new playlist.
        """
        if not name:
            return await ctx.warn("The **name** of the playlist is required.")
        
        if not 1 <= len(name) <= 16:
            return await ctx.warn("Playlist name must be between 1 and 16 characters.")
        
        existing = await self.bot.db.fetchrow(
            """
            SELECT playlist_name FROM music.playlist
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, name
        )
        
        if existing:
            return await ctx.warn("You already have a playlist with this name.")
        
        await self.bot.db.execute(
            """
            INSERT INTO music.playlist (user_id, playlist_name)
            VALUES ($1, $2)
            """,
            ctx.author.id, name.lower()
        )
        
        await ctx.approve(f"Created playlist: `{name.lower()}`")

    @playlist.command(
        name="add",
        usage="(playlist name) [track]",
        example="myplaylist Boy's a Liar PT.2",
        extras={"note": "Add currently playing: ,playlist add (playlist name)"}
    )
    async def playlist_add(self, ctx: VitalContext, playlist_name: str = None, *, track_query: str = None):
        """
        Add a track to your playlist.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        player: VitalPlayer = await self.get_player(ctx)
        
        playlist = await self.bot.db.fetchrow(
            """
            SELECT * FROM music.playlist
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )
        
        if not playlist:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        if not track_query:
            if not player.is_playing:
                return await ctx.warn("No track is currently playing.")
            track_to_add = player.current
        else:
            try:
                tracks = await player.search(track_query)
                if not tracks:
                    return await ctx.warn(f"No tracks found for: **{track_query}**")
                track_to_add = tracks[0]
            except Exception as e:
                return await ctx.warn(f"Error searching for track: {str(e)}")

        track_data = {
            "title": track_to_add.title,
            "uri": track_to_add.uri,
            "length": track_to_add.length,
            "added_at": utcnow().isoformat()
        }

        await self.bot.db.execute(
            """
            UPDATE music.playlist
            SET tracks = tracks || $1::jsonb
            WHERE user_id = $2 AND playlist_name = $3
            """,
            json.dumps([track_data]), ctx.author.id, playlist_name
        )

        await ctx.approve(f"Added **{track_to_add.title}** to playlist **{playlist_name}**")

    @playlist.command(
        name="share",
        usage="(playlist name) (@user)",
        example="myplaylist @friend"
    )
    async def playlist_share(self, ctx: VitalContext, playlist_name: str = None, user: discord.Member = None):
        """
        Share your playlist with another user.
        """
        if not playlist_name or not user:
            return await ctx.warn("Please provide both playlist name and user!")

        if user.bot:
            return await ctx.warn("You can't share playlists with bots!")

        playlist = await self.bot.db.fetchrow(
            """
            SELECT * FROM music.playlist
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )

        if not playlist:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        try:
            await self.bot.db.execute(
                """
                INSERT INTO music.playlist_shares (user_id, playlist_name, shared_with)
                VALUES ($1, $2, $3)
                """,
                ctx.author.id, playlist_name, user.id
            )
            await ctx.approve(f"Shared playlist **{playlist_name}** with {user.mention}")
        except Exception:
            await ctx.warn("This playlist is already shared with that user!")

    @playlist.command(
        name="like",
        usage="(playlist name)",
        example="myplaylist",
        aliases=["heart"]
    )
    async def playlist_like(self, ctx: VitalContext, *, playlist_name: str = None):
        """
        Like a playlist.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        try:
            await self.bot.db.execute(
                """
                INSERT INTO music.playlist_likes (user_id, playlist_name)
                VALUES ($1, $2);
                
                UPDATE music.playlist
                SET total_likes = total_likes + 1
                WHERE playlist_name = $2;
                """,
                ctx.author.id, playlist_name
            )
            await ctx.approve(f"Liked playlist **{playlist_name}**")
        except Exception:
            await ctx.warn("You've already liked this playlist!")

    @playlist.command(
        name="visibility",
        usage="(playlist name) (public/private)",
        example="myplaylist public",
        aliases=["vis"]
    )
    async def playlist_visibility(self, ctx: VitalContext, playlist_name: str = None, visibility: str = None):
        """
        Change playlist visibility.
        """
        if not playlist_name or not visibility:
            return await ctx.warn("Please provide both playlist name and visibility (public/private)!")

        if visibility.lower() not in ['public', 'private']:
            return await ctx.warn("Visibility must be either 'public' or 'private'!")

        result = await self.bot.db.execute(
            """
            UPDATE music.playlist
            SET visability = $1
            WHERE user_id = $2 AND LOWER(playlist_name) = LOWER($3)
            """,
            visibility.lower(), ctx.author.id, playlist_name
        )

        if result == "UPDATE 0":
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        await ctx.approve(f"Set **{playlist_name}** visibility to **{visibility.lower()}**")


    @playlist.command(
        name="list",
        aliases=["ls", "view"],
        example="list"
    )
    async def playlist_list(self, ctx: VitalContext):
        """
        View your playlists.
        """
        playlists = await self.bot.db.fetch(
            """
            SELECT playlist_name, total_plays, total_likes, 
                jsonb_array_length(tracks) as track_count,
                visability, created_at
            FROM music.playlist
            WHERE user_id = $1
            ORDER BY created_at DESC
            """,
            ctx.author.id
        )

        if not playlists:
            return await ctx.warn("You don't have any playlists!")

        embed = discord.Embed(
            title=f"{ctx.author.name}'s Playlists",
            color=config.Color.default
        )

        for pl in playlists:
            visibility_emoji = "🔓" if pl['visability'] == 'public' else "🔒"
            embed.add_field(
                name=f"{visibility_emoji} {pl['playlist_name']}",
                value=f"Tracks: `{pl['track_count']}` • Plays: `{pl['total_plays']}` • Likes: `{pl['total_likes']}`\n"
                    f"Created: <t:{int(pl['created_at'].timestamp())}:R>",
                inline=False
            )

        await ctx.send(embed=embed)

    @playlist.command(
        name="tracks",
        usage="(playlist name)",
        example="myplaylist",
        aliases=["songs"]
    )
    async def playlist_tracks(self, ctx: VitalContext, *, playlist_name: str = None):
        """
        View tracks in a playlist.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        playlist = await self.bot.db.fetchrow(
            """
            SELECT * FROM music.playlist
            WHERE (user_id = $1 OR visability = 'public')
            AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )

        if not playlist:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        tracks = playlist['tracks']
        if not tracks:
            return await ctx.warn("This playlist is empty!")

        pages = []
        tracks_per_page = 10
        
        for i in range(0, len(tracks), tracks_per_page):
            page_tracks = tracks[i:i + tracks_per_page]
            embed = discord.Embed(
                title=f"Tracks in {playlist_name}",
                color=config.Color.default
            )
            
            for idx, track in enumerate(page_tracks, start=i+1):
                duration = format_duration(track['length'])
                embed.add_field(
                    name=f"{idx}. {track['title']}",
                    value=f"Duration: `{duration}`\nAdded: <t:{int(utcnow().fromisoformat(track['added_at']).timestamp())}:R>",
                    inline=False
                )

            embed.set_footer(text=f"Page {i//tracks_per_page + 1}/{(len(tracks)-1)//tracks_per_page + 1}")
            pages.append(embed)

        await ctx.paginate(pages)

    @playlist.command(
        name="removetrack",
        usage="(playlist name) (track number)",
        example="myplaylist 1",
        aliases=["rm",]
    )
    async def playlist_removetrack(self, ctx: VitalContext, playlist_name: str = None, track_num: int = None):
        """
        Remove a track from your playlist.
        """
        if not playlist_name or not track_num:
            return await ctx.warn("Please provide both playlist name and track number!")

        playlist = await self.bot.db.fetchrow(
            """
            SELECT * FROM music.playlist
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )

        if not playlist:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        tracks = playlist['tracks']
        if not 1 <= track_num <= len(tracks):
            return await ctx.warn(f"Track number must be between 1 and {len(tracks)}!")

        removed_track = tracks.pop(track_num - 1)
        
        await self.bot.db.execute(
            """
            UPDATE music.playlist
            SET tracks = $1::jsonb
            WHERE user_id = $2 AND playlist_name = $3
            """,
            json.dumps(tracks), ctx.author.id, playlist_name
        )

        await ctx.approve(f"Removed **{removed_track['title']}** from **{playlist_name}**")

    @playlist.command(
        name="delete",
        usage="(playlist name)",
        example="myplaylist",
        aliases=["del"]
    )
    async def playlist_delete(self, ctx: VitalContext, *, playlist_name: str = None):
        """
        Delete a playlist.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        result = await self.bot.db.execute(
            """
            DELETE FROM music.playlist
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            """,
            ctx.author.id, playlist_name
        )

        if result == "DELETE 0":
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        await ctx.approve(f"Deleted playlist **{playlist_name}**")

    @playlist.command(
        name="history",
        usage="(playlist name)",
        example="myplaylist",
        aliases=["hist"]
    )
    async def playlist_history(self, ctx: VitalContext, *, playlist_name: str = None):
        """
        View playlist play history.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        history = await self.bot.db.fetch(
            """
            SELECT track, played_at
            FROM music.playlist_history
            WHERE user_id = $1 AND LOWER(playlist_name) = LOWER($2)
            ORDER BY played_at DESC
            LIMIT 10
            """,
            ctx.author.id, playlist_name
        )

        if not history:
            return await ctx.warn("No play history found for this playlist!")

        embed = discord.Embed(
            title=f"Recent plays for {playlist_name}",
            color=config.Color.default
        )

        for entry in history:
            track = entry['track']
            embed.add_field(
                name=track['title'],
                value=f"Played: <t:{int(entry['played_at'].timestamp())}:R>",
                inline=False
            )

        await ctx.send(embed=embed)

    @playlist.command(
        name="stats",
        usage="(playlist name)",
        example="myplaylist"
    )
    async def playlist_stats(self, ctx: VitalContext, *, playlist_name: str = None):
        """
        View playlist statistics.
        """
        if not playlist_name:
            return await ctx.warn("Please provide a playlist name!")

        stats = await self.bot.db.fetchrow(
            """
            SELECT p.*,
                COUNT(pl.user_id) as unique_likes,
                COUNT(ps.shared_with) as share_count
            FROM music.playlist p
            LEFT JOIN music.playlist_likes pl ON p.playlist_name = pl.playlist_name
            LEFT JOIN music.playlist_shares ps ON p.playlist_name = ps.playlist_name
            WHERE p.user_id = $1 AND LOWER(p.playlist_name) = LOWER($2)
            GROUP BY p.playlist_name, p.user_id, p.tracks, p.visability, 
                    p.created_at, p.updated_at, p.total_plays, p.total_likes
            """,
            ctx.author.id, playlist_name
        )

        if not stats:
            return await ctx.warn(f"Couldn't find playlist **{playlist_name}**")

        embed = discord.Embed(
            title=f"Stats for {playlist_name}",
            color=config.Color.default
        )

        total_duration = sum(track['length'] for track in stats['tracks'])
        
        embed.add_field(name="Tracks", value=f"`{len(stats['tracks'])}`", inline=True)
        embed.add_field(name="Total Duration", value=f"`{format_duration(total_duration)}`", inline=True)
        embed.add_field(name="Total Plays", value=f"`{stats['total_plays']}`", inline=True)
        embed.add_field(name="Likes", value=f"`{stats['unique_likes']}`", inline=True)
        embed.add_field(name="Shares", value=f"`{stats['share_count']}`", inline=True)
        embed.add_field(name="Visibility", value=f"`{stats['visability']}`", inline=True)
        embed.add_field(
            name="Created",
            value=f"<t:{int(stats['created_at'].timestamp())}:R>",
            inline=True
        )
        embed.add_field(
            name="Last Updated",
            value=f"<t:{int(stats['updated_at'].timestamp())}:R>",
            inline=True
        )

        await ctx.send(embed=embed)

    def format_duration(ms):
        seconds = ms // 1000
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        
        if hours > 0:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        else:
            return f"{minutes}:{seconds:02d}"