"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .tiktok import Tiktok

    await bot.add_cog(Tiktok(bot))