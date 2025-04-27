from json import dumps, loads
import aiohttp

from bs4 import BeautifulSoup
from discord.ext.commands import CommandError
from pydantic import BaseModel, create_model
from yarl import URL

from library import config


def create_model_from_dict(data: dict | list) -> BaseModel | list[BaseModel]:
    """
    Recursively converts a JSON-like dict/list into a Pydantic model or list of models.
    """
    if isinstance(data, dict) and "data" in data:
        data = data["data"]

    data = loads(dumps(data).replace("#text", "text"))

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

    elif isinstance(data, list):
        return [create_model_from_dict(item) for item in data]

    raise TypeError(f"Unsupported data type: {type(data)}")


class ClientSession(aiohttp.ClientSession):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(
            *args,
            timeout=aiohttp.ClientTimeout(total=15),
            raise_for_status=True,
            **kwargs,
        )

    async def request(self, *args, **kwargs) -> aiohttp.ClientResponse | dict | bytes | BeautifulSoup:
        method, url = args[0], URL(args[1])
        raise_for = kwargs.pop("raise_for", {})

        if kwargs.pop("proxy", False):
            kwargs["params"] = {"url": str(url), **kwargs.get("params", {})}
            url = URL(config.proxy_url)

        try:
            response = await super().request(method, url, **kwargs)
        except aiohttp.ClientResponseError as e:
            if message := raise_for.get(e.status):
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