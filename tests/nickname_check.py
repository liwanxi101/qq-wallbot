"""昵称补齐自检：事件里没带 sender.nickname 时，向适配器查一次并缓存。

跑法（推荐）：python tests/run_all.py nickname_check.py
也可以单独跑：python tests/nickname_check.py（默认导入根目录那份 main.py）
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import main  # noqa: E402
import smoke  # noqa: E402

FAILS: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name} {detail}")


class ApiConnections(smoke.FakeConnections):
    """记录 call_api 的调用，并按预设返回（或抛异常）。"""

    def __init__(self, payload=None, error: Exception | None = None) -> None:
        super().__init__()
        self.calls: list[tuple[str, dict]] = []
        self.payload = payload
        self.error = error

    async def call_api(self, action, params=None, *, timeout=10.0):  # type: ignore[override]
        self.calls.append((action, dict(params or {})))
        if self.error is not None:
            raise self.error
        return self.payload


async def main_async() -> None:
    tmp_root = Path(tempfile.mkdtemp(prefix="nickname-check-"))

    print("[1] 事件里带了昵称时不去查适配器")
    manager, settings, db, conns, publisher = smoke.make_manager(tmp_root / "a")
    api = ApiConnections(payload={"status": "ok", "data": {"nickname": "不该用到"}})
    manager.connections = api  # type: ignore[assignment]
    event = {
        "post_type": "message",
        "message_type": "private",
        "user_id": 2001,
        "sender": {"nickname": "五班刘小僖"},
        "message": [{"type": "text", "data": {"text": "占位投稿内容一段"}}],
        "time": 0,
    }
    await manager.handle_private_message(event)
    check("没有多余的适配器查询", api.calls == [], str(api.calls))
    check("会话昵称取事件里的值", manager.sessions[2001].nickname == "五班刘小僖",
          str(manager.sessions[2001].nickname))

    print("[2] 事件里没有 sender 时查 get_stranger_info 并补上")
    manager, settings, db, conns, publisher = smoke.make_manager(tmp_root / "b")
    api = ApiConnections(payload={"status": "ok", "retcode": 0, "data": {"nickname": "王小明"}})
    manager.connections = api  # type: ignore[assignment]
    event = {
        "post_type": "message",
        "message_type": "private",
        "user_id": 2002,
        "message": [{"type": "text", "data": {"text": "没有 sender 字段的投稿内容"}}],
        "time": 0,
    }
    await manager.handle_private_message(event)
    check("调用了 get_stranger_info", [c[0] for c in api.calls] == ["get_stranger_info"],
          str(api.calls))
    check("传了 user_id 参数", api.calls and api.calls[0][1].get("user_id") == 2002, str(api.calls))
    check("昵称已补上", manager.sessions[2002].nickname == "王小明",
          str(manager.sessions[2002].nickname))

    print("[3] 缓存生效：同一个用户第二次不再查询")
    api.calls.clear()
    await manager.handle_private_message(
        {
            "post_type": "message",
            "message_type": "private",
            "user_id": 2002,
            "message": [{"type": "text", "data": {"text": "第二条投稿内容也可以"}}],
            "time": 0,
        }
    )
    check("第二次没有再查询", api.calls == [], str(api.calls))
    check("昵称仍是缓存里的值", manager.sessions[2002].nickname == "王小明")

    print("[4] 适配器把昵称填成 QQ 号：视为没给，仍然要查")
    manager, settings, db, conns, publisher = smoke.make_manager(tmp_root / "c")
    api = ApiConnections(payload={"status": "ok", "data": {"nickname": "小明同学"}})
    manager.connections = api  # type: ignore[assignment]
    await manager.handle_private_message(
        {
            "post_type": "message",
            "message_type": "private",
            "user_id": 2003,
            "sender": {"nickname": "2003"},
            "message": [{"type": "text", "data": {"text": "昵称是号码的情况"}}],
            "time": 0,
        }
    )
    check("仍然发起了查询", [c[0] for c in api.calls] == ["get_stranger_info"], str(api.calls))
    check("用的是查回来的昵称", manager.sessions[2003].nickname == "小明同学",
          str(manager.sessions[2003].nickname))

    print("[5] 查询失败不影响投稿流程")
    manager, settings, db, conns, publisher = smoke.make_manager(tmp_root / "d")
    api = ApiConnections(error=RuntimeError("动作未启用"))
    manager.connections = api  # type: ignore[assignment]
    await manager.handle_private_message(
        {
            "post_type": "message",
            "message_type": "private",
            "user_id": 2004,
            "message": [{"type": "text", "data": {"text": "查询失败也要正常收稿"}}],
            "time": 0,
        }
    )
    session = manager.sessions.get(2004)
    check("会话照常建立", session is not None)
    check("昵称保持空（渲染时回落 QQ 号）", session is not None and session.nickname == "",
          str(session.nickname if session else None))
    check("消息已收下", session is not None and session.messages,
          str(len(session.messages) if session else 0))

    print("[6] 适配器返回空昵称时不去覆盖")
    manager, settings, db, conns, publisher = smoke.make_manager(tmp_root / "e")
    api = ApiConnections(payload={"status": "ok", "data": {}})
    manager.connections = api  # type: ignore[assignment]
    await manager.handle_private_message(
        {
            "post_type": "message",
            "message_type": "private",
            "user_id": 2005,
            "message": [{"type": "text", "data": {"text": "空昵称的情况"}}],
            "time": 0,
        }
    )
    check("昵称仍为空", manager.sessions[2005].nickname == "",
          str(manager.sessions[2005].nickname))
    check("没有写进缓存", 2005 not in manager._nickname_cache)

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for name in FAILS:
            print("  -", name)
        raise SystemExit(1)
    print("昵称补齐自检全部通过")


if __name__ == "__main__":
    asyncio.run(main_async())
