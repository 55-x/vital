"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord import Member, User, PublicUserFlags
from library import config


def badges(self: User | Member) -> list[str]:
    """
    Returns a list of badges for a given User or Member.

    :return: A list of badge emojis based on the user's attributes.
    """
    result = []

    # Nitro/boost checks
    if isinstance(self, Member):
        if self.premium_since:
            result.extend([config.Emote.Badges.nitro, config.Emote.Badges.boost])
    else:
        # Note: .banner might not always be available without fetching user
        if getattr(self, "banner", None):
            result.extend([config.Emote.Badges.nitro, config.Emote.Badges.boost])

    # Animated avatar check
    if self.display_avatar.is_animated() and config.Emote.Badges.nitro not in result:
        result.append(config.Emote.Badges.nitro)

    # Public flags
    flags: PublicUserFlags = self.public_flags
    for name in flags.__class__.__members__:
        if getattr(flags, name.lower(), False):
            badge = getattr(config.Emote.Badges, name.lower(), None)
            if badge:
                result.append(badge)

    return result


# Patch to classes
User.badges = badges
Member.badges = badges