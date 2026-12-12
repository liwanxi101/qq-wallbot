"""静态自检：找出 self._xxx 里「赋值了但从没定义」或「用了但没赋值」的私有属性。"""

from __future__ import annotations

import ast
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
tree = ast.parse(path.read_text(encoding="utf-8"))

assigned: set[str] = set()
loaded: set[str] = set()
class_attrs: set[str] = set()


class Visitor(ast.NodeVisitor):
    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                class_attrs.add(item.target.id)
            if isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        class_attrs.add(target.id)
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                class_attrs.add(item.name)
                if item.name.startswith("__"):
                    class_attrs.add(item.name)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.value, ast.Name) and node.value.id == "self":
            if isinstance(node.ctx, ast.Store):
                assigned.add(node.attr)
            else:
                loaded.add(node.attr)
        self.generic_visit(node)


Visitor().visit(tree)
print("赋值过的私有属性：", sorted(n for n in assigned if n.startswith("_")))
print()
print("使用了但没有赋值/定义的：", sorted(loaded - assigned - class_attrs))
