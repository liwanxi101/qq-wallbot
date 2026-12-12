"""极简 fastapi 桩：只为让 main.py 能 import、能用纯逻辑做测试。"""


class WebSocket:  # pragma: no cover - 测试桩
    async def accept(self) -> None:
        return None

    async def receive_text(self) -> str:
        return ""

    async def send_json(self, payload) -> None:
        return None


class WebSocketDisconnect(Exception):
    pass


class FastAPI:  # pragma: no cover - 测试桩
    def __init__(self, *args, **kwargs) -> None:
        self.state = type("State", (), {})()

    def get(self, *args, **kwargs):
        def decorator(func):
            return func

        return decorator

    def websocket(self, *args, **kwargs):
        def decorator(func):
            return func

        return decorator
