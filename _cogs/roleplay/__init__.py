"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .roleplay import Roleplay

    await bot.add_cog(Roleplay(bot))