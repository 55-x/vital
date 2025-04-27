"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""


from typing import Any, Dict, Optional

from discord.ext.commands import CooldownMapping


mappings: Dict[str, CooldownMapping] = {}


def handle_bucket(key: Any) -> Any:
    """
    A function that returns the key for the ratelimit.
    """

    return key


def ratelimiter(
    bucket: str,
    key: Any,
    rate: int,
    per: float,
) -> Optional[int]:
    """
    A method that handles cooldown buckets
    """

    if not (mapping := mappings.get(bucket)):
        mapping = mappings[bucket] = CooldownMapping.from_cooldown(
            rate, per, handle_bucket
        )

    bucket = mapping.get_bucket(key)
    return bucket.update_rate_limit()