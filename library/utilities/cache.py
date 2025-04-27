"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from discord.ext import commands
from collections import defaultdict


class VitalCache:
    def __init__(self, bot):
        self.bot = bot
        self.fakepermissions = defaultdict(lambda: defaultdict(set))

    def __repr__(self):
        """
        Custom string representation for the VitalCache class that displays the number of items in its 
        dictionaries and lists. Excludes non-relevant attributes.
        """
        item_count = sum(
            len(getattr(self, attr)) 
            for attr in dir(self) 
            if isinstance(getattr(self, attr), (dict, list))
        )
        return f'<{self.__class__.__name__} items={item_count}>'

    async def _load_fake_permissions(self) -> None:
        """
        Loads fake permissions from the database into the cache.
        """
        # Clear existing permissions in cache
        self.fakepermissions.clear()

        query = 'SELECT guild_id, role_id, permission FROM fake_permissions'
        async with self.bot.db.execute(query) as cursor:
            async for guild_id, role_id, permission in cursor:
                self.fakepermissions[guild_id][role_id].add(permission)

    async def initialize_settings_cache(self) -> None:
        """
        Initializes the settings cache by loading the fake permissions.
        """
        await self._load_fake_permissions()