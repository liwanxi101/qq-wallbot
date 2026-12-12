"""极简 aiosqlite 桩（不实现 SQL，只保证 import 与构造可用）。"""


class Row(dict):
    pass


class Connection:  # pragma: no cover - 测试桩
    row_factory = None

    async def executescript(self, script: str) -> None:
        return None

    async def execute(self, *args, **kwargs):
        raise RuntimeError("aiosqlite 桩不执行 SQL")

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        return None


async def connect(path: str) -> Connection:
    return Connection()
