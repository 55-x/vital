"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .reddit import Reddit

    await bot.add_cog(Reddit(bot))