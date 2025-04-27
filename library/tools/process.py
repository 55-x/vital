"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import asyncio
from functools import partial, wraps
from typing import Any, Callable, Coroutine, Optional


def async_executor() -> Callable[[Callable[..., Any]], Callable[..., Coroutine[Any, Any, Any]]]:
    """
    Decorator to run a sync function in a thread executor asynchronously.
    """
    def decorator(func: Callable[..., Any]) -> Callable[..., Coroutine[Any, Any, Any]]:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            loop = asyncio.get_running_loop()
            task = partial(func, *args, **kwargs)
            return await loop.run_in_executor(None, task)

        return wrapper

    return decorator


async def ensure_future(
    coro: Coroutine[Any, Any, Any],
    silent: bool = True,
) -> Optional[Any]:
    """
    Schedules a coroutine to run, awaiting it.
    If `silent` is True, exceptions are suppressed; otherwise, they propagate.
    """
    try:
        return await asyncio.ensure_future(coro)
    except Exception:
        if not silent:
            raise
    return None