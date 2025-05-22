import discord
from discord.ext import commands
from discord.ext.commands import Context
from discord.ext import commands
from discord.ext.commands import Context
from typing import Union
import hashlib

from library.utilities.cache import redis_client

fake_perm_map = {}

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
        if hasattr(ctx, 'original_author_id'):
            member = ctx.guild.get_member(ctx.original_author_id)
            if not member:
                return False
            author = member
        else:
            author = ctx.author

        cache_key = hashlib.md5(
            f"perms:{author.id}:{ctx.guild.id}:{str(perms)}".encode()
        ).hexdigest()

        cached = await redis_client.get(cache_key)
        if cached:
            cached_result = cached[0]
            if isinstance(cached_result, bool):
                if not cached_result:
                    missing = await redis_client.get(f"{cache_key}:missing")
                    if missing and missing[0]:
                        raise CustomMissingPermissions(missing[0])
                return cached_result

        author_roles = [r.id for r in author.roles]
        actual_permissions = author.guild_permissions

        fake_permissions = set()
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
            await redis_client.add(cache_key, False, ex=60)
            await redis_client.add(f"{cache_key}:missing", formatted_perms, ex=60)
            raise CustomMissingPermissions(formatted_perms)
        if forbidden:
            formatted_perms = [perm.replace('_', ' ').replace('guild', 'server').title() for perm in forbidden]
            raise commands.ForbiddenError(f"You are not allowed to have: {', '.join(formatted_perms)}")

        await redis_client.add(cache_key, True, ex=60)
        return True

    return commands.check(predicate)
