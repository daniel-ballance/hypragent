"""Resolve import statements and enforce project-relative layer boundaries."""

import ast
import re
from pathlib import Path

from hypragent.config import HypragentConfig
from hypragent.diagnostics import Diagnostic

# Consume comments and string literals before looking for import declarations.
_TS_IMPORT = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`"""
    r"""|\b(?:import|export)\s*(?:[\w$*,\s{}]+?\bfrom\s*)?"""
    r"""['"](?P<module>[^'"\n]+)['"]"""
)


def _matches(path: str, source: str) -> bool:
    return source == "." or path == source or path.startswith(f"{source}/")


def _check_boundary(
    path: str,
    line: int,
    targets: list[str],
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> None:
    for rule in config.boundaries.forbid_imports:
        if not _matches(path, rule.source) or any(
            _matches(path, excluded) for excluded in rule.exclude
        ):
            continue
        for banned in rule.forbid:
            for target in targets:
                if target == banned or target.startswith((f"{banned}.", f"{banned}/")):
                    diagnostics.append(
                        Diagnostic(
                            rule="hygiene:forbid-import",
                            path=path,
                            line=line,
                            message=(
                                f"`{path}` must not import `{target}` "
                                f"(boundary `{rule.source}` -> `{banned}`)."
                            ),
                        )
                    )
                    break


def _resolve_module(path: str, node: ast.ImportFrom, config: HypragentConfig) -> str:
    if not node.level:
        return node.module or ""
    parent = Path(path).parent
    for root in sorted(config.source_dirs or ["src"], key=len, reverse=True):
        if parent.is_relative_to(root):
            parent = parent.relative_to(root)
            break
    parts = parent.parts[: len(parent.parts) - node.level + 1]
    return (
        ".".join((*parts, node.module)) if node.module is not None else ".".join(parts)
    )


def check_python_import(
    rel_path: str,
    node: ast.Import | ast.ImportFrom,
    is_test: bool,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
    private_sites: list[tuple[str, int, str]],
) -> None:
    """Consider the parent and each imported name, including relative imports."""
    module = (
        _resolve_module(rel_path, node, config)
        if isinstance(node, ast.ImportFrom)
        else ""
    )
    targets = [module] if module else []
    for alias in node.names:
        name = alias.name
        target = f"{module}.{name}" if module else name
        targets.append(target)
        if (
            not is_test
            and isinstance(node, ast.ImportFrom)
            and name.startswith("_")
            and name != "_"
            and not (name.startswith("__") and name.endswith("__"))
        ):
            private_sites.append((rel_path, node.lineno, target))

    if is_test and config.boundaries.forbid_cross_test_imports:
        for target in targets:
            if target.startswith(("test_", "tests.test_")):
                diagnostics.append(
                    Diagnostic(
                        rule="hygiene:cross-test-import",
                        path=rel_path,
                        line=node.lineno,
                        message=f"Cross-test import `{target}` is forbidden.",
                    )
                )
                break
    _check_boundary(rel_path, node.lineno, targets, config, diagnostics)


def check_ts_imports(
    rel_path: str,
    text: str,
    is_test: bool,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> None:
    """Check static TypeScript imports and re-exports, including multiline forms."""
    line = 1
    offset = 0
    for match in _TS_IMPORT.finditer(text):
        spec = match["module"]
        if spec is None:
            continue
        line += text.count("\n", offset, match.start())
        offset = match.start()
        if (
            is_test
            and config.boundaries.forbid_cross_test_imports
            and (".test" in spec or ".spec" in spec)
        ):
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:cross-test-import",
                    path=rel_path,
                    line=line,
                    message=f"Cross-test import `{spec}` is forbidden.",
                )
            )
        _check_boundary(rel_path, line, [spec], config, diagnostics)
