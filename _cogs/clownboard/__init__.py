"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .clownboard import Clownboard

    await bot.add_cog(Clownboard(bot))