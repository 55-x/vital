"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import discord

from discord.ext.commands import Cog, command, cooldown, BucketType, group
from discord.ui import View, Button
from discord.utils import format_dt

from library.tools import human_timedelta, plural
from library.vital import VitalSuper
from library.utilities.convertors.role import Role
from library.utilities.convertors.user import User, Member
from library.utilities.context import VitalContext
from library import config

class Information(Cog, name="Information"):
    def __init__(self: "Information", bot: VitalSuper) -> None:
        self.bot: VitalSuper = bot
        self.cache: bool = False

    @Cog.listener("on_member_join")
    async def membercount_members(self, member: discord.Member):
        """
        Member count counter per day.
        """
        if not self.cache:
            if not member.bot:
                check = await self.bot.db.fetchrow(
                    """
                    SELECT * FROM membercount WHERE guild_id = $1
                    """, member.guild.id
                )
                if check:
                    await self.bot.db.execute(
                        """
                        UPDATE membercount 
                        SET members = members + 1
                        WHERE guild_id = $1
                        """, member.guild.id
                    )
                else:
                    await self.bot.db.execute(
                        """
                        INSERT INTO membercount (guild_id, members)
                        VALUES ($1, 1)
                        """, member.guild.id
                    )

    @Cog.listener("on_message")
    async def membercount_message(self, message: discord.Message):
        """
        Message count counter per day.
        """

        if not self.cache:
            if not message.author.bot:
                check = await self.bot.db.fetchrow(
                    """
                    SELECT * FROM membercount WHERE guild_id = $1
                    """, message.guild.id
                )
                if check:
                    await self.bot.db.execute(
                        """
                        UPDATE membercount 
                        SET messages = messages + 1
                        WHERE guild_id = $1
                        """, message.guild.id
                    )
                else:
                    await self.bot.db.execute(
                        """
                        INSERT INTO membercount (guild_id, messages)
                        VALUES ($1, 1)
                        """, message.guild.id
                    )

    @Cog.listener("on_member_remove")
    async def membercount_leave(self, member: discord.Member):
        """
        Decrement member count when a member leaves.
        """
        if not self.cache:
            if not member.bot:
                await self.bot.db.execute(
                    """
                    UPDATE membercount 
                    SET members = members - 1
                    WHERE guild_id = $1
                    """, member.guild.id
                )

    @command(
        name="avatar",
        usage="(member)",
        example="@ozu",
        aliases=[
            "av",
            "avi",
            "pfp"
        ]
    )
    async def avatar(self, ctx: VitalContext, *, user: discord.Member | discord.User = None) -> discord.Message:
        """
        View the avatar of a member or yourself.
        """

        if not user:
            user = ctx.author

        avatar = user.avatar or user.default_avatar
        embed=discord.Embed(
            title=f"{user.name}'s avatar",
            url=f"{avatar}"
        ).set_image(
            url=user.avatar or user.default_avatar
        )

        
        if user != ctx.author:
            embed.set_author(
                name=ctx.author,
                icon_url=ctx.author.display_avatar
            )
            
        return await ctx.send(
            embed=embed
        )
    
    @command(
        name="serveravatar",
        usage="(member)",
        example="@ozu",
        aliases=[
            "sav",
            "savi",
            "spfp",
            "serverav",
            "gav",
            "guildav"
        ],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def serveravatar(
        self,
        ctx: VitalContext,
        *,
        member: discord.Member = None
        ) -> discord.Message:
        """
        Get the server avatar of a member or yourself.
        """
        member = member or ctx.author

        if not member.guild_avatar:
            return await ctx.warn(
                f"{'You' if member == ctx.author else f'{member}'} don't have a **server avatar** set!"
            )

        embed=discord.Embed(
            url=member.guild_avatar,
            title=f"{member.name}'s server avatar",
        ).set_image(url=member.guild_avatar)

        
        if member != ctx.author:
            embed.set_author(
                name=ctx.author,
                icon_url=ctx.author.display_avatar
            )

        return await ctx.send(
            embed=embed
        )

    @command(
        name="banner",
        usage="(member)",
        example="@ozu",
        information={"note": "User ID available"},
    )
    @cooldown(1, 2.5, BucketType.user)
    async def banner(
        self,
        ctx: VitalContext,
        *,
        user: discord.Member | discord.User = None
    ) -> discord.Message:
        """
        View the banner of a member or yourself.
        """
        user = user or ctx.author
        user = await self.bot.fetch_user(user.id)

        if not user:
            return await ctx.warn(f"Unable to find the user: `{user}`")

        if not user.banner:
            return await ctx.warn(
                f"{'You' if user == ctx.author else f'{user.name}'} don't have a **banner** set!"
            )
        
        embed=discord.Embed(
            title=f"{user.name}'s banner",
            url=user.banner.url,
        ).set_image(url=user.banner.url)
        
        if user != ctx.author:
            embed.set_author(
                name=ctx.author,
                icon_url=ctx.author.display_avatar
            )

        return await ctx.send(
            embed=embed
        )

    @command(
        name="serveravatar",
        usage="(member)",
        example="@ozu",
        aliases=["sav", "savi", "spfp", "serverav", "gav", "guildav"],
        information={"note": "User ID available"},
    )
    @cooldown(1, 2.5, BucketType.user)
    async def serveravatar(
        self,
        ctx: VitalContext,
        *,
        member: Member | discord.Member = None
        ) -> discord.Message:
        """
        Get the server avatar of a member or yourself.
        """
        member = member or ctx.author

        if not member.guild_avatar:
            return await ctx.warn(
                f"{'You' if member == ctx.author else f'{member}'} don't have a **server avatar** set!"
            )

        color = await ctx.dominant(ctx, member.guild_avatar.url)
        return await ctx.send(
            embed=discord.Embed(
                color=color,
                url=member.guild_avatar,
                title=f"{member.name}'s server avatar",
            ).set_image(url=member.guild_avatar)
        )
    
    @command(
        name="userserverbanner",
        usage="(member)",
        example="@ozu",
        information={"note": "User ID available"},
    )
    @cooldown(1, 2.5, BucketType.user)
    async def userserverbanner(
        self,
        ctx: VitalContext,
        *,
        user: discord.Member | Member = None
    ) -> discord.Message:
        """
        View the server banner of a member or yourself.
        """
        user = user or ctx.author

        if not user:
            return await ctx.warn(f"Unable to find the user: `{user}`")

        if not user.guild_banner:
            return await ctx.warn(
                f"{'You' if user == ctx.author else f'{user.name}'} don't have a **server banner** set!"
            )

        color = await ctx.dominant(ctx, user.guild_banner.url)
        return await ctx.send(
            embed=discord.Embed(
                color=color,
                title=f"{user.name}'s banner",
                url=user.guild_banner.url,
            ).set_image(url=user.guild_banner.url)
        )

    @command(
        name="membercount",
        aliases=["mc"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def membercount(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View the member count of the server.
        """
        stats = await self.bot.db.fetchrow(
            """
            SELECT members, messages FROM membercount WHERE guild_id = $1
            """, 
            ctx.guild.id
        )
        
        members_joined = stats['members'] if stats else 0
        messages_sent = stats['messages'] if stats else 0
        
        bots = sum(1 for member in ctx.guild.members if member.bot)
        humans = sum(1 for member in ctx.guild.members if not member.bot)

        embed = discord.Embed(colour=config.Color.default).add_field(
            name="Users", value=f"{len(ctx.guild.members):,}", inline=True
        ).add_field(
            name="Humans", value=f"{humans:,}", inline=True
        ).add_field(
            name="Bots", value=f"{bots:,}", inline=True
        ).set_author(
            name=f"{ctx.guild.name}'s statistics", 
            icon_url=ctx.guild.icon.url if ctx.guild.icon else None
        ).set_footer(
            text=f"+{messages_sent:,} messages, +{members_joined:,} members"
        )

        await ctx.send(embed=embed)


    @command(
        name="roleinfo",
        usage="(role)",
        example='Friends',
        aliases=["rinfo", "ri"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def roleinfo(
        self,
        ctx: VitalContext,
        *,
        role: Role | discord.Role = None
    ) -> discord.Message:
        """
        View information about a role.
        """
        role = role or ctx.author.top_role
        if not role:
            return await ctx.send_help() 

        if role.name == ctx.guild.default_role.name or "@everyone" or "everyone":
            role = ctx.guild.default_role
            role_name = "@everyone"
            role_color = config.Color.default
        else:
            role_name = role.name
            role_color = role.color

        embed = discord.Embed(color=role_color, title=role_name)

        if isinstance(role.display_icon, discord.Asset):
            embed.set_thumbnail(url=role.display_icon)

        embed.add_field(name="Role ID", value=f"`{role.id}`", inline=True)
        embed.add_field(name="Guild", value=f"{ctx.guild} (`{ctx.guild.id}`)", inline=True)
        embed.add_field(name="Color", value=f"`{str(role.color).upper()}`", inline=True)
        embed.add_field(
            name="Creation Date",
            value=f"{format_dt(role.created_at, style='f')} **({format_dt(role.created_at, style='R')})**",
            inline=False,
        )

        if role.members:
            members_list = ", ".join([user.name for user in role.members][:7])
            members_more = "..." if len(role.members) > 7 else ""
            embed.add_field(
                name=f"{len(role.members):,} Member(s)",
                value=f"{members_list} {members_more}",
                inline=False,
            )
        else:
            embed.add_field(name="Members", value="No members in this role", inline=False)

        return await ctx.send(embed=embed)


    @command(
        name="channelinfo",
        usage="(channel)",
        example='#general',
        aliases=["cinfo", "ci"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def channelinfo(
        self,
        ctx: VitalContext,
        *,
        channel: discord.TextChannel | discord.VoiceChannel | discord.CategoryChannel = None,
    ) -> discord.Message:
        """
        View information about a channel.
        """
        channel = channel or ctx.channel
        if not isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.CategoryChannel)):
            return await ctx.send_help()

        embed = discord.Embed(title=channel.name)

        embed.add_field(name="Channel ID", value=f"`{channel.id}`", inline=True)
        embed.add_field(name="Type", value=f"`{channel.type}`", inline=True)
        embed.add_field(name="Guild", value=f"{ctx.guild} (`{ctx.guild.id}`)", inline=True)

        if category := channel.category:
            embed.add_field(name="Category", value=f"{category} (`{category.id}`)", inline=False)

        if isinstance(channel, discord.TextChannel) and channel.topic:
            embed.add_field(name="Topic", value=channel.topic, inline=False)

        elif isinstance(channel, discord.VoiceChannel):
            embed.add_field(name="Bitrate", value=f"{int(channel.bitrate / 1000)} kbps", inline=False)
            embed.add_field(name="User Limit", value=(channel.user_limit or "Unlimited"), inline=False)

        elif isinstance(channel, discord.CategoryChannel) and channel.channels:
            embed.add_field(
                name=f"{len(channel.channels)} Children", 
                value=", ".join([child.name for child in channel.channels]), 
                inline=False,
            )

        embed.add_field(
            name="Creation Date",
            value=f"{format_dt(channel.created_at, style='f')} **({format_dt(channel.created_at, style='R')})**",
            inline=False,
        )

        return await ctx.send(embed=embed)


    @command(
        name="inviteinfo",
        usage="(invite)",
        example="/vitalbot",
        aliases=["ii"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def inviteinfo(
        self,
        ctx: VitalContext,
        invite: discord.Invite = None
    ) -> discord.Message:
        """
        View basic invite information.
        """

        if not invite:
            return await ctx.send_help()

        color = await ctx.dominant(ctx, invite.guild.icon.url) if invite.guild.icon else config.Color.default

        embed = discord.Embed(title=f"Invite Code: {invite.code}", color=color)
        embed.set_thumbnail(url=invite.guild.icon)

        embed.add_field(
            name="Channel & Invite",
            value=(
                f"**Name:** {invite.channel.name} (`{invite.channel.type}`)\n"
                f"**ID:** `{invite.channel.id}`\n"
                "**Created:** " + format_dt(invite.channel.created_at, style="f") + "\n"
                "**Invite Expiration:** " + (format_dt(invite.expires_at, style="R") if invite.expires_at else "Never") + "\n"
                "**Inviter:** Unknown\n"
                "**Temporary:** N/A\n"
                "**Usage:** N/A"
            ),
            inline=True,
        )

        embed.add_field(
            name="Guild",
            value=(
                f"**Name:** {invite.guild.name}\n"
                f"**ID:** `{invite.guild.id}`\n"
                "**Created:** " + format_dt(invite.guild.created_at, style="f") + "\n"
                f"**Members:** {invite.approximate_member_count:,}\n"
                f"**Members Online:** {invite.approximate_presence_count:,}\n"
                f"**Verification Level:** {invite.guild.verification_level.name.title()}"
            ),
            inline=True,
        )

        view = View()
        for emoji, key, asset in [
            ("🖼", "Icon", invite.guild.icon),
            ("🎨", "Splash", invite.guild.splash),
            ("🏳", "Banner", invite.guild.banner),
        ]:
            if asset:
                view.add_item(Button(emoji=emoji, label=key, url=asset.url))

        return await ctx.send(embed=embed, view=view)

    @group(
        name="boosters",
        invoke_without_command=True,
    )
    @cooldown(1, 2.5, BucketType.user)
    async def boosters(
        self, 
        ctx: VitalContext
    ) -> discord.Message:
        """
        View all recent server boosters.
        """

        if not (
            members := sorted(
                filter(
                    lambda member: member.premium_since,
                    ctx.guild.members,
                ),
                key=lambda member: member.premium_since,
                reverse=True,
            )
        ):
            return await ctx.warn("No **members** are currently boosting!")

        return await ctx.paginate(
            discord.Embed(
                title="Current boosters",
                description="\n".join([
                    (
                        f"**{member}** boosted "
                        + format_dt(
                            member.premium_since,
                            style="R",
                        )
                    )
                    for member in members
                ]),
            )
        )

    @boosters.command(
        name="lost",
    )
    @cooldown(1, 2.5, BucketType.user)
    async def boosters_lost(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View list of most recent lost boosters.
        """

        if not (
            boosters_lost := await self.bot.db.fetch(
                """
            SELECT *
            FROM boosters_lost
            ORDER BY expired_at DESC
            """
            )
        ):
            return await ctx.warn("No **boosters** have been lost recently!")

        return await ctx.paginate(
            discord.Embed(
                title="Recently lost boosters",
                description=[
                    (
                        f"**{user}** stopped "
                        + format_dt(
                            row["expired_at"],
                            style="R",
                        )
                        + " (lasted "
                        + human_timedelta(
                            row["started_at"], accuracy=1, brief=True, suffix=False
                        )
                        + ")"
                    )
                    for row in boosters_lost
                    if (user := self.bot.get_user(row["user_id"]))
                ],
            )
        )

    @group(
        name="roles",
    )
    @cooldown(1, 2.5, BucketType.user)
    async def roles(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View all roles in the server.
        """

        if not (roles := reversed(ctx.guild.roles[1:])):
            return await ctx.warn("No **roles** found")

        return await ctx.paginate(
            discord.Embed(title="List of roles", description="\n".join([role.mention for role in roles]))
        )

    @group(
        name="emotes",
        aliases=[
            "emojis",
        ],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def emotes(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View all emotes in the server.
        """

        if not ctx.guild.emojis:
            return await ctx.warn("No **emotes** found in the server.")

        return await ctx.paginate(
            discord.Embed(
                title="List of emotes",
                description=f"\n".join(f"{emote} [{emote.name}]({emote.url})" for emote in ctx.guild.emojis),
            )
        )

    @group(
        name="bots",
        aliases=['apps']
    )
    @cooldown(1, 2.5, BucketType.user)
    async def bots(
        self,
        ctx: VitalContext
    ) -> discord.Message:
        """
        View all bots in the server
        """

        if not (
            bots := filter(
                lambda member: member.bot,
                ctx.guild.members,
            )
        ):
            return await ctx.warn("No **bots** found")

        return await ctx.paginate(
            discord.Embed(
                title="List of bots",
                description="\n".join([f"**{bot}**" for bot in bots]),
            )
        )

    @group(
        name="members",
        usage="(role)",
        example='Friends',
        aliases=["inrole"],
    )
    @cooldown(1, 2.5, BucketType.user)
    async def members(
        self,
        ctx: VitalContext,
        *, role: discord.Role | Role = None
    ) -> discord.Message:
        """
        View members in a role.
        """

        role = role or ctx.author.top_role
        if not role:
            return await ctx.send_help()

        if not role.members:
            return await ctx.warn(f"No **members** have {role.mention}.")

        return await ctx.paginate(
            discord.Embed(
                title=f"Members in {role}",
                description="\n".join([
                    (
                        f"**{member}**"
                        + (" (you)" if member == ctx.author else "")
                        + (" (BOT)" if member.bot else "")
                    )
                    for member in role.members
                ]),
            )
        )
    
    @command(
        name="icon",
        usage="<guild>",
        example="136287446...",
        aliases=[
            "servericon",
            "guildicon",
            "sicon",
            "gicon",
        ],
        information={"note": "Server ID & Invite available"},
    )
    async def icon(
        self,
        ctx: VitalContext,
        *,
        guild: discord.Guild | discord.Invite = None
    ) -> discord.Message:
        """
        View your server icon or another server using an invite.
        """

        if isinstance(guild, discord.Invite):
            guild = guild.guild
        else:
            guild = guild or ctx.guild

        if not guild.icon:
            return await ctx.warn("No **server icon** is set!")
        
        color = await ctx.dominant(ctx, guild.icon.url)

        return await ctx.send(
            embed=discord.Embed(
                color=color,
                url=guild.icon,
                title=f"{guild.name}'s icon",
            ).set_image(url=guild.icon)
        )

    @command(
        name="guildbanner",
        usage="<guild>",
        example="136287446...",
        aliases=[
            "serverbanner",
            "gbanner",
            "sbanner",
        ],
        information={"note": "Server ID & Invite available"},
    )
    async def guildbanner(
        self,
        ctx: VitalContext,
        *,
        guild: discord.Guild | discord.Invite = None
    ) -> discord.Message:
        """
        View your server banner or another server using an invite.
        """

        if isinstance(guild, discord.Invite):
            guild = guild.guild
        else:
            guild = guild or ctx.guild

        if not guild.banner:
            return await ctx.warn("No **server banner** is set!")
        
        color = await ctx.dominant(ctx, guild.banner.url)

        return await ctx.send(
            embed=discord.Embed(
                color=color,
                url=guild.banner,
                title=f"{guild.name}'s guild banner",
            ).set_image(url=guild.banner)
        )

    @command(
        name="splash",
        usage="(guild)",
        example="136287446...",
        information={"note": "Server ID & Invite available"},
    )
    async def splash(
        self,
        ctx: VitalContext,
        *, 
        guild: discord.Guild | discord.Invite = None
    ) -> discord.Message:
        """
        View your server splash or another server using an invite.
        """

        if isinstance(guild, discord.Invite):
            guild = guild.guild
        else:
            guild = guild or ctx.guild

        if not guild.splash:
            return await ctx.warn("No **server splash** is set!")
        
        color = await ctx.dominant(ctx, guild.splash.url)

        return await ctx.send(
            embed=discord.Embed(
                color=color,
                url=guild.splash,
                title=f"{guild.name}'s guild splash",
            ).set_image(url=guild.splash)
        )

    @command(
        name="serverinfo",
        usage="(guild)",
        example="1115389989..",
        aliases=[
            "guildinfo",
            "sinfo",
            "ginfo",
            "si",
            "gi",
        ],
    )
    async def serverinfo(
        self,
        ctx: VitalContext,
        *,
        guild: discord.Guild = None
    ) -> discord.Message:
        """
        View information about a guild.
        """

        guild = guild or ctx.guild

        embed = discord.Embed(
            title=guild.name,
            description=(
                "Server created on "
                + (
                    format_dt(guild.created_at, style="D")
                    + " **("
                    + format_dt(guild.created_at, style="R")
                    + ")**"
                )
                + f"\n__{guild.name}__ is on bot shard ID: **{guild.shard_id}/{self.bot.shard_count}**"
            ),
            timestamp=guild.created_at,
        )
        embed.set_thumbnail(url=guild.icon)

        embed.add_field(
            name="Owner",
            value=(guild.owner or guild.owner_id),
            inline=True,
        )
        embed.add_field(
            name="Members",
            value=(
                f"**Total:** {guild.member_count:,}\n"
                f"**Humans:** {len([m for m in guild.members if not m.bot]):,}\n"
                f"**Bots:** {len([m for m in guild.members if m.bot]):,}"
            ),
            inline=True,
        )
        embed.add_field(
            name="Information",
            value=(
                f"**Verification:** {guild.verification_level.name.title()}\n"
                f"**Level:** {guild.premium_tier}/{guild.premium_subscription_count:,} boosts"
            ),
            inline=True,
        )
        embed.add_field(
            name="Design",
            value=(
                f"**Banner:** "
                + (f"[Click here]({guild.banner})\n" if guild.banner else "N/A\n")
                + f"**Splash:** "
                + (f"[Click here]({guild.splash})\n" if guild.splash else "N/A\n")
                + f"**Icon:** "
                + (f"[Click here]({guild.icon})\n" if guild.icon else "N/A\n")
            ),
            inline=True,
        )
        embed.add_field(
            name=f"Channels ({len(guild.channels)})",
            value=f"**Text:** {len(guild.text_channels)}\n**Voice:** {len(guild.voice_channels)}\n**Category:** {len(guild.categories)}\n",
            inline=True,
        )
        embed.add_field(
            name="Counts",
            value=(
                f"**Roles:** {len(guild.roles)}/250\n"
                f"**Emojis:** {len(guild.emojis)}/{guild.emoji_limit}\n"
                f"**Boosters:** {len(guild.premium_subscribers):,}\n"
            ),
            inline=True,
        )

        if guild.features:
            embed.add_field(
                name="Features",
                value=(
                    "```\n"
                    + ", ".join(
                        [
                            feature.replace("_", " ").title()
                            for feature in guild.features
                        ]
                    )
                    + "```"
                ),
                inline=False,
            )

        embed.set_footer(text=f"Guild ID: {guild.id}")

        return await ctx.send(embed=embed)

    @command(
        name="userinfo",
        usage="(member)",
        example="@ozu",
        aliases=[
            "whois",
            "uinfo",
            "info",
            "ui",
        ],
        information={"note": "User ID available"},
    )
    async def userinfo(
        self,
        ctx: VitalContext,
        *,
        user: discord.Member | discord.User = None
    ) -> discord.Message:
        """
        View information about a member or yourself.
        """

        user = user or ctx.author

        x = user or ctx.author

        color = await ctx.dominant(ctx, ctx.author.display_avatar.url)

        embed = discord.Embed(
            color=(color or user.color if (user.color != discord.Color.default()) else None),
            description=" ".join(user.badges()),
        )
        embed.set_author(
            name=f"{x} ({user.id})",
            icon_url=user.display_avatar,
        )
        embed.set_thumbnail(url=user.display_avatar)
        footer = list()
        if user.bot:
            footer.append("Discord Bot")
        elif user.id in config.owner_ids:
            footer.append("Vital Developer")
        elif user.id in config.admin_ids:
            footer.append("Vital Admin")

        embed.add_field(
            name="Dates",
            value=(
                f"**Created:** "
                + (
                    format_dt(user.created_at, style="f")
                    + " ("
                    + format_dt(user.created_at, style="R")
                    + ")"
                )
                + (
                    f"\n**Joined:** "
                    + format_dt(user.joined_at, style="f")
                    + " ("
                    + format_dt(user.joined_at, style="R")
                    + ")"
                    if isinstance(user, discord.Member)
                    else ""
                )
                + (
                    f"\n**Boosted:** "
                    + format_dt(user.premium_since, style="f")
                    + " ("
                    + format_dt(user.premium_since, style="R")
                    + ")"
                    if isinstance(user, discord.Member) and user.premium_since
                    else ""
                )
            ),
            inline=False,
        )

        if isinstance(user, discord.Member):

            if voice := user.voice:
                if self.bot.user in voice.channel.members and len(voice.channel.members) == 2:
                    additional = f"with {self.bot.user.mention}"
                elif len(voice.channel.members) == 1:
                    additional = f"by themselves"
                elif len(voice.channel.members) > 1:
                    additional = f"with {plural(len(voice.channel.members) - 1):other}"
            if voice := user.voice:
                embed.description += (
                    f"\n**In voice chat:** {voice.channel.mention} "
                    + additional
                )

            embed.add_field(
                name=f"Roles ({len(user.roles) - 1})",
                value=(
                    "No **roles** in this server"
                    if not user.roles[1:]
                    else ", ".join(
                        reversed(
                            [
                                role.mention
                                for role in user.roles
                                if not role.is_default()
                            ][:7]
                        )
                    )
                    + ("..." if len(user.roles) > 7 else "")
                ),
                inline=False,
            )

            if (
                any(
                    [
                        user.guild_permissions.ban_members,
                        user.guild_permissions.kick_members,
                        user.guild_permissions.manage_channels,
                        user.guild_permissions.manage_roles,
                        user.guild_permissions.manage_emojis_and_stickers,
                        user.guild_permissions.manage_messages,
                        user.guild_permissions.mention_everyone,
                        user.guild_permissions.manage_nicknames,
                        user.guild_permissions.manage_webhooks,
                    ]
                )
                and not user.guild_permissions.administrator
            ):
                embed.add_field(
                    name="Key Permissions",
                    value=", ".join(
                        [
                            perm.replace("_", " ").title()
                            for perm, value in user.guild_permissions
                            if perm
                            in [
                                "ban_members",
                                "kick_members",
                                "manage_channels",
                                "manage_roles",
                                "manage_emojis_and_stickers",
                                "manage_messages",
                                "mention_everyone",
                                "manage_nicknames",
                                "manage_webhooks",
                            ]
                            and value
                        ]
                    ),
                    inline=False,
                )
            elif len(footer) == 1:
                pass
            elif user.guild_permissions.administrator:
                footer.append("Server Administrator")
            elif user.id == user.guild.owner_id:
                footer.append("Server Owner")


        if isinstance(user, discord.Member):
            join_position = sorted(
                ctx.guild.members,
                key=lambda member: member.joined_at,
            ).index(user) + 1
            footer.append(
                f"Join Position: {join_position:,}"
            )
        if not user == self.bot.user:
            footer.append(f"{plural(len(user.mutual_guilds)):Shared Server}")

        if footer:
            embed.set_footer(text=" ∙ ".join(footer))

        message = await ctx.send(embed=embed)
        return message

    @command(
        name='dominant',
        usage="<image/url>",
        example="https://i.pin..."
    )
    async def dominant(
        self,
        ctx: VitalContext,
        image: str = None
    ):
        """
        Get the dominant color of an image.
        """

        if not image:
            if ctx.message.attachments[0]:
                image = ctx.message.attachments[0].url

        color = await ctx.dominant(ctx, image)

        embed = discord.Embed(
            color=color,
            description=f"#{color}"
        ).set_thumbnail(
            url=f"https://singlecolorimage.com/get/{color}/200x200"
        )

        await ctx.send(embed=embed)