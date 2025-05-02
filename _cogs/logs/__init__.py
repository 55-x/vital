"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .logs import Logs

    await bot.add_cog(Logs(bot))