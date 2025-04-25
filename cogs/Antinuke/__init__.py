async def setup(bot) -> None:
    from .antinuke import AntiNuke

    await bot.add_cog(AntiNuke(bot))