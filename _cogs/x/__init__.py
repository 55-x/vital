"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .x import X

    await bot.add_cog(X(bot))