"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .starboard import Starboard

    await bot.add_cog(Starboard(bot))