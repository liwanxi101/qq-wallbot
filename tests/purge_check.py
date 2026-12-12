"""第三轮新增功能的专项自检：清空历史投稿（PURGE_BEFORE / 清理旧说说）+ 图片失败诊断。

跑法：python tests/purge_check.py
只用假对象，不联网、不装依赖。
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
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


class PurgeDB(smoke.FakeDB):
    """在 FakeDB 上补 purge 用得到的方法。"""

    def __init__(self) -> None:
        super().__init__()
        self.cutoffs: list[str] = []

    async def list_published_before(self, cutoff_utc: str | None) -> list[dict]:
        self.cutoffs.append(str(cutoff_utc))
        # 照抄真实 SQL 的过滤条件：status='published' 且 qzone_tid 非 NULL 非空串
        published = [
            dict(row)
            for row in self.rows
            if row.get("status") == "published"
            and row.get("qzone_tid") is not None
            and str(row.get("qzone_tid")) != ""
        ]
        return main._published_before(published, cutoff_utc)

    async def submission_stats(self) -> dict:
        by_status: dict[str, int] = {}
        for row in self.rows:
            key = str(row.get("status"))
            by_status[key] = by_status.get(key, 0) + 1
        deletable = sum(
            1
            for row in self.rows
            if row.get("status") == "published" and str(row.get("qzone_tid") or "").strip()
        )
        stamps = [str(row.get("created_at") or "") for row in self.rows]
        stamps = [s for s in stamps if s]
        return {
            "total": len(self.rows),
            "by_status": by_status,
            "deletable": deletable,
            "first": min(stamps) if stamps else "",
            "last": max(stamps) if stamps else "",
        }

    async def update_submission(self, submission_id: int, **kwargs) -> None:
        self.updates.append((submission_id, kwargs))
        for row in self.rows:
            if int(row["id"]) == int(submission_id):
                row.update(kwargs)
                break


def make(tmp: Path):
    settings = main.Settings(
        data_dir=str(tmp),
        admin_whitelist=("111",),
        reviewer_whitelist=("222",),
        owner_whitelist=("10001",),
        daily_message_limit=3,
    )
    db = PurgeDB()
    connections = smoke.FakeConnections()
    publisher = smoke.FakePublisher()
    manager = main.SubmissionManager(
        settings=settings,
        database=db,
        connections=connections,
        publisher=publisher,
        http_client=None,
    )
    return manager, settings, db, connections, publisher


async def main_async() -> None:
    tmp_root = Path(tempfile.mkdtemp(prefix="campuswall-purge-"))

    print("[1] 日期解析（DISPLAY_TIMEZONE 当天 0 点 → UTC）")
    manager, settings, db, connections, publisher = make(tmp_root / "a")
    cut = main.parse_date_cutoff("2026-10-31", settings)
    check(
        "2026-10-31 → 前一日 16:00 UTC",
        cut is not None and cut.isoformat() == "2026-10-30T16:00:00+00:00",
        str(cut),
    )
    for text in ("2026/10/31", "2026.10.31", "2026年10月31日"):
        same = main.parse_date_cutoff(text, settings)
        check(f"等价写法 {text}", same == cut, str(same))
    with_time = main.parse_date_cutoff("2026-10-31 12:30", settings)
    check(
        "带时间也认（12:30 北京时间）",
        with_time is not None and with_time.isoformat() == "2026-10-31T04:30:00+00:00",
        str(with_time),
    )
    for bad in ("", "2026-13-01", "昨天", "2026-10-32"):
        check(f"非法日期返回 None：{bad!r}", main.parse_date_cutoff(bad, settings) is None)

    print("[2] 命令别名与权限")
    parsed = main.parse_admin_command("/清理旧说说 2026-10-31", settings)
    check("别名映射到 purge_old", parsed == ("purge_old", "2026-10-31"), str(parsed))
    for alias in ("清理旧投稿", "删除旧说说", "清理空间"):
        got = main.parse_admin_command(f"/{alias} 2026-10-31", settings)
        check(f"别名 {alias}", got == ("purge_old", "2026-10-31"), str(got))
    check("所有者有清理权限", "purge_old" in main.admin_actions(settings, 10001))
    check("管理员没有清理权限", "purge_old" not in main.admin_actions(settings, 111))
    check("审核员没有清理权限", "purge_old" not in main.admin_actions(settings, 222))
    check(
        "帮助里写了清理命令",
        "清理旧说说" in main.format_admin_help(settings, role="owner"),
    )
    check(
        "管理员帮助里没有清理命令",
        "清理旧说说" not in main.format_admin_help(settings, role="admin"),
    )

    print("[3] 命令参数校验（不许乱来）")
    reply = await manager._cmd_purge_old(10001, "")
    check("不给日期回用法", "用法" in reply, reply)
    reply = await manager._cmd_purge_old(10001, "昨天")
    check("日期非法回提示", "不是有效日期" in reply, reply)
    future = (datetime.now(timezone.utc) + timedelta(days=400)).strftime("%Y-%m-%d")
    reply = await manager._cmd_purge_old(10001, future)
    check("未来日期拒绝执行", "看起来是打错了" in reply and not publisher.deleted, reply)
    check("拒绝时没有调用删除", publisher.deleted == [], str(publisher.deleted))

    print("[4] 实际删除：有 tid 的删、没 tid 的记失败")
    db.rows = [
        {"id": 1, "user_id": 9001, "content": "旧的", "status": "published",
         "qzone_tid": "tid-a", "display_code": "AAAAA",
         "created_at": "2026-09-01T03:00:00+00:00"},
        {"id": 2, "user_id": 9002, "content": "旧的", "status": "published",
         "qzone_tid": "tid-b", "display_code": "BBBBB",
         "created_at": "2026-10-30 15:59:59"},
        {"id": 3, "user_id": 9003, "content": "tid 是空白的", "status": "published",
         "qzone_tid": "   ", "display_code": "CCCCC",
         "created_at": "2026-09-02T03:00:00+00:00"},
        {"id": 4, "user_id": 9004, "content": "新的", "status": "deleted",
         "qzone_tid": "tid-d", "display_code": "DDDDD",
         "created_at": "2026-09-03T03:00:00+00:00"},
    ]
    result = await manager.purge_published_before(cut, operator_id=10001)
    check("库里符合条件 3 条", result["total"] == 3, str(result))
    check("删掉 2 条", sorted(result["deleted"]) == [1, 2], str(result["deleted"]))
    check("失败 1 条（没 tid）", len(result["failed"]) == 1, str(result["failed"]))
    check("publisher 收到两个 tid", publisher.deleted == ["tid-a", "tid-b"], str(publisher.deleted))
    check("已发布的行被标 deleted", db.rows[0]["status"] == "deleted" and db.rows[1]["status"] == "deleted")
    check("没 tid 的那条没被改", db.rows[2]["status"] == "published", str(db.rows[2]))
    check("只查了 published", db.cutoffs and "T16:00:00" in db.cutoffs[-1], str(db.cutoffs))
    audit = (Path(settings.data_dir) / "audit" / main.AUDIT_LOG_FILENAME).read_text("utf-8")
    check("全局日志记了清理", "清理旧说说" in audit, audit[:200])
    check("全局日志记了操作人", "10001" in audit)
    folder_log = (
        Path(settings.data_dir) / "archive" / "AAAAA_9001" / main.AUDIT_LOG_FILENAME
    )
    check("投稿存档目录里也有一份", folder_log.is_file(), str(folder_log))

    print("[5] 命令成功路径的回报")
    db.rows = [
        {"id": 11, "user_id": 9101, "content": "x", "status": "published",
         "qzone_tid": "tid-x", "display_code": "XXXXX",
         "created_at": "2026-10-01T00:00:00+00:00"},
    ]
    reply = await manager._cmd_purge_old(10001, "2026-10-31")
    check("回报里有条数", "删除成功 1 条" in reply, reply)
    check("回报里说明了限制", "没有「列出全部说说」的接口" in reply, reply)
    check("先发了一条开始提示", any("开始清理" in text for _, text in connections.messages),
          str(connections.messages))

    print("[6] PURGE_BEFORE 配置项")
    os.environ["PURGE_BEFORE"] = "2026-10-31"
    try:
        cfg = main.Settings.from_env()
        check("环境变量被读到", cfg.purge_before == "2026-10-31", repr(cfg.purge_before))
    finally:
        os.environ.pop("PURGE_BEFORE", None)
    check("默认值为空", main.Settings.from_env().purge_before == "")

    print("[7] 老库时间格式（字符串比较会漏记录，必须按时间比）")
    check(
        "带 +00:00 解析正常",
        main._parse_db_time("2026-10-30T12:34:56+00:00")
        == datetime(2026, 10, 30, 12, 34, 56, tzinfo=timezone.utc),
    )
    check(
        "空格分隔解析正常",
        main._parse_db_time("2026-10-30 12:34:56")
        == datetime(2026, 10, 30, 12, 34, 56, tzinfo=timezone.utc),
    )
    check(
        "不带时区按 UTC",
        main._parse_db_time("2026-10-30T12:34:56")
        == datetime(2026, 10, 30, 12, 34, 56, tzinfo=timezone.utc),
    )
    check("空值返回 None", main._parse_db_time("") is None)
    check("乱码返回 None", main._parse_db_time("昨天") is None)
    mixed = [
        {"id": 1, "created_at": "2026-10-30T12:00:00+00:00"},
        {"id": 2, "created_at": "2026-10-30 15:00:00"},
        {"id": 3, "created_at": "2026-10-31T00:00:00+00:00"},
        {"id": 4, "created_at": "坏数据"},
    ]
    picked = main._published_before(mixed, "2026-10-30T16:00:00+00:00")
    check("混格式也能正确挑出 2 条", [r["id"] for r in picked] == [1, 2], str(picked))
    check("cutoff 传 None 表示全要", len(main._published_before(mixed, None)) == 4)
    try:
        main._published_before(mixed, "2026-13-99")
        check("非法 cutoff 抛错", False)
    except ValueError:
        check("非法 cutoff 抛错", True)

    print("[8] 清理诊断：从 QQ 上就能看出为什么没删")
    db.rows = [
        {"id": 21, "user_id": 9201, "content": "a", "status": "published",
         "qzone_tid": "tid-1", "display_code": "AAAAA",
         "created_at": "2026-09-01T00:00:00+00:00"},
        {"id": 22, "user_id": 9202, "content": "b", "status": "published",
         "qzone_tid": "", "display_code": "BBBBB",
         "created_at": "2026-09-02T00:00:00+00:00"},
        {"id": 23, "user_id": 9203, "content": "c", "status": "rejected",
         "qzone_tid": "", "display_code": "CCCCC",
         "created_at": "2026-09-03T00:00:00+00:00"},
    ]
    parsed = main.parse_admin_command("/清理诊断 2026-10-31", settings)
    check("别名映射到 purge_report", parsed == ("purge_report", "2026-10-31"), str(parsed))
    check("管理员有诊断权限", "purge_report" in main.admin_actions(settings, 111))
    check("审核员没有诊断权限", "purge_report" not in main.admin_actions(settings, 222))
    report = await manager._cmd_purge_report(111, "2026-10-31")
    check("诊断里有总条数", "全部记录 3 条" in report, report)
    check("诊断里有可删条数", "真能删掉）1 条" in report, report)
    check("诊断里有按状态", "published 2" in report and "rejected 1" in report, report)
    check("诊断里给出命中条数", "的已发布投稿：1 条" in report, report)
    check("诊断里写了 PURGE_BEFORE 状态", "未设置" in report, report)
    report_empty = await manager._cmd_purge_report(111, "")
    check("不给日期也能看概况", "全部记录 3 条" in report_empty, report_empty)
    db.rows = []
    report_none = await manager._cmd_purge_report(111, "")
    check("空库时说明原因", "库里没有可删的说说" in report_none, report_none)

    print("[9] 一条都没命中时要说清原因（不是静默）")
    db.rows = []
    empty = await manager.purge_published_before(cut, operator_id=10001)
    check("返回 0 条并带统计", empty["total"] == 0 and empty.get("stats") is not None, str(empty))
    audit_all = (Path(settings.data_dir) / "audit" / main.AUDIT_LOG_FILENAME).read_text("utf-8")
    check("全局日志里写明没有命中", "没有命中任何可删记录" in audit_all, audit_all[-300:])

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{FAILS}")
        raise SystemExit(1)
    print("全部通过")


if __name__ == "__main__":
    asyncio.run(main_async())
