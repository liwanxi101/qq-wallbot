"""静态自检：找出「被引用但在模块里从未定义」的全局名（拼错函数名/变量名时最有用）。"""

from __future__ import annotations

import builtins
import pathlib
import symtable
import sys

path = pathlib.Path(sys.argv[1])
source = path.read_text(encoding="utf-8")
table = symtable.symtable(source, str(path), "exec")

defined = {sym.get_name() for sym in table.get_symbols()}
builtin_names = set(dir(builtins))
missing: dict[str, set[str]] = {}


def walk(tbl: symtable.SymbolTable, chain: tuple[str, ...]) -> None:
    for sym in tbl.get_symbols():
        name = sym.get_name()
        if sym.is_global() and sym.is_referenced():
            if name not in defined and name not in builtin_names:
                missing.setdefault(name, set()).add(".".join(chain) or "<module>")
    for child in tbl.get_children():
        walk(child, chain + (child.get_name(),))


walk(table, ())
if missing:
    print("可能未定义的全局名：")
    for name, where in sorted(missing.items()):
        print(f"  {name}  ← {', '.join(sorted(where))[:120]}")
else:
    print("没有发现未定义的全局引用")
