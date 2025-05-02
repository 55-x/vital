"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .timers import Timers

    await bot.add_cog(Timers(bot))