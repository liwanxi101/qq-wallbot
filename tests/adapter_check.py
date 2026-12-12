"""适配器层自检：OneBot 反向 WS 文案、base64 发文件、get_version_info 探测、/状态。

跑法：python tests/adapter_check.py
只用假对象，不联网、不装依赖。
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 假依赖（fastapi/httpx/...）
sys.path.insert(0, str(ROOT / "src"))  # 被测文件，必须排在根目录之前

import main  # noqa: E402

FAILS: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name} {detail}")


class FakeWS:
    """只记录发出去的报文，不回话。"""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))


class FakeConnection:
    """冒充 OneBotConnection：记录动作名与参数，直接返回成功。"""

    def __init__(self, response: dict | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.response = response if response is not None else {"status": "ok", "data": {}}

    async def call_api(self, action: str, params: dict, *, timeout: float = 30.0) -> dict:
        self.calls.append((action, params))
        return self.response


async def main_async() -> None:
    print("[1] 用的是 src 目录里那一份")
    check("import 到的是 src/main.py", "src" in str(main.__file__).lower(), main.__file__)

    print("[2] 适配器标识解析")
    label = main.OneBotConnection.format_adapter_label(
        {"app_name": "SnowCat", "app_version": "6.0.0", "protocol_version": "v11"}
    )
    check("SnowCat 标识拼成人话", label == "SnowCat 6.0.0 协议 v11", label)
    label = main.OneBotConnection.format_adapter_label(
        {"app_name": "NapCat", "app_version": "4.18.28", "protocol_version": "v11"}
    )
    check("NapCat 标识也认", label == "NapCat 4.18.28 协议 v11", label)
    label = main.OneBotConnection.format_adapter_label(
        {"appName": "SnowCat", "appVersion": "6.0.0"}
    )
    check("驼峰字段也认（不同适配器写法不一）", label == "SnowCat 6.0.0", label)
    check("空数据返回空串", main.OneBotConnection.format_adapter_label(None) == "")
    check("只有版本没有名字也能拼", main.OneBotConnection.format_adapter_label({"app_version": "6"}) == "未知适配器 6")

    print("[3] 握手后探测适配器版本")
    connection = main.OneBotConnection(FakeWS())  # type: ignore[arg-type]
    connection.call_api = lambda *a, **k: _probe_response()  # type: ignore[assignment]

    label = await connection.probe_adapter()
    check("探测到版本并记在连接上", label == "SnowCat 6.0.0 协议 v11", label)
    check("adapter_label 已写入", connection.adapter_label == label, connection.adapter_label)

    async def boom(*args, **kwargs):
        raise RuntimeError("没连上")

    connection2 = main.OneBotConnection(FakeWS())  # type: ignore[arg-type]
    connection2.call_api = boom  # type: ignore[assignment]
    check("探测失败不抛异常、返回空串", await connection2.probe_adapter() == "")

    print("[4] 文件改用 base64:// 发送（Docker 里适配器看不到宿主路径）")
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        sample = tmp / "审核操作日志.txt"
        body = "编号 Q7M2K｜审核员 删除｜理由是刷屏\n".encode("utf-8")
        sample.write_bytes(body)

        manager = main.ConnectionManager()
        fake = FakeConnection()
        manager._connections.append(fake)  # type: ignore[arg-type]

        ok, reason = await manager.send_private_file(10001, sample, name="审核操作日志.txt")
        check("发送成功", ok is True and reason == "", f"{ok} {reason}")
        action, params = fake.calls[0]
        check("动作名是 upload_private_file", action == "upload_private_file", action)
        check("user_id 是整数", params["user_id"] == 10001, str(params["user_id"]))
        check("file 用 base64:// 前缀", str(params["file"]).startswith("base64://"), str(params["file"])[:40])
        decoded = base64.b64decode(str(params["file"])[len("base64://"):])
        check("解码回来和原文件一致", decoded == body)
        check("带上对方看到的文件名", params.get("name") == "审核操作日志.txt", str(params.get("name")))

        ok, reason = await manager.send_private_file(10001, sample, max_bytes=8)
        check("超过上限直接拒绝", ok is False and "超过" in reason, reason)

        missing = tmp / "没有这个文件.txt"
        ok, reason = await manager.send_private_file(10001, missing)
        check("文件不存在给出明确原因", ok is False and "不存在" in reason, reason)

        manager._connections.clear()
        ok, reason = await manager.send_private_file(10001, sample)
        check("没有连接时提示适配器未连上", ok is False and "适配器" in reason, reason)

    print("[5] /状态 里看得到适配器")
    settings = main.Settings(data_dir=str(Path(tempfile.mkdtemp()) / "data"))
    manager = main.SubmissionManager(
        database=_NullDB(),  # type: ignore[arg-type]
        connections=main.ConnectionManager(),
        publisher=None,  # type: ignore[arg-type]
        settings=settings,
        http_client=_NullHTTP(),  # type: ignore[arg-type]
    )
    text = await manager.describe_status()
    check("状态里有「适配器连接」", "适配器连接：0 个" in text, text)
    check("状态里不再写死 NapCat 连接", "NapCat 连接：" not in text, text)
    manager.connections.register(FakeWS())  # type: ignore[arg-type]
    manager.connections._connections[0].adapter_label = "SnowCat 6.0.0 协议 v11"
    check("上报过版本就显示出来", "适配器：SnowCat 6.0.0 协议 v11" in await manager.describe_status())

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for name in FAILS:
            print("  -", name)
        raise SystemExit(1)
    print("适配器层自检全部通过")


async def _probe_response() -> dict:
    return {
        "status": "ok",
        "data": {"app_name": "SnowCat", "app_version": "6.0.0", "protocol_version": "v11"},
    }


class _NullDB:
    """describe_status 只查黑名单，这里给个空实现就够。"""

    async def list_blacklist(self) -> list[dict]:
        return []


class _NullHTTP:
    """同上：不发 HTTP 请求就不会被用到。"""


if __name__ == "__main__":
    asyncio.run(main_async())
