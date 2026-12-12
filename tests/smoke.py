"""改了 main.py 之后的冒烟测试：只用假对象，不联网、不装依赖。"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import main  # noqa: E402

FAILS: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name} {detail}")


class FakeDB:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.inserts: list[dict] = []
        self.updates: list[tuple[int, dict]] = []
        self.blacklist: dict[int, dict] = {}
        self._next_id = 1

    async def insert_submission(self, **kwargs) -> int:
        row = dict(kwargs)
        row["id"] = self._next_id
        self._next_id += 1
        row.setdefault("qzone_tid", None)
        self.rows.append(row)
        self.inserts.append(row)
        return row["id"]

    async def update_submission(self, submission_id: int, **kwargs) -> None:
        self.updates.append((submission_id, kwargs))

    async def find_submission_by_marker(self, marker: str):
        for row in reversed(self.rows):
            if str(row.get("display_code") or "").upper() == marker.upper():
                return dict(row)
        for row in reversed(self.rows):
            if marker in str(row.get("display_time") or ""):
                return dict(row)
        return None

    async def is_blacklisted(self, user_id: int) -> bool:
        return int(user_id) in self.blacklist

    async def add_blacklist(self, user_id: int, *, reason: str, operator: str, until=None) -> None:
        self.blacklist[int(user_id)] = {
            "user_id": int(user_id),
            "reason": reason,
            "operator": operator,
            "until": until.isoformat(timespec="seconds") if until else None,
        }

    async def get_blacklist_entry(self, user_id: int):
        return self.blacklist.get(int(user_id))

    async def remove_blacklist(self, user_id: int) -> bool:
        return self.blacklist.pop(int(user_id), None) is not None

    async def list_blacklist(self) -> list[dict]:
        return list(self.blacklist.values())

    async def list_user_submissions(self, user_id: int, *, status=None) -> list[dict]:
        return [
            dict(row)
            for row in self.rows
            if int(row.get("user_id") or 0) == int(user_id)
            and (status is None or row.get("status") == status)
        ]

    async def count_recent_rejections(self, user_id: int, *, hours: float) -> int:
        return 0

    async def recent_rejected_texts(self, user_id: int, *, limit: int = 3) -> list[str]:
        return []


class FakeConnections:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []
        self.files: list[tuple[int, str, str]] = []
        self.count = 1
        self.fail_files = False

    async def send_private_msg(self, user_id: int, message: str) -> bool:
        self.messages.append((int(user_id), message))
        return True

    async def send_private_file(self, user_id: int, path, *, name="", timeout=60.0):
        if self.fail_files:
            return False, "模拟失败"
        self.files.append((int(user_id), str(path), name))
        return True, ""

    def adapter_labels(self) -> list[str]:
        """/状态 会问一句「当前连的是哪个适配器」，假对象给空列表即可。"""
        return []


class FakePublisher:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.published: list[tuple[str, list[str]]] = []

    async def delete_post(self, tid: str, curkey: str = "") -> dict:
        self.deleted.append(tid)
        return {"ok": True}

    async def publish(self, content: str, image_paths) -> dict:
        self.published.append((content, list(image_paths)))
        return {"tid": "tid-1"}


def make_manager(tmp: Path, **overrides):
    settings = main.Settings(
        data_dir=str(tmp),
        admin_whitelist=("111",),
        reviewer_whitelist=("222",),
        owner_whitelist=("10001",),
        daily_message_limit=overrides.pop("daily_message_limit", 3),
        **overrides,
    )
    db = FakeDB()
    connections = FakeConnections()
    publisher = FakePublisher()
    manager = main.SubmissionManager(
        settings=settings,
        database=db,
        connections=connections,
        publisher=publisher,
        http_client=None,
    )
    return manager, settings, db, connections, publisher


async def main_async() -> None:
    tmp_root = Path(tempfile.mkdtemp(prefix="campuswall-smoke-"))

    print("[1] 角色与权限")
    manager, settings, db, connections, publisher = make_manager(tmp_root)
    check("所有者是管理员", main.is_admin(settings, 10001))
    check("所有者不是审核员", not main.is_reviewer(settings, 10001))
    check("配置里的管理员", main.is_admin(settings, 111))
    check("配置里的审核员", main.is_reviewer(settings, 222))
    check("审核员没有急停权限", "pause" not in main.admin_actions(settings, 222))
    check("审核员能删帖", "delete" in main.admin_actions(settings, 222))
    check("管理员能重置额度", "reset_quota" in main.admin_actions(settings, 111))
    check(
        "只有所有者能任免",
        "grant_admin" in main.admin_actions(settings, 10001)
        and "grant_admin" not in main.admin_actions(settings, 111),
    )

    print("[2] 在线任免 + 落盘")
    reply = await manager._cmd_grant_role(10001, "333", role_name="reviewer")
    check("设置审核员成功", "已把 QQ 333 设为审核员" in reply, reply)
    check("333 现在是审核员", main.is_reviewer(settings, 333))
    reloaded = main.Settings(
        data_dir=str(tmp_root),
        admin_whitelist=("111",),
        reviewer_whitelist=("222",),
        owner_whitelist=("10001",),
    )
    check("重启后仍然生效", main.is_reviewer(reloaded, 333))
    reply = await manager._cmd_revoke_role(10001, "111", role_name="admin")
    check("撤销管理员成功", "已撤销" in reply, reply)
    check("111 不再是管理员", not main.is_admin(settings, 111))
    check("所有者不能被撤职", "不能被撤职" in await manager._cmd_revoke_role(10001, "10001", role_name="admin"))

    print("[3] 每日额度")
    check("默认每日 9 条", main.Settings().daily_message_limit == 9)
    allowed = [manager.consume_message_quota(9001) for _ in range(3)]
    check("前 3 条放行", all(item is None for item in allowed), str(allowed))
    blocked = manager.consume_message_quota(9001)
    check("第 4 条被拦", blocked is not None and blocked > 0, str(blocked))
    check("管理员不受限", manager.consume_message_quota(111) is None)
    for _ in range(3):
        manager.consume_message_quota(222)
    check("审核员仍受限（第 4 条被拦）", manager.consume_message_quota(222) is not None)
    manager.reset_daily_quota(9001)
    check("重置后可继续发", manager.consume_message_quota(9001) is None)
    old_date = main.quota_date(settings)
    main.quota_date = lambda s, ts=None: "2099-01-01"  # 模拟跨天
    try:
        check("跨天自动归零", manager.consume_message_quota(9001) is None)
    finally:
        main.quota_date = lambda s, ts=None, _old=old_date: _old
    notice = main.format_rate_limit_notice(main.Settings(), 3600)
    check("提示里写了每日 9 条", "9 条" in notice, notice)
    check("提示里写了 0 点重置", "0 点" in notice, notice)

    print("[4] 命令解析 / 理由校验")
    parsed = main.parse_admin_command("/设置管理员 123", settings)
    check("解析设置管理员", parsed == ("grant_admin", "123"), str(parsed))
    parsed = main.parse_admin_command("/重置限额 123 今天的额度给你了", settings)
    check("解析重置限额", parsed == ("reset_quota", "123 今天的额度给你了"), str(parsed))
    parsed = main.parse_admin_command("/审核日志 K7F2M", settings)
    check("解析审核日志", parsed == ("audit_log", "K7F2M"), str(parsed))
    parsed = main.parse_admin_command("/重置全体限额", settings)
    check("解析重置全体", parsed == ("reset_quota_all", ""), str(parsed))
    check(
        "编号+理由",
        main.SubmissionManager._split_marker_reason("K7F2M 泄露他人隐私") == ("K7F2M", "泄露他人隐私"),
    )
    check(
        "时间+理由",
        main.SubmissionManager._split_marker_reason("2026-10-06 18:07:40 泄露他人隐私")
        == ("2026-10-06 18:07:40", "泄露他人隐私"),
    )
    check(
        "只有编号=没理由",
        main.SubmissionManager._split_marker_reason("K7F2M") == ("K7F2M", ""),
    )
    check(
        "只有时间=没理由",
        main.SubmissionManager._split_marker_reason("2026-10-06 18:07:40")
        == ("2026-10-06 18:07:40", ""),
    )

    print("[5] 删帖 / 封禁必须带理由")
    await db.insert_submission(
        user_id=777,
        content="正文",
        images=[],
        status="published",
        risk_level="low",
        reason="内容合规",
        display_code="K7F2M",
        display_time="投稿时间 2026-10-06 18:07:40",
    )
    db.rows[0]["qzone_tid"] = "tid-9"
    reply = await manager._cmd_delete(222, "K7F2M")
    check("无理由删帖被拒", "删帖必须写理由" in reply, reply)
    check("无理由删帖没删空间", publisher.deleted == [], str(publisher.deleted))
    reply = await manager._cmd_delete(222, "K7F2M 泄露他人隐私")
    check("带理由删帖成功", "已删除投稿" in reply, reply)
    check("空间删除被调用", publisher.deleted == ["tid-9"], str(publisher.deleted))
    log = (manager.submission_folder(db.rows[0]) / main.AUDIT_LOG_FILENAME).read_text("utf-8")
    check("审核日志有操作人 QQ", "QQ 222" in log, log)
    check("审核日志有理由", "泄露他人隐私" in log, log)
    check("审核日志有角色", "审核员" in log, log)

    reply = await manager._cmd_tempban(222, "888")
    check("无理由封禁被拒", "封禁必须写理由" in reply, reply)
    check("无理由封禁没进黑名单", 888 not in db.blacklist, str(db.blacklist))
    reply = await manager._cmd_tempban(222, "888 3 多次发违规内容")
    check("带理由封禁成功", "已封禁" in reply, reply)
    check("封禁理由落库", "多次发违规内容" in db.blacklist[888]["reason"], str(db.blacklist))
    reply = await manager._cmd_tempban(222, "889 多次发违规内容")
    check("不写天数也能封禁", "已封禁" in reply and "默认" not in reply, reply)

    print("[6] 存档 + 审核操作日志")
    session = main.SubmissionSession(user_id=777)
    session.messages = [main.CollectedMessage(kind="text", text="这是一条投稿")]
    screenshot = tmp_root / "shot.png"
    screenshot.write_bytes(b"fake-png")
    original = tmp_root / "orig.jpg"
    original.write_bytes(b"fake-jpg")
    folder = await manager.archive_submission(
        session,
        screenshot=screenshot,
        submission_code="K7F2M",
        display_time="投稿时间 2026-10-06 18:07:40",
        anonymous=False,
        originals=[str(original)],
    )
    check("存档目录名含编号与 QQ", folder is not None and folder.name == "K7F2M_777", str(folder))
    if folder:
        names = sorted(p.name for p in folder.iterdir())
        check("截图文件名含编号与 QQ", any(n.startswith("投稿_K7F2M_777") for n in names), str(names))
        check("原图文件名含编号与 QQ", any(n.startswith("原图_K7F2M_777") for n in names), str(names))
        check("目录里有审核操作日志", main.AUDIT_LOG_FILENAME in names, str(names))
        header = (folder / main.AUDIT_LOG_FILENAME).read_text("utf-8")
        check("日志头部有投稿人 QQ", "777" in header, header)
        check("日志头部有编号", "K7F2M" in header, header)

    print("[7] 调取审核操作日志（发文件）")
    reply = await manager._cmd_audit_log(111, "K7F2M")
    check("按编号发送日志", "已把投稿" in reply and "发给你了" in reply, reply)
    check("文件发送被调用", bool(connections.files), str(connections.files))
    sent = connections.files[-1]
    check("发给了操作人", sent[0] == 111, str(sent))
    check("发的是这条投稿的日志", sent[1].endswith(main.AUDIT_LOG_FILENAME) and "K7F2M_777" in sent[1], str(sent))
    reply = await manager._cmd_audit_log(111, "")
    check("不带编号发全局日志", "全局审核操作日志" in reply or "已把" in reply, reply)
    check("全局日志落在 audit 目录", "audit" in connections.files[-1][1], str(connections.files[-1]))

    print("[8] 重置额度命令 + 通知用户")
    manager.consume_message_quota(555)
    reply = await manager._cmd_reset_quota(111, "555")
    check("重置成功回执", "已重置 QQ 555 今日额度" in reply, reply)
    check("给用户发了提示", any(uid == 555 for uid, _msg in connections.messages), str(connections.messages[-1]))
    reply = await manager._cmd_reset_quota(111, "555 今天先给你加回来")
    check("支持自定义提示语", "今天先给你加回来" in reply, reply)
    reply = await manager._cmd_reset_quota_all(111)
    check("全体重置回执", "全体用户" in reply, reply)

    print("[9] 空闲 1 分钟后直接渲染（不再排队）")
    calls: list[int] = []

    async def fake_publish(user_id: int, session=None):
        calls.append(user_id)
        return None

    manager.publish_session = fake_publish  # type: ignore[assignment]
    manager.settings = main.Settings(
        data_dir=str(tmp_root),
        idle_timeout_seconds=0.01,
        admin_whitelist=("111",),
        reviewer_whitelist=("222",),
        owner_whitelist=("10001",),
    )
    manager.sessions[42] = main.SubmissionSession(user_id=42, messages=[main.CollectedMessage(kind="text", text="hi")])
    await manager._idle_then_publish(42)
    check("空闲后直接调用发布", calls == [42], str(calls))
    check("不再有放送队列", not hasattr(manager, "_queue"))

    print("[10] 状态文案 / 帮助按角色裁剪")
    text = await manager.describe_status()
    check("状态里不再有排队放送", "排队等放送" not in text, text)
    check("状态里有审核员人数", "审核员" in text, text)
    help_reviewer = main.format_admin_help(settings, role="reviewer")
    check("审核员帮助没有急停", "停止账号活动" not in help_reviewer, help_reviewer)
    check("审核员帮助有删帖", "删帖" in help_reviewer, help_reviewer)
    help_owner = main.format_admin_help(settings, role="owner")
    check("所有者帮助有任免", "设置管理员" in help_owner, help_owner)

    print("[11] 完整发布流程（打桩渲染与审核）")
    manager2, settings2, db2, connections2, publisher2 = make_manager(tmp_root / "publish")
    settings2 = manager2.settings
    shot_path = settings2.data_dir and (Path(settings2.data_dir) / "fake_shot.png")
    shot_path.parent.mkdir(parents=True, exist_ok=True)
    shot_path.write_bytes(b"png-bytes")

    async def fake_render(session, **kwargs):
        return shot_path

    async def fake_moderate(text, settings, *, image_blocks=None, user_id=0):
        return main.ModerationResult(approved=True, risk_level="low", reason="内容合规")

    original_render, original_moderate = main.render_screenshot, main.call_deepseek_moderation
    main.render_screenshot, main.call_deepseek_moderation = fake_render, fake_moderate
    try:
        session = main.SubmissionSession(user_id=4321)
        session.messages = [main.CollectedMessage(kind="text", text="今天食堂排队好长")]
        manager2.sessions[4321] = session
        result = await manager2.publish_session(4321)
    finally:
        main.render_screenshot, main.call_deepseek_moderation = original_render, original_moderate
    check("发布流程返回 published", result is not None and result["status"] == "published", str(result))
    check("空间发布被调用", len(publisher2.published) == 1, str(publisher2.published))
    check("会话已结束", 4321 not in manager2.sessions)
    check("知识库有投稿记录", len(db2.rows) == 1 and db2.rows[0]["status"] == "pending", str(db2.rows))
    check(
        "存档目录已建",
        (Path(settings2.data_dir) / "archive").is_dir(),
        str(Path(settings2.data_dir) / "archive"),
    )
    folders = list((Path(settings2.data_dir) / "archive").iterdir())
    check("存档目录名含 QQ", bool(folders) and folders[0].name.endswith("_4321"), str(folders))
    log_text = (folders[0] / main.AUDIT_LOG_FILENAME).read_text("utf-8")
    check("日志记录系统审核结果", "系统审核" in log_text, log_text)
    check("日志记录系统发布结果", "系统发布成功" in log_text, log_text)
    check("日志记录编号", "投稿编号" in log_text, log_text)

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{FAILS}")
        raise SystemExit(1)
    print("全部通过")


if __name__ == "__main__":
    asyncio.run(main_async())
