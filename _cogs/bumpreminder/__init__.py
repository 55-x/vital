"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .bump import BumpReminder

    await bot.add_cog(BumpReminder(bot))