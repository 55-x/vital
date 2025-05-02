"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import discord
import typing
from discord import Forbidden
from discord.ext import commands
from discord.ext.commands import Context

class CustomMissingPermissions(commands.CheckFailure):
    def __init__(self, missing_permissions):
        self.missing_permissions = missing_permissions
        message = f'Missing permissions: {", ".join(missing_permissions)}'
        super().__init__(message)

def has_permissions(**perms: bool) -> commands.check:
    if set(perms) == "owner":
        pass
    
    valid_flags = discord.Permissions.VALID_FLAGS
    invalid = set(perms) - set(valid_flags)
    if invalid:
        raise TypeError(f"Invalid permission(s): {', '.join(invalid)}")

    async def predicate(ctx: Context) -> bool:
        author_roles = [r.id for r in ctx.author.roles]
        actual_permissions = ctx.author.guild_permissions

        fake_permissions = set()
        fake_perm_map = ctx.bot.cache.fakepermissions.get(ctx.guild.id, {})
        for role_id in author_roles:
            perms_for_role = fake_perm_map.get(role_id, [])
            fake_permissions.update(perms_for_role)

        missing = []
        forbidden = []
        
        for perm, should_have in perms.items():
            has_real = getattr(actual_permissions, perm, False)
            has_fake = perm in fake_permissions
            has_perm = has_real or has_fake
            
            if should_have and not has_perm:
                missing.append(perm)
            elif not should_have and has_perm:
                forbidden.append(perm)

        if missing:
            formatted_perms = [perm.replace('_', ' ').replace('guild', 'server').title() for perm in missing]
            raise CustomMissingPermissions(formatted_perms)
        if forbidden:
            formatted_perms = [perm.replace('_', ' ').replace('guild', 'server').title() for perm in forbidden]
            raise commands.ForbiddenError(f"You are not allowed to have: {', '.join(formatted_perms)}")

        return True

    return commands.check(predicate)