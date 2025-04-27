from json import dumps, loads

import aiohttp
from bs4 import BeautifulSoup
from discord.ext.commands import CommandError
from pydantic import BaseModel, create_model
from yarl import URL

from library import config


def create_model_from_dict(data: dict | list) -> BaseModel | list[BaseModel]:
    """
    Recursively converts a JSON-like dict or list into a Pydantic model or list of models.
    Replaces "#text" keys with "text" to be valid field names.
    """
    if isinstance(data, dict) and "data" in data:
        data = data["data"]

    data = loads(dumps(data).replace("#text", "text"))  # Quick fix for invalid keys

    if isinstance(data, dict):
        fields = {}
        for key, value in data.items():
            if isinstance(value, dict):
                fields[key] = (create_model_from_dict(value).__class__, ...)
            elif isinstance(value, list):
                if value and isinstance(value[0], dict):
                    fields[key] = (list[create_model_from_dict(value[0]).__class__], ...)
                else:
                    fields[key] = (list, ...)
            else:
                fields[key] = (type(value), ...)

        Model = create_model("ResponseModel", **fields)
        return Model(**data)

    if isinstance(data, list):
        return [create_model_from_dict(item) for item in data]

    raise TypeError(f"Unsupported data type: {type(data)}")


class ClientSession(aiohttp.ClientSession):
    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("timeout", aiohttp.ClientTimeout(total=15))
        kwargs.setdefault("raise_for_status", True)
        super().__init__(*args, **kwargs)

    async def request(
        self,
        method: str,
        url: str,
        *args,
        raise_for: dict[int, str] = None,
        proxy: bool = False,
        **kwargs,
    ) -> aiohttp.ClientResponse | dict | bytes | BeautifulSoup:
        """
        Sends an HTTP request and automatically parses response based on Content-Type.
        - raise_for: optional dict mapping status codes to error messages.
        - proxy: whether to route request through a proxy.
        """
        url = URL(url)

        if proxy:
            kwargs["params"] = {"url": str(url), **kwargs.get("params", {})}
            url = URL(config.proxy_url)

        try:
            response = await super().request(method, url, *args, **kwargs)
        except aiohttp.ClientResponseError as e:
            if raise_for and (message := raise_for.get(e.status)):
                raise CommandError(message)
            raise

        content_type = response.content_type

        if content_type == "text/html":
            return BeautifulSoup(await response.text(), "html.parser")

        if content_type in {"application/json", "text/javascript"}:
            return create_model_from_dict(await response.json(content_type=None))

        if content_type.startswith(("image/", "video/", "audio/")):
            return await response.read()

        return response