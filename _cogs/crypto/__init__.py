"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .crypto import Crypto

    await bot.add_cog(Crypto(bot))