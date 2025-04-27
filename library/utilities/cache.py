"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


from discord.ext import commands

class VitalCache:
    def __init__(self, bot):
        self.bot = bot
        self.fakepermissions = dict()

    def __repr__(self):
        return f'<{self.__class__.__name__} {self._namespace} items={sum([len(getattr(self, i)) for i in dir(self) if isinstance(getattr(self, i), (dict, list))])}>'
    

    async def fakepermissions(self) -> None:
        self.fakepermissions = dict()
        fp = await self.bot.db.execute('SELECT guild_id, role_id, permission FROM fake_permissions')

        for guild_id, role_id, permission in fp:
            if guild_id not in self.fakepermissions:
                self.fakepermissions[guild_id] = dict()

            if role_id not in self.fakepermissions[guild_id]:
                self.fakepermissions[guild_id][role_id] = set()

            self.fakepermissions[guild_id][role_id].add(permission)

    async def initialize_settings_cache(self) -> None:
        await self.fakepermissions()