"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


import discord
import typing
from discord.ext import commands
from discord.ext.commands import Context


def has_permissions(**perms: bool) -> typing.Callable:
    invalid = set(perms) - set(discord.Permissions.VALID_FLAGS)
    if invalid:
        raise TypeError(f"Invalid permission(s): {', '.join(invalid)}")

    async def predicate(ctx: Context) -> bool:
        author_roles = [r.id for r in ctx.author.roles]
        actual_permissions = ctx.author.guild_permissions
        user_permissions = [perm for perm, value in actual_permissions if value]

        fake_permissions = set()
        fake_perm_map = ctx.bot.cache.fakepermissions.get(ctx.guild.id, {})
        for role_id in author_roles:
            perms_for_role = fake_perm_map.get(role_id, [])
            fake_permissions.update(perms_for_role)

        missing = []
        for perm, required in perms.items():
            has_real = getattr(actual_permissions, perm, False)
            has_fake = perm in fake_permissions
            if required and not (has_real or has_fake):
                missing.append(perm)

        if missing:
            raise commands.MissingPermissions(missing)

        return True

    return commands.check(predicate)
