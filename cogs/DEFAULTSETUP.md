"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""
# hi
# Replace anything with CogName or cogname.

async def setup(bot) -> None:
    from .cogname import CogName

    await bot.add_cog(CogName(bot))