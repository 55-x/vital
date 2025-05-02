"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .twitch import Twitch

    await bot.add_cog(Twitch(bot))