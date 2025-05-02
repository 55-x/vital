"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .kick import Kick

    await bot.add_cog(Kick(bot))