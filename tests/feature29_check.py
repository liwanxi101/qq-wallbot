"""第 29 轮 9 项需求的专项自检（不联网、只用假对象）。

覆盖：竖版背景回退、拒绝文案映射、隐私标记、危机拦截与关怀文案、
撤回时间窗、举报路由、管理群命令解析、每日备份命名与清理、
投稿时间取「最后一条消息」、退出等待。

跑法：python tests/feature29_check.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import main  # noqa: E402
import smoke  # noqa: E402

FAILS: list[str] = []


def check(name: str, condition: bool, detail: object = "") -> None:
    if condition:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name} {detail}")


class GroupConnections(smoke.FakeConnections):
    """补上群里发消息/发图两个接口。"""

    def __init__(self) -> None:
        super().__init__()
        self.group_messages: list[tuple[int, str, int]] = []
        self.group_images: list[tuple[int, str]] = []
        self.group_ok = True

    async def send_group_msg(self, group_id: int, message, *, at_user_id: int = 0) -> bool:
        self.group_messages.append((int(group_id), str(message), int(at_user_id)))
        return self.group_ok

    async def send_group_image(self, group_id: int, path, *, max_bytes: int = 0):
        self.group_images.append((int(group_id), str(path)))
        return self.group_ok, ""


class WatchDB(smoke.FakeDB):
    """记录 update_submission 的调用，并把改动落到 rows 上。"""

    async def update_submission(self, submission_id: int, **kwargs) -> None:
        self.updates.append((submission_id, dict(kwargs)))
        for row in self.rows:
            if int(row["id"]) == int(submission_id):
                row.update(kwargs)
                return


class BackupDB:
    """只实现备份接口的假数据库。"""

    def __init__(self) -> None:
        self.calls: list[Path] = []

    async def backup_to(self, destination) -> Path:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"SQLite format 3\x00fake")
        self.calls.append(target)
        return target


def make_settings(tmp: Path, **overrides) -> main.Settings:
    tmp.mkdir(parents=True, exist_ok=True)
    params = dict(
        data_dir=str(tmp),
        admin_whitelist=("111",),
        reviewer_whitelist=("222",),
        owner_whitelist=("10001",),
        daily_message_limit=9,
    )
    params.update(overrides)
    return main.Settings(**params)


def make_manager(tmp: Path, **overrides):
    settings = make_settings(tmp, **overrides)
    db = WatchDB()
    connections = GroupConnections()
    publisher = smoke.FakePublisher()
    manager = main.SubmissionManager(
        settings=settings,
        database=db,
        connections=connections,
        publisher=publisher,
        http_client=None,
    )
    return manager, settings, db, connections, publisher


async def check_background(tmp: Path) -> None:
    print("[1] 竖版背景（长内容才切换、按宽缩放后顶部裁切）")
    manager, settings, *_ = make_manager(tmp)

    landscape = main.chat_background_bytes(settings)
    portrait = main.chat_background_portrait_bytes(settings)
    # 开源版把内嵌照片删掉了（默认纯白）；带照片的版本才有这两张字节。
    embedded = bool(main._CHAT_BACKGROUND_JPG_BASE64.strip())
    if embedded:
        check("横版背景字节非空", bool(landscape) and len(landscape or b"") > 1000)
        check("竖版背景字节非空", bool(portrait) and len(portrait or b"") > 1000)
    else:
        check("没有内嵌背景时返回 None（走纯白）", landscape is None and portrait is None)

    custom = tmp / "portrait.jpg"
    custom.write_bytes(b"custom-portrait")
    settings2 = make_settings(tmp, chat_background_portrait_path=str(custom))
    check(
        "配了 CHAT_BACKGROUND_PORTRAIT_PATH 就用文件",
        main.chat_background_portrait_bytes(settings2) == b"custom-portrait",
    )
    settings3 = make_settings(tmp, chat_background_portrait_path=str(tmp / "missing.jpg"))
    check(
        "文件不存在时回退到内置竖版（可能为空）",
        main.chat_background_portrait_bytes(settings3) == portrait,
    )

    # 真画布需要真 Pillow；stub 环境下只校验参数边界不崩
    check("宽或高为 0 时返回 None", main.load_chat_background(settings, 0, 100) is None)


async def check_rejection_copy(tmp: Path) -> None:
    print("[2] 拒绝文案按 category 映射成人话")
    _, settings, *_ = make_manager(tmp)
    for category in (
        "ideology",
        "illegal",
        "illegal_trade",
        "blood",
        "violence",
        "horror",
        "porn",
        "privacy",
        "defamation",
        "vulgar",
        "conflict",
        "negativity",
        "qr",
    ):
        result = main.ModerationResult(False, "medium", "模型给的原因", category)
        notice = main.format_rejection_notice(result, settings)
        check(f"{category} 有专属文案", "改一改可以再发" in notice and "审核" not in notice)

    unknown = main.format_rejection_notice(
        main.ModerationResult(False, "low", "x", "whatever"), settings
    )
    check("未知类别回退到兜底文案", "改一改可以再发" in unknown)

    family = main.format_rejection_notice(
        main.ModerationResult(False, "high", "x", "privacy", privacy_flag="family"), settings
    )
    hard = main.format_rejection_notice(
        main.ModerationResult(False, "high", "x", "privacy", privacy_flag="other_hard"), settings
    )
    check("privacy+family 用家人文案", "家人" in family)
    check("privacy+other_hard 用他人隐私文案", hard != family)
    with_code = main.format_rejection_notice(
        main.ModerationResult(False, "low", "x", "vulgar"), settings, submission_code="K7F2M"
    )
    check("带编号时会写进文案", "K7F2M" in with_code)


async def check_privacy_flags(tmp: Path) -> None:
    print("[3] privacy_flag 取值与提示语")
    check(
        "合法取值齐全",
        main._PRIVACY_FLAGS == {"none", "self", "other_soft", "other_hard", "family"},
    )
    fields = main.ModerationResult.__dataclass_fields__
    check("ModerationResult 带 privacy_flag", "privacy_flag" in fields)
    check(
        "默认 privacy_flag=none",
        main.ModerationResult(True, "low", "ok").privacy_flag == "none",
    )
    source = inspect.getsource(main.call_deepseek_moderation)
    check("解析时校验 privacy_flag 白名单", "_PRIVACY_FLAGS" in source)
    check("approved+other_hard/family 会被纠正", 'other_hard' in source and "approved=False" in source)


async def check_crisis(tmp: Path) -> None:
    print("[4] 危机关键词与关怀文案")
    keywords = main.Settings().crisis_keywords
    check("关键词表非空", len(keywords) > 5)
    check("命中「不想活了」", main.crisis_keyword_hit("我今天真的不想活了", keywords))
    check("命中「自杀」", main.crisis_keyword_hit("想自杀", keywords))
    check("正常内容不命中", main.crisis_keyword_hit("今天食堂排队好长", keywords) == "")
    check("空文本不命中", main.crisis_keyword_hit("", keywords) == "")

    # 联系方式是配置项，发布版默认留空；这里显式塞一个号，验证「配了就会写进文案」，
    # 而不是断言某个写死的真实号码。
    _, settings, *_ = make_manager(tmp)
    settings = dataclasses.replace(settings, support_contact_qq=("10001",))
    care = main.crisis_care_message(settings)
    for token in ("12356", "010-82951332", "400-161-9995", "不会发出去", "你不是一个人"):
        check(f"关怀文案包含「{token}」", token in care)
    check("关怀文案带上管理员 QQ", "10001" in care)


async def check_recall(tmp: Path) -> None:
    print("[5] 撤回：24 小时时间窗 + 理由 + 审计")
    manager, settings, db, connections, publisher = make_manager(tmp)
    now = datetime.now(timezone.utc)

    def add_row(code: str, *, status: str, age_hours: float, tid: str | None) -> dict:
        row = {
            "id": db._next_id,
            "user_id": 246813579,
            "display_code": code,
            "display_time": "2026-11-14 10:00:00",
            "status": status,
            "qzone_tid": tid,
            "created_at": (now - timedelta(hours=age_hours)).isoformat(timespec="seconds"),
            "published_at": (now - timedelta(hours=age_hours)).isoformat(timespec="seconds"),
            "images": "[]",
        }
        db._next_id += 1
        db.rows.append(row)
        return row

    add_row("AAA11", status="published", age_hours=1, tid="tid-fresh")
    add_row("BBB22", status="published", age_hours=30, tid="tid-old")
    add_row("CCC33", status="pending", age_hours=0.2, tid=None)

    usage = await manager._cmd_recall(10001, "")
    check("空参数给用法", "用法" in usage and "撤回" in usage)

    missing = await manager._cmd_recall(10001, "ZZZZZ")
    check("找不到编号给出说明", "ZZZZZ" in missing)

    fresh = await manager._cmd_recall(10001, "AAA11 时间写错了")
    check("24h 内撤回成功", "已撤回" in fresh)
    check("调用了 delete_post", publisher.deleted == ["tid-fresh"])
    check(
        "状态改成 deleted 且写理由",
        any(u[0] == 1 and u[1].get("status") == "deleted" and "时间写错了" in str(u[1].get("reason")) for u in db.updates),
    )
    audit_files = list((tmp / "archive").rglob(main.AUDIT_LOG_FILENAME))
    check("撤回写进审核操作日志", bool(audit_files))
    check(
        "日志含操作人与理由",
        audit_files and "时间写错了" in audit_files[0].read_text(encoding="utf-8"),
    )

    old = await manager._cmd_recall(10001, "BBB22 手滑")
    check("超过 24h 拒绝撤回", "超过" in old and "删帖" in old)
    check("超时那条没被删", publisher.deleted == ["tid-fresh"])

    pending = await manager._cmd_recall(10001, "CCC33 作废")
    check("未发布的投稿直接作废", "作废" in pending)
    check("作废不调 delete_post", publisher.deleted == ["tid-fresh"])

    alias = main.parse_admin_command("/撤回 AAA11", settings)
    check("别名「撤回」可用", alias is not None and alias[0] == "recall")
    check(
        "撤回对审核员开放",
        "recall" in main._REVIEWER_ACTIONS and "recall" in main._ADMIN_ACTIONS,
    )


async def check_report(tmp: Path) -> None:
    print("[6] 举报/反馈：任何用户都能用，转到管理群")
    manager, settings, db, connections, publisher = make_manager(tmp, staff_group_id=999)
    db.rows.append(
        {
            "id": 90,
            "user_id": 246813579,
            "display_code": "K7F2M",
            "display_time": "2026-11-14 10:00:00",
            "status": "published",
            "qzone_tid": "tid-90",
            "created_at": "2026-11-14T02:00:00+00:00",
            "images": "[]",
        }
    )
    db._next_id = 91

    check(
        "解析 /举报",
        main.parse_report_command("/举报 K7F2M 挂了我同学", settings) == "K7F2M 挂了我同学",
    )
    check("解析 /反馈", main.parse_report_command("/反馈 晚上别发了", settings) == "晚上别发了")
    check("普通命令不算举报", main.parse_report_command("/状态", settings) is None)

    reply = await manager._cmd_report(123456, "K7F2M 这条挂了我同学的名字")
    check("举报有回执", "谢谢" in reply)
    check("转到管理群", bool(connections.group_messages))
    check(
        "群消息带编号与举报人",
        connections.group_messages
        and "K7F2M" in connections.group_messages[0][1]
        and "123456" in connections.group_messages[0][1],
    )

    no_group_manager, *_ = make_manager(tmp / "nogroup", staff_group_id=0)
    reply2 = await no_group_manager._cmd_report(123456, "随便说说")
    check("没配管理群时告诉用户找管理员", "管理员" in reply2)

    empty = await manager._cmd_report(123456, "")
    check("空举报给用法", "用法" in empty)


async def check_group_commands(tmp: Path) -> None:
    print("[7] 管理群：@机器人 才执行，别的群不理")
    manager, settings, db, connections, publisher = make_manager(tmp, staff_group_id=999)
    check(
        "群命令能解析",
        main.parse_admin_command("/状态", settings) is not None,
    )

    # 不是管理群：完全静默
    await manager.handle_group_message(
        {"group_id": 123, "user_id": 10001, "self_id": 1, "message": [{"type": "text", "data": {"text": "/状态"}}]}
    )
    check("非管理群不回应", not connections.group_messages)
    check("非管理群不记录", not getattr(connections, "group_images", []))

    # 管理群 + 没 @、没前缀：闲聊，不回应
    await manager.handle_group_message(
        {"group_id": 999, "user_id": 10001, "self_id": 1, "message": [{"type": "text", "data": {"text": "今天吃什么"}}]}
    )
    check("群里闲聊不回应", not connections.group_messages)

    # 管理群 + @机器人 + 命令：执行并回到群里
    await manager.handle_group_message(
        {
            "group_id": 999,
            "user_id": 10001,
            "self_id": 1,
            "message": [
                {"type": "at", "data": {"qq": "1"}},
                {"type": "text", "data": {"text": " /状态"}},
            ],
        }
    )
    check("群里 @机器人 执行命令", bool(connections.group_messages))
    check(
        "回复回到群里并 @ 提问人",
        connections.group_messages and connections.group_messages[0][0] == 999
        and connections.group_messages[0][2] == 10001,
    )

    # 字符串形式 + CQ 码
    connections.group_messages.clear()
    await manager.handle_group_message(
        {"group_id": 999, "user_id": 10001, "self_id": 1, "message": "[CQ:at,qq=1] /状态"}
    )
    check("CQ 码字符串也能识别", bool(connections.group_messages))

    # 非管理员在管理群发命令：应得到「没有权限」而不是静默
    connections.group_messages.clear()
    await manager.handle_group_message(
        {"group_id": 999, "user_id": 123456, "self_id": 1, "message": [{"type": "text", "data": {"text": "/状态"}}]}
    )
    check("无权限的人会被明确告知", bool(connections.group_messages))
    check(
        "提示里说明该命令仅管理员可用",
        connections.group_messages
        and "仅管理员可用" in connections.group_messages[0][1],
    )

    # 要求前缀时，@ 了也要带前缀
    strict_manager, strict_settings, *_ = make_manager(
        tmp / "strict", staff_group_id=999, group_require_prefix=True
    )
    strict_conn = strict_manager.connections
    await strict_manager.handle_group_message(
        {
            "group_id": 999,
            "user_id": 10001,
            "self_id": 1,
            "message": [
                {"type": "at", "data": {"qq": "1"}},
                {"type": "text", "data": {"text": " 状态"}},
            ],
        }
    )
    check("GROUP_REQUIRE_PREFIX 生效", not strict_conn.group_messages)


async def check_backup(tmp: Path) -> None:
    print("[8] 每日备份：目录、命名、保留份数、下次时刻")
    _, settings, *_ = make_manager(tmp)
    check("默认备份目录是 <DATA_DIR>/backup", main.backup_directory(settings) == tmp / "backup")
    custom = main.Settings(data_dir=str(tmp), backup_dir=str(tmp / "bak"))
    check("BACKUP_DIR 生效", main.backup_directory(custom) == tmp / "bak")

    now = datetime(2026, 11, 14, 1, 0, tzinfo=main.resolve_display_timezone(settings))
    delay = main.next_backup_delay(settings, now=now)
    check("冷启动时下一次备份在 2 小时内（BACKUP_HOUR=3）", 0 < delay <= 2 * 3600 + 5)
    at = datetime(2026, 11, 14, 3, 0, tzinfo=main.resolve_display_timezone(settings))
    check("正好整点则顺延到明天", main.next_backup_delay(settings, now=at) >= 24 * 3600 - 5)

    db = BackupDB()
    first = await main.backup_database_once(db, settings)
    check("备份文件名 submissions-*.db", first.name.startswith("submissions-") and first.suffix == ".db")
    check("备份文件已落地", first.exists() and first.stat().st_size > 0)

    directory = main.backup_directory(settings)
    for index in range(5):
        (directory / f"submissions-2026010{index}-030000.db").write_bytes(b"x")
    before = sorted(p.name for p in directory.glob("submissions-*.db"))
    removed = main.prune_backups(directory, 3)
    left = sorted(p.name for p in directory.glob("submissions-*.db"))
    check("只保留最近 N 份", len(left) == 3, left)
    check("删掉的正好是最旧的那些", before[: len(before) - 3] == [p.name for p in removed])
    check("keep<=0 不清理", main.prune_backups(directory, 0) == [])

    check("BACKUP_ENABLED 默认开", main.Settings().backup_enabled is True)
    check("BACKUP_HOUR 默认 3", main.Settings().backup_hour == 3)


async def check_timing_and_shutdown(tmp: Path) -> None:
    print("[9] 投稿时间用最后一条消息；退出时等任务收尾")
    source = inspect.getsource(main.SubmissionManager.publish_session)
    check("display_time 取自 session.updated_at", "format_submission_time(self.settings, session.updated_at" in source)
    check("含 published_at 列", ("published_at", "TEXT") in main._SUBMISSION_ADDED_COLUMNS)

    manager, settings, *_ = make_manager(tmp, shutdown_timeout_seconds=0.5)
    slow = asyncio.create_task(asyncio.sleep(30))
    manager._tasks.add(slow)
    started = asyncio.get_running_loop().time()
    await manager.shutdown()
    elapsed = asyncio.get_running_loop().time() - started
    check("退出等待有超时上限", elapsed < 5, elapsed)
    check("超时的任务被取消", slow.cancelled())


async def check_report_through_private(tmp: Path) -> None:
    print("[6b] 普通用户私聊 /反馈 能直达管理群")
    import time as _time

    manager, settings, db, connections, publisher = make_manager(tmp, staff_group_id=999)
    event = {
        "message_type": "private",
        "user_id": 123456,
        "self_id": 1,
        "message": [{"type": "text", "data": {"text": "/反馈 希望晚上十点后不要再发投稿了"}}],
    }
    await manager.handle_private_message(event)
    check("普通用户收到回执", bool(connections.messages))
    check("回执说明已转给管理员", connections.messages and "管理员" in connections.messages[0][1])
    check("管理群收到反馈", bool(connections.group_messages))
    check(
        "反馈内容进了群消息",
        connections.group_messages and "晚上十点" in connections.group_messages[0][1],
    )
    _time  # 保持导入不被裁剪


async def check_crisis_flow(tmp: Path) -> None:
    print("[8b] 危机投稿：不渲染不发布，关怀 + 保密上报")
    import time as _time

    manager, settings, db, connections, publisher = make_manager(tmp, staff_group_id=999)
    session = main.SubmissionSession(user_id=246813579, nickname="五班刘小僖")
    session.updated_at = _time.time()
    session.messages = [main.CollectedMessage(kind="text", text="我真的不想活了，太累了")]

    await manager._handle_crisis_submission(
        session, 246813579, "我真的不想活了，太累了", source="关键词：不想活"
    )

    private = [text for uid, text in connections.messages if uid == 246813579]
    check("投稿人先收到关怀话术", private and "12356" in private[0])
    check(
        "关怀话术里带上了那段话（原样）",
        len(private) >= 2 and private[1] == main._CRISIS_COMFORT_LETTER,
    )
    check(
        "那段话里有「活下去吧，答应我」",
        len(private) >= 2 and "活下去吧，答应我" in private[1],
    )
    crisis_rows = [row for row in db.inserts if str(row.get("status")) == "crisis"]
    check("数据库只留一条 crisis 记录（不重复入库）", len(crisis_rows) == 1)
    check("没有调用空间发布", not publisher.published)
    check("管理群没有收到（保密）", not connections.group_messages)
    owners = [text for uid, text in connections.messages if uid == 10001]
    check("所有者私聊收到含原文的上报", owners and "不想活了" in owners[0])


async def main_async() -> None:
    root = Path(tempfile.mkdtemp(prefix="campuswall-feature29-"))
    await check_background(root / "bg")
    await check_rejection_copy(root / "copy")
    await check_privacy_flags(root / "flags")
    await check_crisis(root / "crisis")
    await check_recall(root / "recall")
    await check_report(root / "report")
    await check_report_through_private(root / "report2")
    await check_crisis_flow(root / "crisis2")
    await check_group_commands(root / "group")
    await check_backup(root / "backup")
    await check_timing_and_shutdown(root / "shutdown")

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for name in FAILS:
            print(f" - {name}")
        raise SystemExit(1)
    print("第 29 轮功能自检全部通过")


if __name__ == "__main__":
    asyncio.run(main_async())
