"""
Vital Bot Framework
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license details: https://www.eclipse.org/legal/epl-2.0/
"""

async def setup(bot) -> None:
    """
    Setup function to initialize the Developer cog in the bot.

    Args:
        bot (commands.Bot): The instance of the bot to load the cog into.

    Returns:
        None
    """
    from .information import Information
    await bot.add_cog(Information(bot))