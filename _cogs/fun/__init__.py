"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .fun import Fun

    await bot.add_cog(Fun(bot))