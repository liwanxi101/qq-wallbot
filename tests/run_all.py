"""把 tests/ 里的自检脚本全部跑在 src/main.py 上，一条命令看到全部结果。

做法：先把 src/main.py 以模块名 main 装进 sys.modules，再 runpy 执行各测试脚本，
它们里面的 `import main` 就会拿到现役那一份（而不是 legacy/ 里的老版本）。

跑法：python tests/run_all.py [脚本名…]
不给参数就跑下面 DEFAULT_SUITES 里的全部。
"""

from __future__ import annotations

import importlib.util
import runpy
import sys
from pathlib import Path

STUBS = Path(__file__).resolve().parent
ROOT = STUBS.parent
TARGET = ROOT / "src" / "main.py"

DEFAULT_SUITES = [
    "smoke.py",
    "purge_check.py",
    "concurrency_check.py",
    "layout_check.py",
    "feature29_check.py",
    "letter_check.py",
    "review_rules_check.py",
    "adapter_check.py",
    "neronet_auth_check.py",
    "friend_check.py",
    "nickname_check.py",
]


def load_target() -> None:
    sys.path.insert(0, str(STUBS))
    spec = importlib.util.spec_from_file_location("main", TARGET)
    if spec is None or spec.loader is None:
        raise SystemExit(f"加载失败：{TARGET}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["main"] = module
    spec.loader.exec_module(module)


def main() -> None:
    load_target()
    suites = sys.argv[1:] or DEFAULT_SUITES
    failed: list[str] = []
    for name in suites:
        path = STUBS / name
        print(f"\n===== {name}（跑 src/main.py）=====")
        try:
            runpy.run_path(str(path), run_name="__main__")
        except SystemExit as exc:
            if exc.code:
                failed.append(name)
        except Exception:
            import traceback

            traceback.print_exc()
            failed.append(name)
    print()
    if failed:
        print(f"有 {len(failed)} 个脚本没过：{failed}")
        raise SystemExit(1)
    print("src/main.py 全部自检通过")


if __name__ == "__main__":
    main()
