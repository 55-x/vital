"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .lastfm import LastFM

    await bot.add_cog(LastFM(bot))