"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .manipulation import Manipulation

    await bot.add_cog(Manipulation(bot))