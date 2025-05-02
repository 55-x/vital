"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .soundcloud import Soundcloud

    await bot.add_cog(Soundcloud(bot))