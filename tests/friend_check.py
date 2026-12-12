"""好友请求自动通过自检：验证「真的把请求批准了」，而不是发出去就不管。

跑法：python tests/friend_check.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  ok  " if ok else " FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        FAILS.append(name)


class FakeConnection:
    """只实现 call_api，并按剧本返回响应。"""

    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []

    async def call_api(self, action: str, params: dict, *, timeout: float) -> dict:
        self.calls.append((action, params))
        if not self.responses:
            return {"status": "ok", "retcode": 0}
        return self.responses.pop(0)

    async def send_action(self, action: str, params: dict, *, echo: str | None = None) -> None:
        self.calls.append((action, params))


async def main() -> int:
    import main as bot

    settings = dataclasses.replace(
        bot.Settings(),
        friend_auto_approve=True,
        friend_require_keyword=True,
        friend_keywords=("投稿", "校园墙"),
        friend_min_qq_level=0,
        friend_welcome_enabled=False,
        friend_action_timeout=2.0,
    )

    event = {
        "post_type": "request",
        "request_type": "friend",
        "user_id": 246813579,
        "flag": "abc123",
        "comment": "投稿",
    }

    print("[1] 正常通过：调 set_friend_add_request 且带 approve")
    conn = FakeConnection([{"status": "ok", "retcode": 0}])
    ok = await bot.handle_friend_request(dict(event), conn, settings)
    check("返回 True", ok is True)
    check("调用了 set_friend_add_request", conn.calls and conn.calls[0][0] == "set_friend_add_request", str(conn.calls))
    check("带了 flag 与 approve=True", conn.calls[0][1] == {"flag": "abc123", "approve": True}, str(conn.calls))

    print("[2] 适配器拒绝（动作档案没开 requests）→ 重试后返回 False")
    conn = FakeConnection(
        [
            {"status": "failed", "retcode": 1404, "message": "action not enabled"},
            {"status": "failed", "retcode": 1404, "message": "action not enabled"},
        ]
    )
    ok = await bot.handle_friend_request(dict(event), conn, settings)
    check("返回 False（不再悄悄当成成功）", ok is False)
    check("确实重试了一次", len(conn.calls) == 2, str(len(conn.calls)))

    print("[3] 关键词不匹配（QQ 侧用「回答问题」时 comment 是答案）→ 不通过")
    conn = FakeConnection([])
    ok = await bot.handle_friend_request(dict(event, comment="1234"), conn, settings)
    check("返回 False", ok is False)
    check("没有发任何动作", conn.calls == [], str(conn.calls))

    print("[4] 关掉关键词门槛后，任何请求都通过")
    loose = dataclasses.replace(settings, friend_require_keyword=False)
    conn = FakeConnection([{"status": "ok", "retcode": 0}])
    ok = await bot.handle_friend_request(dict(event, comment="1234"), conn, loose)
    check("返回 True", ok is True)
    check("调用了 set_friend_add_request", conn.calls and conn.calls[0][0] == "set_friend_add_request")

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项")
        return 1
    print("好友请求自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
