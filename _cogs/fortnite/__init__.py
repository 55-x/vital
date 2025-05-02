"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .fortnite import Fortnite

    await bot.add_cog(Fortnite(bot))