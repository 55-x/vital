"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .pinterest import Pinterest

    await bot.add_cog(Pinterest(bot))