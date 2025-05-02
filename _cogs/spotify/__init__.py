"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .spotify import Spotify

    await bot.add_cog(Spotify(bot))