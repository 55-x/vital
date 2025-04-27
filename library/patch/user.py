"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord import Member, User
from library import config


def badges(self) -> list[str]:
    """
    Returns a list of badges for a given User or Member.

    :return: A list of badge emojis based on the user's attributes.
    """
    badges = []

    if isinstance(self, User):
        if self.banner:
            badges.extend([config.Emote.Badges.nitro, config.Emote.Badges.boost])

    elif isinstance(self, Member):
        if self.premium_since:
            badges.extend([config.Emote.Badges.nitro, config.Emote.Badges.boost])

    if self.display_avatar.is_animated() and config.Emote.Badges.nitro not in badges:
        badges.append(config.Emote.Badges.nitro)

    for flag in self.public_flags:
        if flag[1] and (badge := getattr(config.Emote.Badges, flag[0], None)):
            badges.append(badge)

    return badges

User.badges = badges
Member.badges = badges