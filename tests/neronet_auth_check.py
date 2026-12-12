"""NeroNet 认证模式自检：不联网，用假 _ws_action 验证取 Cookie 的逻辑。

跑法：python tests/neronet_auth_check.py
它会从 _neronet_src 里加载真的 qzone-sdk（如果存在），否则跳过。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "reference" / "qzone_pkg" / "unpacked"))

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  ok  " if ok else " FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        FAILS.append(name)


async def main() -> int:
    import main as bot

    if bot.NeroNetAuthProvider is None:
        print("跳过：本机没有可用的 qzone-sdk")
        return 0

    print("[1] 正常路径：拿到 qzone.qq.com 的 Cookie 与账号")
    cookies = (
        "uin=o0123456789; skey=@abcdefgh; p_skey=ZZZ123456; "
        "pt4_token=xyz; qz_gdt=h#1234"
    )

    class Fake(bot.NeroNetAuthProvider):
        def __init__(self) -> None:  # 不连 WS
            self.ws_url = "ws://127.0.0.1:3001"
            self.timeout = 5.0
            self.calls: list[tuple[str, dict]] = []

        async def _ws_action(self, action: str, params: dict) -> dict:
            self.calls.append((action, params))
            if action == "get_cookies":
                return {"cookies": cookies}
            if action == "get_login_info":
                return {"user_id": 246813579}
            raise AssertionError(f"未预期的动作：{action}")

    fake = Fake()
    info = await fake.get_auth()
    check("请求的域名是 qzone.qq.com", fake.calls[0][1] == {"domain": "qzone.qq.com"}, str(fake.calls))
    check("UIN 正确", info.uin == "246813579", info.uin)
    check("p_skey 正确", info.p_skey == "ZZZ123456", info.p_skey)
    check("g_tk 已算出（非 0）", info.g_tk != 0, str(info.g_tk))

    print("[2] Cookie 缺 p_skey 时报错，而不是把空钥匙送去发布")
    class NoPSkey(Fake):
        async def _ws_action(self, action: str, params: dict) -> dict:
            if action == "get_cookies":
                return {"cookies": "uin=o0123456789; skey=@abc"}
            return {"user_id": 246813579}

    try:
        await NoPSkey().get_auth()
    except Exception as exc:  # noqa: BLE001
        check("抛出可读错误", "p_skey" in str(exc), str(exc))
    else:
        check("抛出可读错误", False, "没有抛异常")

    print("[3] 账号取不到时报错")
    class NoLogin(Fake):
        async def _ws_action(self, action: str, params: dict) -> dict:
            if action == "get_cookies":
                return {"cookies": cookies}
            return {"user_id": 0}

    try:
        await NoLogin().get_auth()
    except Exception as exc:  # noqa: BLE001
        check("抛出可读错误", "登录" in str(exc), str(exc))
    else:
        check("抛出可读错误", False, "没有抛异常")

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项")
        return 1
    print("NeroNet 认证模式自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
