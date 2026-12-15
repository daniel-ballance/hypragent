"""Extract literal dependencies from TypeScript syntax without executing a project."""

from __future__ import annotations

import re
from collections.abc import Iterator

from tree_sitter import Language, Node, Parser
from tree_sitter_typescript import language_tsx, language_typescript

_TS = Language(language_typescript())
_TSX = Language(language_tsx())
_SCRIPT = re.compile(r"<!--.*?-->|<script\b[^>]*>(.*?)</script\s*>", re.S | re.I)
_FUNCTIONS = {
    "arrow_function",
    "function_declaration",
    "function_expression",
    "generator_function",
    "generator_function_declaration",
    "method_definition",
}


def _nodes(root: Node) -> Iterator[Node]:
    stack = [root]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def _named_require(node: Node | None) -> bool:
    return node is not None and node.text == b"require"


def _binding(node: Node) -> bool:
    """Recognize direct local value bindings."""
    if node.type in {
        "function_declaration",
        "variable_declarator",
        "class_declaration",
    }:
        return _named_require(node.child_by_field_name("name"))
    if node.type == "import_specifier":
        return _named_require(
            node.child_by_field_name("alias") or node.child_by_field_name("name")
        )
    if node.type in {"import_clause", "namespace_import", "import_require_clause"}:
        return any(_named_require(c) for c in node.named_children)
    return False


def _shadowed_scopes(root: Node) -> set[int]:
    scopes = set()
    for node in _nodes(root):
        if node.type in _FUNCTIONS or node.type == "catch_clause":
            params = node.child_by_field_name("parameters")
            if _named_require(node.child_by_field_name("parameter")) or (
                params is not None
                and any(
                    _named_require(p.child_by_field_name("pattern"))
                    for p in params.named_children
                )
            ):
                scopes.add(node.id)
        if _binding(node):
            scope = node.parent
            while scope is not None and scope.type not in {
                "program",
                "statement_block",
            }:
                scope = scope.parent
            if scope is not None:
                scopes.add(scope.id)
    return scopes


def _shadowed(call: Node, scopes: set[int]) -> bool:
    parent = call.parent
    while parent is not None:
        if parent.id in scopes:
            return True
        parent = parent.parent
    return False


def _source(node: Node, scopes: set[int]) -> Node | None:
    if node.type in {"import_statement", "export_statement", "import_require_clause"}:
        return node.child_by_field_name("source")
    if node.type != "call_expression":
        return None
    function = node.child_by_field_name("function")
    args = node.child_by_field_name("arguments")
    if function is None or args is None or args.type != "arguments":
        return None
    if function.type != "import" and not (
        function.type == "identifier"
        and _named_require(function)
        and not _shadowed(node, scopes)
    ):
        return None
    return next((c for c in args.named_children if c.type != "comment"), None)


def _scripts(path: str, text: str) -> Iterator[tuple[int, str]]:
    if not path.endswith(".svelte"):
        yield 0, text
        return
    for match in _SCRIPT.finditer(text):
        if isinstance(match[1], str):
            yield text.count("\n", 0, match.start(1)), match[1]


def literal_imports(path: str, text: str) -> Iterator[tuple[int, str]]:
    """Yield source lines and literal module names in document order."""
    parser = Parser(_TSX if path.endswith(".tsx") else _TS)
    for offset, script in _scripts(path, text):
        root = parser.parse(script.encode()).root_node
        scopes = _shadowed_scopes(root) if "require" in script else set()
        for node in _nodes(root):
            source = _source(node, scopes)
            if source is None or source.type not in {"string", "template_string"}:
                continue
            if source.has_error or any(
                c.type == "template_substitution" for c in source.named_children
            ):
                continue
            raw = source.text
            if raw is not None:
                yield node.start_point.row + offset + 1, raw[1:-1].decode()
