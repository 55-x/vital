"""
Vital © 2025–present 440c
"""

async def setup(bot) -> None:
    from .voicemaster import VoiceMaster

    await bot.add_cog(VoiceMaster(bot))