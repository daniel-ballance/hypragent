"""Find direct Python writes to imported objects without executing the project."""

from __future__ import annotations

import ast
from dataclasses import dataclass

_BUILTINS = {"object", "setattr", "delattr"}
_SETTERS = {"setattr", "delattr", "object.__setattr__", "object.__delattr__"}


@dataclass(frozen=True)
class Patch:
    line: int
    operation: str
    imported: bool


class _Writes:
    """Follow simple name bindings in source order. Calls create local values."""

    def __init__(self) -> None:
        self.bindings = {name: f"builtins.{name}" for name in _BUILTINS}
        self.patches: list[Patch] = []

    def _resolve(self, expr: ast.expr | None) -> str | None:
        if isinstance(expr, ast.Name):
            return self.bindings.get(expr.id)
        if (
            isinstance(expr, ast.Attribute)
            and (base := self._resolve(expr.value)) is not None
        ):
            return f"{base}.{expr.attr}"
        return None

    def _import(self, node: ast.Import) -> None:
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            self.bindings[name] = alias.name if alias.asname is not None else name

    def _from_import(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.bindings[alias.asname or alias.name] = (
                f"{node.module if node.module is not None else ''}.{alias.name}"
            )

    def _name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bindings.pop(node.id, None)

    def _assign(self, target: ast.expr, origin: str | None) -> None:
        self.visit(target)
        if isinstance(target, ast.Name) and origin is not None:
            self.bindings[target.id] = origin

    def _assignment(self, node: ast.Assign) -> None:
        self.visit(node.value)
        origin = self._resolve(node.value)
        for target in node.targets:
            self._assign(target, origin)

    def _annotated(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)
            self._assign(node.target, self._resolve(node.value))

    def _attribute(self, node: ast.Attribute) -> None:
        if (
            isinstance(node.ctx, (ast.Store, ast.Del))
            and self._resolve(node.value) is not None
        ):
            self.patches.append(Patch(node.lineno, ast.unparse(node), True))

    def _call(self, node: ast.Call) -> None:
        operation = self._resolve(node.func)
        if operation is None:
            return
        operation = operation.removeprefix("builtins.")
        if operation in _SETTERS and node.args:
            imported = self._resolve(node.args[0]) is not None
            if imported or operation.startswith("object."):
                self.patches.append(Patch(node.lineno, operation, imported))

    def _scope(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda
    ) -> None:
        if not isinstance(node, ast.Lambda):
            self.bindings.pop(node.name, None)
        outer = self.bindings
        self.bindings = outer.copy()
        if not isinstance(node, ast.ClassDef):
            for arg in ast.iter_child_nodes(node.args):
                if isinstance(arg, ast.arg):
                    self.bindings.pop(arg.arg, None)
        self._children(node)
        self.bindings = outer

    def _children(self, node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            self.visit(child)

    def visit(self, node: ast.AST) -> None:
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            self._scope(node)
        elif isinstance(node, ast.Import):
            self._import(node)
        elif isinstance(node, ast.ImportFrom):
            self._from_import(node)
        elif isinstance(node, ast.Name):
            self._name(node)
        elif isinstance(node, ast.Assign):
            self._assignment(node)
        elif isinstance(node, ast.AnnAssign):
            self._annotated(node)
        else:
            if isinstance(node, ast.Attribute):
                self._attribute(node)
            elif isinstance(node, ast.Call):
                self._call(node)
            self._children(node)


def find_patches(text: str) -> list[Patch]:
    """Detect direct assignments, deletes and calls to known attribute setters."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []  # The syntax check owns invalid files.
    visitor = _Writes()
    visitor.visit(tree)
    return visitor.patches
