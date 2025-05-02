"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .youtube import Youtube

    await bot.add_cog(Youtube(bot))