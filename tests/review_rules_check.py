"""本轮改动的自检：审核提示词新规则、匿名关键词、危机关键词误报。

跑法：python tests/review_rules_check.py（只用假对象，不联网）
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "tests"))   # 假的 fastapi/httpx/openai…，不联网
sys.path.insert(0, str(_ROOT / "src"))  # 测的是 SnowCat 那份，不是根目录的旧版

import main  # noqa: E402

if Path(main.__file__).resolve().parent != (_ROOT / "src").resolve():
    raise SystemExit(f"导入错了文件：{main.__file__}")

FAILS: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name} {detail}")


def notice_for(category: str, privacy_flag: str = "none") -> str:
    result = main.ModerationResult(
        approved=False,
        risk_level="high",
        reason="测试",
        category=category,
        privacy_flag=privacy_flag,
    )
    return main.format_rejection_notice(result, main.Settings())


def main_check() -> None:
    settings = main.Settings()
    keywords = settings.crisis_keywords

    print("[1] 危机关键词：惦记 ≠ 想不开")
    check("「想死你了」不触发关怀", main.crisis_keyword_hit("我想死你了", keywords) == "",
          main.crisis_keyword_hit("我想死你了", keywords))
    check("「好想死你们了」不触发", main.crisis_keyword_hit("真的好想死你们了", keywords) == "")
    check("「想死我了」不触发", main.crisis_keyword_hit("你这么久不联系，想死我了", keywords) == "")
    check("「我想死了」仍然触发", main.crisis_keyword_hit("我想死了", keywords) != "")
    check("「想死。」仍然触发", main.crisis_keyword_hit("想死。", keywords) != "")
    check("「不想活了」仍然触发", main.crisis_keyword_hit("我今天真的不想活了", keywords) != "")
    check("「想自杀」仍然触发", main.crisis_keyword_hit("想自杀", keywords) != "")
    check("正常内容不触发", main.crisis_keyword_hit("今天食堂排队好长", keywords) == "")

    print("[2] 骂人的「去死」不算危机（需要自己把「去死」加进关键词时才生效）")
    custom = ("去死",)
    check("「你去死吧」不触发", main.crisis_keyword_hit("你去死吧", custom) == "")
    check("「他该去死」不触发", main.crisis_keyword_hit("他该去死", custom) == "")
    check("「我今晚就去死」仍然触发", main.crisis_keyword_hit("我今晚就去死", custom) != "")

    print("[3] 匿名关键词去掉单字「匿」")
    check("默认表里没有「匿」", "匿" not in settings.anonymous_keywords, str(settings.anonymous_keywords))
    check("「匿了」仍然算匿名", main.wants_anonymous("匿了，别问我是谁", settings.anonymous_keywords))
    check("「匿名」仍然算匿名", main.wants_anonymous("匿名投稿", settings.anonymous_keywords))
    check("「藏匿」不算匿名", not main.wants_anonymous("把东西藏匿起来", settings.anonymous_keywords))
    check("「匿迹」不算匿名", not main.wants_anonymous("他从此匿迹了", settings.anonymous_keywords))

    print("[4] 新规则确实写进了审核提示词")
    prompt = main._MODERATION_SYSTEM_PROMPT
    check("有第 ⑮ 条（霸凌/挂人/人肉）", "⑮" in prompt and "人肉" in prompt and "挂人" in prompt)
    check("有第 ⑯ 条（性暗示/约见陌生人/离家出走）",
          "⑯" in prompt and "性暗示" in prompt and "离家出走" in prompt)
    check("有第 ⑰ 条（自伤方法/鼓励）", "⑰" in prompt and "selfharm" in prompt)
    check("有第 ⑱ 条（诈骗/赌博/烟酒毒品）",
          "⑱" in prompt and "赌博" in prompt and "电子烟" in prompt)
    check("有第 ⑲ 条（商业广告）", "⑲" in prompt and "商业广告" in prompt)
    check("广告与「找人玩游戏」划清界限",
          "组队开黑" in prompt and "不是广告" in prompt and "求队友" in prompt)
    check("category 枚举含新类目",
          all(tag in prompt for tag in ("bully", "sexual", "runaway", "selfharm", "ad")))

    print("[5] 拒绝文案覆盖新类目")
    for category, keyword in (
        ("bully", "霸凌"),
        ("sexual", "性暗示"),
        ("runaway", "离家出走"),
        ("selfharm", "自伤"),
        ("ad", "广告"),
        ("illegal_trade", "赌博"),
    ):
        text = notice_for(category)
        check(f"{category} 有对应人话（含「{keyword}」）", keyword in text, text.splitlines()[0])
        check(f"{category} 提示「改一改可以再发」", "改一改可以再发" in text)
    check("未知类目仍回落到默认文案", "没通过审核" in notice_for("不存在这类"))

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for name in FAILS:
            print("  -", name)
        raise SystemExit(1)
    print("审核规则自检全部通过")


if __name__ == "__main__":
    main_check()
