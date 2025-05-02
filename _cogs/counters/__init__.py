"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .counters import Counters

    await bot.add_cog(Counters(bot))