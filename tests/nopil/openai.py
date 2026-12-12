"""极简 openai 桩。"""


class _Completions:
    async def create(self, *args, **kwargs):
        raise RuntimeError("openai 桩不联网")


class _Chat:
    def __init__(self) -> None:
        self.completions = _Completions()


class AsyncOpenAI:  # pragma: no cover - 测试桩
    def __init__(self, *args, **kwargs) -> None:
        self.chat = _Chat()

    async def close(self) -> None:
        return None
