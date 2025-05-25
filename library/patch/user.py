"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord import Member, User, PublicUserFlags
from library import config


def badges(self) -> list[str]:
    badges = list()

    if isinstance(self, User):
        if self.id == 110267825616084992:
            badges.append("<:btc:1373415447197782137>")
        if self.id == 1366284137652027432:
            badges.append("<:key:1371138204740358225>")
        if self.id == 1297706747150209075:
            badges.append("<:skull:1371137999173324871>")
        if self.banner:
            badges.append(config.Emote.Badges.nitro)
            badges.append(config.Emote.Badges.boost)
    elif isinstance(self, Member):
        if self.id == 110267825616084992:
            badges.append("<:btc:1373415447197782137>")
        if self.id == 1366284137652027432:
            badges.append("<:key:1371138204740358225>")
        if self.id == 1297706747150209075:
            badges.append("<:skull:1371137999173324871>")
        if self.premium_since:
            badges.append(config.Emote.Badges.nitro)
            badges.append(config.Emote.Badges.boost)
    if self.display_avatar.is_animated() and (not config.Emote.Badges.nitro in badges):
        badges.append(config.Emote.Badges.nitro)

    for flag in self.public_flags:
        if flag[1] and (badge := getattr(config.Emote.Badges, flag[0], None)):
            badges.append(badge)
            

    return badges


User.badges = badges
Member.badges = badges