import quart
import asyncio
from quart import Quart


app = Quart()



async def run(self):
    await asyncio.run(app())