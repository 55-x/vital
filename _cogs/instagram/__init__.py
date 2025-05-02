"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .instagram import Instagram

    await bot.add_cog(Instagram(bot))