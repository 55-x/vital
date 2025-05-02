"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .levels import Levels

    await bot.add_cog(Levels(bot))