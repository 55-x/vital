from redis.asyncio import StrictRedis          
from functools import wraps
import ujson
from typing import Callable, TypeVar, ParamSpec, Any
import hashlib

T = TypeVar('T')
P = ParamSpec('P')

from library import config

class Redis(StrictRedis):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    async def add(self, key: str, *values: Any, **kwargs):
        encoded_values = [ujson.dumps(value) if isinstance(value, (dict, list, tuple)) else str(value) for value in values]
        result = await super().sadd(key, *encoded_values)
        if "ex" in kwargs:
            await super().expire(key, kwargs["ex"])
        return result

    async def get(self, key: str):
        _values = await super().smembers(key)
        values = []
        for value in _values:
            try:
                values.append(ujson.loads(value))
            except (ujson.JSONDecodeError, TypeError):
                values.append(value)
        return values

redis_client = Redis(
    host='redis-11083.c325.us-east-1-4.ec2.redns.redis-cloud.com',
    port=11083,
    decode_responses=True,
    username="default",
    password="ypNRx31YzEwwbfPSmTXpkNlbng42f8vg"
)

def cache(ttl: int = 60):
    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            key = hashlib.md5(f"{func.__name__}{str(args)}{str(kwargs)}".encode()).hexdigest()
            cached = await redis_client.get(key)
            if cached:
                return cached[0]
            result = await func(*args, **kwargs)
            await redis_client.add(key, result, ex=ttl)
            return result
        return wrapper
    return decorator
