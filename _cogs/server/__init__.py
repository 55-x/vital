"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .server import Server

    await bot.add_cog(Server(bot))