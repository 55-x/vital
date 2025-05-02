"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .reaction import Reaction

    await bot.add_cog(Reaction(bot))