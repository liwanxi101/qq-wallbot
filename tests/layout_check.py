"""版式自检：用「会记账的假 PIL」把 _compose_screenshot 跑一遍，验证几何关系。

真实 Pillow 的目视验收在 _render/ 里另有一套；这里只验证**数字**：
气泡宽度是否是整图的 3/5、内边距/字号、两行昵称块没有白底、页脚位置、
以及「背景铺不下就换纯白」的分支。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import main  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"  ok  {name}")
    else:
        FAILS.append(name)
        print(f" FAIL {name}  {detail}")


class FakeMask:
    def getbbox(self):
        return (0, 0, 4, 4)


class FakeFont:
    def __init__(self, size: int) -> None:
        self.size = int(size)

    def getlength(self, text: str) -> float:
        total = 0.0
        for char in text:
            total += self.size * (0.55 if char.isascii() else 1.0)
        return total

    def getmask(self, char: str) -> FakeMask:
        return FakeMask()


class FakeImage:
    def __init__(self, width: int = 10, height: int = 10) -> None:
        self.width = int(width)
        self.height = int(height)
        self.size = (self.width, self.height)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def convert(self, *args, **kwargs):
        return self

    def resize(self, size, *args, **kwargs):
        return FakeImage(size[0], size[1])

    def crop(self, box):
        return FakeImage(box[2] - box[0], box[3] - box[1])

    def getbbox(self):
        return (0, 0, self.width, self.height)

    def getchannel(self, _name):
        return self

    def getextrema(self):
        return (255, 255)

    def putalpha(self, *args, **kwargs):
        return None

    def draft(self, *args, **kwargs):
        return None

    def save(self, *args, **kwargs):
        return None


class RecordingCanvas(FakeImage):
    def __init__(self, width: int, height: int, color=None) -> None:
        super().__init__(width, height)
        self.color = color
        self.pastes: list[tuple[tuple[int, int], tuple[int, int]]] = []
        self.rects: list[tuple[tuple[float, float, float, float], dict]] = []
        self.texts: list[tuple[tuple[float, float], str, dict]] = []

    def paste(self, image, box, mask=None):
        self.pastes.append(((int(box[0]), int(box[1])), (image.width, image.height)))

    def save(self, *args, **kwargs):
        return None


class RecordingDraw:
    def __init__(self, canvas: RecordingCanvas) -> None:
        self.canvas = canvas

    def text(self, xy, text, **kwargs):
        self.canvas.texts.append((xy, text, kwargs))

    def rounded_rectangle(self, xy, **kwargs):
        self.canvas.rects.append((xy, kwargs))


def install_fakes(*, with_background: bool = True) -> None:
    main._load_font = lambda size: FakeFont(size)  # type: ignore[assignment]
    main._load_emoji_font = lambda size: None  # type: ignore[assignment]
    main._reject_oversized_image = lambda raw, max_pixels, *, source: None  # type: ignore[assignment]
    main._load_image = lambda data, **kw: FakeImage(kw["max_width"], 120)  # type: ignore[assignment]
    main._circle_avatar = lambda image, size: FakeImage(size, size)  # type: ignore[assignment]
    main._placeholder_avatar = lambda nickname, size, font, emoji_font=None: FakeImage(size, size)  # type: ignore[assignment]
    main.load_admin_badge = lambda data, *, height=main.ADMIN_BADGE_HEIGHT: (  # type: ignore[assignment]
        FakeImage(int(height * 2.4), height) if data else None
    )
    # 背景：按 4:3 返回（720 -> 540）；正文更高时 main 自己会传 None 逻辑外的判断，
    # 这里直接模拟 main.load_chat_background 已经做完「放不下就 None」的决策。
    main.load_chat_background = lambda settings, w, h: (  # type: ignore[assignment]
        FakeImage(w, round(w * 3 / 4)) if (with_background and h <= round(w * 3 / 4)) else None
    )
    main.Image = type(  # type: ignore[assignment]
        "FakeImageModule",
        (),
        {
            "new": staticmethod(
                lambda mode, size, color=None: RecordingCanvas(size[0], size[1], color)
            ),
            "open": staticmethod(lambda *a, **k: FakeImage(64, 64)),
            "LANCZOS": 1,
            "Image": FakeImage,
        },
    )
    main.ImageDraw = type(  # type: ignore[assignment]
        "FakeImageDrawModule",
        (),
        {"Draw": staticmethod(lambda canvas: RecordingDraw(canvas))},
    )


def compose_and_capture(
    *, width: int = 720, texts: list[str], anonymous: bool = False, with_background: bool = True
) -> RecordingCanvas:
    install_fakes(with_background=with_background)
    settings = main.Settings(screenshot_width=width, data_dir=".")
    session = main.SubmissionSession(user_id=246813579, nickname="五班刘小僖")
    session.messages = [main.CollectedMessage(kind="text", text=text) for text in texts]
    captured: dict[str, RecordingCanvas] = {}
    real_new = main.Image.new

    def capture(mode, size, color=None):
        canvas = real_new(mode, size, color)
        captured["canvas"] = canvas
        return canvas

    main.Image.new = staticmethod(capture)
    try:
        main._compose_screenshot(
            session,
            anonymous=anonymous,
            settings=settings,
            avatar_bytes=b"avatar",
            image_bytes={},
            target=Path("out.png"),
            submission_code="Q7M2K",
            display_time="投稿时间 2026-10-30 21:30:00",
            badge_bytes=b"badge",
        )
    finally:
        main.Image.new = real_new
    return captured["canvas"]


def main_run() -> None:
    print("[1] 气泡宽度 = 3/5，字号/内边距更小，高度随文字伸缩")
    short = compose_and_capture(texts=["短"])
    long = compose_and_capture(texts=["很长的一段话" * 60])
    bubble_w = round(720 * 0.6)
    short_bubbles = [r for r, kw in short.rects if kw.get("fill") == (255, 255, 255)]
    check("只有一个气泡", len(short_bubbles) == 1, str(short_bubbles))
    check(
        "气泡宽度 = 3/5 画布宽",
        abs((short_bubbles[0][2] - short_bubbles[0][0]) - bubble_w) <= 1,
        f"{short_bubbles[0]} vs {bubble_w}",
    )
    check("气泡圆角 = 10", all(kw.get("radius") == 10 for _r, kw in short.rects), str(short.rects))
    check("长文画布宽度不变", long.width == 720, str(long.width))
    check(
        "正文 x = 左留白 24 + 内边距 10",
        any(abs(x - 34) < 0.5 for (x, _y), _t, _k in short.texts),
        str(short.texts[:3]),
    )
    check("正文字号 18", all(kw.get("font").size == 18 for _xy, t, kw in short.texts if t == "短"), "font")
    check("用背景时画布 = 4:3（720x540）", (short.width, short.height) == (720, 540), str(short.size))
    check("长文改用纯白、高度随内容", long.height > 540 and long.width == 720, str(long.size))

    print("[2] 头像 + 两行文字（昵称/徽标 / QQ），都没有白底")
    canvas = compose_and_capture(texts=["一句话"])
    avatars = [p for p in canvas.pastes if p[1] == (54, 54)]
    check("头像 54x54 贴在 (24,24)", bool(avatars) and avatars[0][0] == (24, 24), str(avatars))
    check("只有气泡的圆角矩形（没有名字底牌）", len(canvas.rects) == 1, str(canvas.rects))
    names = [((x, y), t) for (x, y), t, _k in canvas.texts if t == "五班刘小僖"]
    qqs = [((x, y), t) for (x, y), t, _k in canvas.texts if t.startswith("QQ 246813579")]
    check("上行有昵称且紧贴头像右侧", bool(names) and names[0][0][0] == 24 + 54 + 12, str(names))
    check("下行有 QQ 号", bool(qqs), str(canvas.texts))
    if names and qqs:
        check("昵称在 QQ 上面一行", qqs[0][0][1] > names[0][0][1], f"{names[0][0]} / {qqs[0][0]}")
        check("两行文字间距 = 名字行高 30", qqs[0][0][1] - names[0][0][1] == 30, str(qqs[0][0]))
    badges = [p for p in canvas.pastes if p[1][1] == main.ADMIN_BADGE_HEIGHT]
    check("徽标画在昵称右边", bool(badges) and badges[0][0][0] > 24 + 54 + 12 + 10, str(badges))
    check(
        "徽标垂直对齐名字行",
        bool(badges) and abs(badges[0][0][1] - (names[0][0][1] + (30 - main.ADMIN_BADGE_HEIGHT) // 2)) <= 1,
        str(badges),
    )

    print("[3] 页脚：无黑底，直接写在画面下部")
    footer = [(xy, t, kw) for xy, t, kw in canvas.texts if "编号" in t]
    check("页脚文字存在", len(footer) == 1, str(footer))
    if footer:
        (x, y), _text, kw = footer[0]
        check("页脚贴左下", x == 24 and y > canvas.height - 45, f"{x},{y} / {canvas.height}")
        check(
            "页脚没有深色底条",
            not [r for r, kw2 in canvas.rects if kw2.get("fill") == (30, 34, 46)],
            "still there",
        )
        check("页脚字号 16", kw.get("font").size == 16, str(kw.get("font")))

    print("[4] 背景铺不下时整页纯白")
    white = compose_and_capture(texts=["短"], with_background=False)
    check("画布底色 = 纯白", white.color == (255, 255, 255), str(white.color))
    check("纯白底上也没有名字底牌", len(white.rects) == 1, str(white.rects))

    print("[5] 匿名：没有头像 / QQ，只有「匿名投稿」+ 徽标")
    anon = compose_and_capture(texts=["匿名说一句"], anonymous=True)
    check("无头像", not [p for p in anon.pastes if p[1] == (54, 54)], str(anon.pastes))
    check("无 QQ 号", all("246813579" not in t for _xy, t, _k in anon.texts), str(anon.texts))
    check("有「匿名投稿」", any(t == "匿名投稿" for _xy, t, _k in anon.texts), str(anon.texts))
    check(
        "有「投稿人已隐藏」", any("投稿人已隐藏" in t for _xy, t, _k in anon.texts), str(anon.texts)
    )
    check("匿名也有徽标", any(p[1][1] == main.ADMIN_BADGE_HEIGHT for p in anon.pastes), str(anon.pastes))

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{FAILS}")
        raise SystemExit(1)
    print("版式自检全部通过")


if __name__ == "__main__":
    main_run()
