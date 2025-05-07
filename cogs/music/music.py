"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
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
from discord.ext.commands import Cog, CommandError, command, BucketType, cooldown, hybrid_command, CheckFailure
from pomice import NodePool, NoNodesAvailable, Player, Playlist, Track, Equalizer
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
                    await text_channel.warn(
                        f"vital has left {self.channel.mention} due to **3 minutes** of inactivity.",
                    )

                for member in self.channel.members:
                    if not member.bot:
                        if music_cog := self.bot.get_cog('Music'):
                            asyncio.create_task(music_cog.clear_now_playing(member))
                            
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

        for member in self.channel.members:
            if not member.bot:
                if music_cog := self.bot.get_cog('Music'):
                    asyncio.create_task(music_cog.scrobble_track(self, member))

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
                    text="Track starting times may vary depending on provider."
                )
            )

    async def skip(self) -> Track:
        if self.is_paused:
            await self.set_pause(False)


        for member in self.channel.members:
            if not member.bot:
                if music_cog := self.bot.get_cog('Music'):
                    asyncio.create_task(music_cog.clear_now_playing(member))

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
                port=80,
                secure=False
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
        raise CheckFailure(f"Vital music is currently under maintinence, check [support]({config.support_server}) for more information.")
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
                raise CommandError("I'm not connected to a **voice channel**!")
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
    @cooldown(1, 2.5, BucketType.user)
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
                "[Audio Attachment (MP4/MP3)](https://support.discord.com/hc/en-us/articles/25444343291031-File-Attachments-FAQ)\n"
                "Many More!"
            )
        ).set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.display_avatar
        ).set_footer(
            text="Track starting times may vary depending on provider."
        )

        await ctx.send(embed=embed)

    @command(
        name="current",
        aliases=['playing']
    )
    @cooldown(1, 2.5, BucketType.user)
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
        usage="(query)",
        example="Caroline Sombr",
        aliases=[
            "queue",
            "q",
            "p",
        ],
    )
    async def play(self, ctx: VitalContext, *, query: str | Attachment = None) -> None:
        """
        Queue a track
        """


        player: VitalPlayer = await self.get_player(ctx, connect=True)

        if not query and ctx.invoked_with in ("queue", "q"):
            if not (queue := player.queue._queue):
                return await ctx.send_help()
            
            if player.current.track_type.value == "spotify":
                emote = config.Emote.Music.spotify
            elif player.current.track_type.value == "apple_music":
                emote = config.Emote.Music.apple_music
            elif player.current.track_type.value == "soundcloud":
                emote = config.Emote.Music.soundcloud
            elif player.current.track_type.value == "youtube":
                emote = config.Emote.Music.youtube
            else:
                emote = "🎵" # Returns to default player emote.

            tracks = list()
            if track := player.current:
                tracks.append(
                    f"{emote} Listening to: [**{shorten(track.title, 23)}**]({track.uri}) "
                    + (
                        f"by **{track.author}** "
                        if track.track_type.value == "spotify"
                        else ""
                    )
                    + f"[{track.requester.mention}]\n"
                    + (
                        (
                            "**"
                            + human_timedelta(
                                utcnow()
                                - timedelta(
                                    seconds=(
                                        int(track.length / 1000)
                                        - int(player.position / 1000)
                                    )
                                ),
                                suffix=False,
                            )
                            + f"** left of this track `{format_duration(player.position)}`/`{format_duration(track.length)}`\n"
                        )
                        if not track.is_stream
                        else ""
                    )
                )

            for track in queue:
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

        elif not query:
            return await ctx.send_help()

        elif not isinstance(query, str):
            query = query.url

        try:
            result: list[Track] | Playlist = await player.get_tracks(
                query=query, ctx=ctx
            )
        except:
            return await ctx.warn("No **results** were found")

        if not result:
            return await ctx.warn("No **results** were found")

        if isinstance(result, Playlist):
            for track in result.tracks:
                await player.insert(track)

            await ctx.channel.neutral(
                f"Enqueued **{result.track_count} tracks** from [**{result.name}**]({result.uri}) [{track.requester.mention}]",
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

    @command(
        name="seek",
        usage="(position)",
        example="+30s",
        aliases=[
            "ff",
            "rw",
        ],
    )
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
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
    @cooldown(1, 2.5, BucketType.user)
    async def disconnect(self, ctx: VitalContext) -> None:
        """
        Disconnect the player.
        """

        player: VitalPlayer = await self.get_player(ctx)

        await player.destroy()
        message = await ctx.send(f"cya next time!")
        await ctx.message.add_reaction("👋")
        await asyncio.sleep(2)
        await message.delete()

    @command(
        name='bassboost',
        aliases=['bb'],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def bassboost(self, ctx: VitalContext) -> None:
        """
        Adjust the bassboost filter on the current track.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not player.is_playing:
            return await ctx.warn("There isn't a **track** playing")
        
        current_filters = player.filters.get_filters()
        if Equalizer.boost() in current_filters:
            return await ctx.warn("The **bassboost** filter is already applied")
        
        message = await ctx.send(
            embed=Embed(
                description=f"{config.Emote.loading} {ctx.author.mention}: Adjusting the **bassboost** filter...",
            )
        )

        player.filters.reset_filters()
        check = await player.add_filter(Equalizer.boost())
        if check:
            await message.edit(
                embed=Embed(
                    description=f"{config.Emote.approve} {ctx.author.mention}: Adjusted the **bassboost** filter",
                    color=config.Color.approve,
                )   
            )

    @command(
        name='removebassboost',
        aliases=['rbb'],
        usage='',
    )
    async def remove_bassboost(self, ctx: VitalContext) -> None:
        """
        Remove the bassboost filter on the current track.
        """

        player: VitalPlayer = await self.get_player(ctx)

        if not player.is_playing:
            return await ctx.warn("There isn't a **track** playing")
        
        current_filters = player.filters.get_filters()
        if Equalizer.boost() not in current_filters:
            return await ctx.warn("The **bassboost** filter isn't applied.")
        
        message = await ctx.send(
            embed=Embed(
                description=f"{config.Emote.loading} {ctx.author.mention}: Removing the **bassboost** filter...",
            )
        )

        player.filters.reset_filters()
        await message.edit(
            embed=Embed(
                description=f"{config.Emote.approve} {ctx.author.mention}: Removed the **bassboost** filter",
                color=config.Color.approve
            )   
        )