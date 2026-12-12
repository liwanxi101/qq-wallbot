"""核对 _CRISIS_COMFORT_LETTER 与用户原文是否逐字一致。

这里刻意把原文按「一行一个字符串」抄写，任何空格、标点差异都会对不上。
"""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import main  # noqa: E402

EXPECTED_LINES = [
    "晚上好，亦或者是早上好。",
    "愿你平安喜乐，前程似锦",
    "我不是AI，我是你的学长（真的）。我想和你说一件事：死亡不是解脱，真的不是。今天的悲伤是确定的，"
    "但未来的人生是未知的，你的路还很长，所以，如果有的话，把带着的那把小刀放在抽屉里吧，把窗户关上吧，"
    "把眼泪擦干吧，走下去吧，为了那些无可替代的人们，为了那个无可替代的你自己。如果你现在在楼顶，"
    "那就往远处看看吧，往湖的方向看，夕阳的时候很美的，如果你在家里，那就看看外面的山吧，"
    "下雨的时候很有说法的。把那个真正的自己找出来吧，你不用扮演任何形象，做自己就好，活下去吧，活在自由里。",
    " 活下去吧，答应我，好吗？不为了什么人，不为了什么理想信念，只为了自己，活下去吧。"
    "这段胡乱拼凑的词句如果伤到你了，我很抱歉，但如果哪天你找不到存在的意义，"
    "我希望这段文字和我能够被你记起。",
    "好了，时间不早了，你该回家了，不回家也可以，时间会流逝，太阳会落下，但别担心，无论如何，"
    "在未来，太阳总会照常升起",
]
EXPECTED = "\n".join(EXPECTED_LINES)

actual = main._CRISIS_COMFORT_LETTER
ok = actual == EXPECTED
print("逐字一致：", ok)
print("行数：", len(actual.splitlines()), "字符数：", len(actual))
if not ok:
    for index, (a, b) in enumerate(zip(actual.splitlines(), EXPECTED_LINES), start=1):
        if a != b:
            print(f"第 {index} 行不一致：\n  实际={a!r}\n  期望={b!r}")
    sys.exit(1)
