"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .giveaways import Giveaways

    await bot.add_cog(Giveaways(bot))