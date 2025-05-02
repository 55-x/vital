"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .antiraid import Antiraid

    await bot.add_cog(Antiraid(bot))