"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .autorole import Autorole

    await bot.add_cog(Autorole(bot))