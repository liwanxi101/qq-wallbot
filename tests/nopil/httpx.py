"""极简 httpx 桩（只够 fetch_bytes 用：URL / stream / 重定向字段）。"""


class HTTPError(Exception):
    pass


class TimeoutException(HTTPError):
    pass


class URL:
    """只够 fetch_bytes 用的 URL 桩：host / join / str。"""

    def __init__(self, value: str) -> None:
        self._value = str(value)
        rest = self._value.split("://", 1)[-1]
        netloc = rest.split("/", 1)[0].split("?", 1)[0]
        self._host = netloc.rsplit("@", 1)[-1].split(":", 1)[0]

    @property
    def host(self) -> str:
        return self._host

    def join(self, other: str) -> "URL":
        if "://" in other:
            return URL(other)
        base = self._value.split("?", 1)[0]
        if other.startswith("/"):
            scheme, _, rest = base.partition("://")
            host = rest.split("/", 1)[0]
            return URL(f"{scheme}://{host}{other}")
        return URL(base.rsplit("/", 1)[0] + "/" + other)

    def __str__(self) -> str:
        return self._value


class Response:
    status_code = 200
    headers: dict[str, str] = {}
    is_redirect = False
    content = b""

    def raise_for_status(self) -> None:
        return None

    async def aiter_bytes(self):  # pragma: no cover - 测试桩
        if False:
            yield b""


class AsyncClient:  # pragma: no cover - 测试桩
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def get(self, *args, **kwargs):
        raise HTTPError("httpx 桩不联网")

    def stream(self, *args, **kwargs):
        raise HTTPError("httpx 桩不联网")

    async def aclose(self) -> None:
        return None
