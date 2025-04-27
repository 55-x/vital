"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" BASIS, without WARRANTIES OR CONDITIONS OF ANY KIND.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

from io import BytesIO
from typing import Final, Optional

import asyncio
from aiohttp import ClientSession, ClientError, ClientTimeout
from PIL import Image
from yarl import URL

from library.tools.process import async_executor

RESAMPLE_MODE: Final = 0
DEFAULT_TIMEOUT: Final = 10
MAX_RETRIES: Final = 2


@async_executor()
def sample_colors(buffer: bytes) -> int:
    with Image.open(BytesIO(buffer)) as img:
        r, g, b, _ = img.convert("RGBA").resize((1, 1), resample=RESAMPLE_MODE).getpixel((0, 0))
    return (r << 16) | (g << 8) | b


async def dominant(session: ClientSession, url: str) -> int:
    url = URL(url)
    timeout = ClientTimeout(total=DEFAULT_TIMEOUT)

    for attempt in range(MAX_RETRIES + 1):
        try:
            async with session.get(url, timeout=timeout) as response:
                if response.status != 200:
                    return 0
                buffer = await response.read()
                return await sample_colors(buffer)

        except (ClientError, asyncio.TimeoutError):
            if attempt == MAX_RETRIES:
                return 0
            await asyncio.sleep(1)

        except Exception:
            return 0

    return 0