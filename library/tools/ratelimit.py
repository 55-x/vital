"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from typing import Any, Callable, Dict, Optional

from discord.ext.commands import CooldownMapping


mappings: Dict[str, CooldownMapping] = {}


def handle_bucket(key: Any) -> Any:
    """
    Returns the key used for the cooldown bucket.
    """
    return key


def ratelimiter(
    bucket: str,
    key: Any,
    rate: int,
    per: float,
) -> Optional[float]:
    """
    Applies and manages a cooldown bucket.
    """
    mapping = mappings.get(bucket)

    if mapping is None:
        mapping = CooldownMapping.from_cooldown(rate, per, handle_bucket)
        mappings[bucket] = mapping

    cooldown = mapping.get_bucket(key)
    return cooldown.update_rate_limit()