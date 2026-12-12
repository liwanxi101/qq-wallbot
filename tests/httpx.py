"""极简 httpx 桩。"""


class HTTPError(Exception):
    pass


class TimeoutException(HTTPError):
    pass


class Response:
    status_code = 200
    headers = {}
    content = b""

    def raise_for_status(self) -> None:
        return None


class AsyncClient:  # pragma: no cover - 测试桩
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def get(self, *args, **kwargs):
        raise HTTPError("httpx 桩不联网")

    async def aclose(self) -> None:
        return None
