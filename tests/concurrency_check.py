"""并发闸门自检：同时处理的投稿上限为 N 篇，超出排队，先到先渲染。

跑法：python tests/concurrency_check.py
只用假对象，不联网、不装依赖。核心手法：把 publish_session 换成一个「卡住不返回」
的假函数，这样就能精确控制哪几篇正在「渲染中」，观察闸门的行为。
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


class Gate:
    """把 publish_session 换成可控的假实现，记录「谁在跑、谁跑完了」。"""

    def __init__(self) -> None:
        self.started: list[int] = []
        self.finished: list[int] = []
        self.running: set[int] = set()
        self.gates: dict[int, asyncio.Event] = {}
        self.peak = 0

    async def publish(self, user_id: int) -> None:
        self.started.append(user_id)
        self.running.add(user_id)
        self.peak = max(self.peak, len(self.running))
        event = self.gates.setdefault(user_id, asyncio.Event())
        try:
            await event.wait()
        finally:
            self.running.discard(user_id)
            self.finished.append(user_id)

    def let_finish(self, user_id: int) -> None:
        self.gates.setdefault(user_id, asyncio.Event()).set()


def make_gated(tmp: Path, limit: int, notice: float = 5.0):
    manager, settings, db, connections, publisher = smoke.make_manager(
        tmp,
        max_concurrent_submissions=limit,
        queue_notice_seconds=notice,
        idle_timeout_seconds=0.01,
    )
    gate = Gate()
    manager.publish_session = gate.publish  # type: ignore[assignment]
    return manager, settings, gate


async def wait_until(predicate, timeout: float = 3.0) -> bool:
    """轮询等到条件成立（异步测试里比固定 sleep 稳）。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return predicate()


async def main_async() -> None:
    tmp_root = Path(tempfile.mkdtemp(prefix="campuswall-gate-"))

    print("[1] 上限 2：前两篇直接开跑，第三篇排队")
    manager, settings, gate = make_gated(tmp_root / "a", limit=2)
    tasks = [asyncio.create_task(manager._idle_then_publish(uid)) for uid in (1, 2, 3)]
    ok = await wait_until(lambda: len(gate.started) == 2 and len(manager._render_queue) == 1)
    check("两篇在渲染、一篇在排队", ok, f"started={gate.started} queued={manager._render_queue}")
    check("并发峰值不超过上限", gate.peak <= 2, f"peak={gate.peak}")
    check("第三篇确实还没开始", 3 not in gate.started, f"started={gate.started}")
    check("排队的是第三篇", manager._render_slot_waiting(3) == 1)

    snapshot = manager._render_queue_snapshot()
    check("状态快照：上限为 2", snapshot["limit"] == 2, str(snapshot))
    check("状态快照：正在渲染 2 篇", len(snapshot["running"]) == 2, str(snapshot))
    check("状态快照：队列里 1 篇", snapshot["queued"] == [3], str(snapshot))

    print("[2] 释放一个名额 → 队首被唤醒（先到先渲染）")
    gate.let_finish(1)
    ok = await wait_until(lambda: 3 in gate.started)
    check("第三篇在名额空出后开始渲染", ok, f"started={gate.started}")
    check("队列已清空", manager._render_queue == [])
    check("并发仍然不超过 2", len(gate.running) <= 2, f"running={gate.running}")

    gate.let_finish(2)
    gate.let_finish(3)
    await asyncio.gather(*tasks, return_exceptions=True)
    check("全部结束后不再占用名额", manager._holding_slot == {}, str(manager._holding_slot))
    check("全部结束后信号量已归还", not manager._render_slots.locked())

    print("[3] 排队顺序 = 到达顺序（FIFO），不插队")
    manager, settings, gate = make_gated(tmp_root / "b", limit=1)
    tasks = [asyncio.create_task(manager._idle_then_publish(uid)) for uid in (11, 12, 13)]
    await wait_until(lambda: len(gate.started) == 1 and len(manager._render_queue) == 2)
    check("队列顺序为 12、13", [uid for uid, _ in manager._render_queue] == [12, 13],
          str(manager._render_queue))
    for uid in (11, 12, 13):
        gate.let_finish(uid)
        await wait_until(lambda: uid not in gate.running)
        await asyncio.sleep(0.02)
    await asyncio.gather(*tasks, return_exceptions=True)
    check("渲染顺序是先到先得", gate.started == [11, 12, 13], str(gate.started))

    print("[4] 排队中被取消：不泄漏名额，后来者仍能跑")
    manager, settings, gate = make_gated(tmp_root / "c", limit=1)
    first = asyncio.create_task(manager._idle_then_publish(21))
    await wait_until(lambda: len(gate.started) == 1)
    queued_task = asyncio.create_task(manager._idle_then_publish(22))
    await wait_until(lambda: len(manager._render_queue) == 1)
    queued_task.cancel()      # 模拟「排队期间用户又发了一条」→ 定时器被取消
    try:
        await queued_task
    except asyncio.CancelledError:
        pass
    check("被取消的投稿已退出队列", manager._render_queue == [], str(manager._render_queue))
    check("取消排队不影响正在渲染的那篇", 21 in gate.running, str(gate.running))

    later = asyncio.create_task(manager._idle_then_publish(23))
    await asyncio.sleep(0.05)
    check("后来者排在队里等名额", [uid for uid, _ in manager._render_queue] == [23],
          str(manager._render_queue))
    gate.let_finish(21)
    ok = await wait_until(lambda: 23 in gate.started)
    check("名额释放后后来者能跑（没有泄漏）", ok, f"started={gate.started}")
    gate.let_finish(23)
    await asyncio.gather(first, later, return_exceptions=True)

    print("[5] cancel_render_queue：暂停时清空队列，不动正在渲染的")
    manager, settings, gate = make_gated(tmp_root / "d", limit=1)
    running = asyncio.create_task(manager._idle_then_publish(31))
    await wait_until(lambda: len(gate.started) == 1)
    waiting = [asyncio.create_task(manager._idle_then_publish(uid)) for uid in (32, 33)]
    await wait_until(lambda: len(manager._render_queue) == 2)
    removed = manager.cancel_render_queue()
    check("清空了 2 篇排队", removed == 2, str(removed))
    check("队列为空", manager._render_queue == [])
    check("正在渲染的没被中断", 31 in gate.running, str(gate.running))
    await asyncio.gather(*waiting, return_exceptions=True)
    check("被清空的投稿没有开始渲染", 32 not in gate.started and 33 not in gate.started,
          str(gate.started))
    gate.let_finish(31)
    await asyncio.gather(running, return_exceptions=True)
    check("运行的那篇正常结束且名额归还", not manager._render_slots.locked())

    print("[6] 排队超时只提示、不打断")
    manager, settings, gate = make_gated(tmp_root / "e", limit=1, notice=0.05)
    notices: list[tuple[int, str]] = []

    async def fake_notify(user_id: int, text: str) -> None:
        notices.append((user_id, text))

    manager._notify = fake_notify  # type: ignore[assignment]
    runner = asyncio.create_task(manager._idle_then_publish(41))
    await wait_until(lambda: len(gate.started) == 1)
    queued = asyncio.create_task(manager._idle_then_publish(42))
    await wait_until(lambda: any(uid == 42 for uid, _ in notices), timeout=2.0)
    check("排队超时给用户发了提示", any(uid == 42 for uid, _ in notices), str(notices))
    check("提示里说明了还在队列中", any("队列" in text for _, text in notices), str(notices))
    check("提示后仍在等待（没有放弃）", 42 not in gate.started, str(gate.started))
    gate.let_finish(41)
    ok = await wait_until(lambda: 42 in gate.started)
    check("等够名额后照常开始渲染", ok, str(gate.started))
    gate.let_finish(42)
    await asyncio.gather(runner, queued, return_exceptions=True)

    print("[7] 同一个同学的两篇投稿各自占名额、各自归还")
    manager, settings, gate = make_gated(tmp_root / "g", limit=2)
    acquired: list[bool] = []

    async def holder(user_id: int) -> None:
        acquired.append(await manager._wait_for_render_slot(user_id))
        await asyncio.sleep(0.05)
        manager._release_render_slot(user_id)

    # 同一个 QQ 的两篇投稿：两个任务、一个 user_id。用 user_id 记账会互相覆盖，
    # 结果是两个任务只还回去一个名额（名额被永久吞掉）。
    await asyncio.gather(holder(7), holder(7))
    check("两篇都拿到了名额", acquired == [True, True], str(acquired))
    check("名额全部归还（没有漏还）", manager._render_slots._value == 2,  # noqa: SLF001
          str(manager._render_slots._value))
    check("持有记录已清空", not manager._holding_slot, str(manager._holding_slot))

    print("[8] 配置项与状态文案")
    check("默认上限是 2", main.Settings().max_concurrent_submissions == 2,
          str(main.Settings().max_concurrent_submissions))
    check("默认排队提示间隔是 30 秒", main.Settings().queue_notice_seconds == 30.0)
    manager, settings, gate = make_gated(tmp_root / "f", limit=3)
    text = await manager.describe_status()
    check("状态里有「正在渲染」", "正在渲染：0 篇" in text, text)
    check("状态里有「渲染排队」", "渲染排队：0 篇" in text, text)
    check("状态里带上限", "上限 3 篇" in text, text)

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for name in FAILS:
            print("  -", name)
        raise SystemExit(1)
    print("并发闸门自检全部通过")


if __name__ == "__main__":
    asyncio.run(main_async())
