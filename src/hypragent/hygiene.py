"""Stage 1 architectural hygiene, size/complexity caps, and downward-only ratchets."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import atomic_write_text, format_json, read_json_object

_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        "target",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".rumdl_cache",
        ".vite",
    }
)
_TS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]"""
)
_TS_RAW_SCRAPE_RE = re.compile(
    r"""(?:\?raw['"]|import\.meta\.glob\([^)]*raw|readFileSync\([^)]*src/)"""
)
_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)


class RatchetState(BaseModel):
    """Downward-only legacy debt ceilings stored in `.hypragent/ratchet.json`."""

    file_loc: dict[str, int] = Field(default_factory=dict)
    function_loc: dict[str, int] = Field(default_factory=dict)
    nesting: dict[str, int] = Field(default_factory=dict)
    private_imports: int = 0


def _load_ratchet(project_root: Path, config: HypragentConfig) -> RatchetState:
    path = project_root / config.ratchet_file
    if not path.is_file():
        return RatchetState()
    return RatchetState.model_validate(read_json_object(path))


def _iter_files(base: Path, suffixes: tuple[str, ...]) -> list[Path]:
    if not base.is_dir():
        return []
    return [
        path
        for path in sorted(base.rglob("*"))
        if not any(part in _IGNORED_DIRS for part in path.parts)
        and path.is_file()
        and path.suffix in suffixes
    ]


def _is_test_file(rel_path: str) -> bool:
    posix = Path(rel_path).as_posix()
    name = Path(rel_path).name
    return (
        posix.startswith("tests/")
        or "/tests/" in posix
        or name.startswith("test_")
        or name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
    )


def _max_nesting(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        next_depth = depth + 1 if isinstance(child, _NESTING_NODES) else depth
        best = max(best, _max_nesting(child, next_depth))
    return best


def _is_private_symbol(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _check_python_function(
    rel_path: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    config: HypragentConfig,
    ratchet: RatchetState,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
) -> None:
    func_key = f"{rel_path}:{node.name}"
    end = node.end_lineno or node.lineno
    func_loc = end - node.lineno + 1
    loc_limit = max(config.caps.function_loc, ratchet.function_loc.get(func_key, 0))
    if func_loc > config.caps.function_loc:
        observed.function_loc[func_key] = func_loc
    if func_loc > loc_limit:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:function-loc",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function `{node.name}` is {func_loc} lines (limit {loc_limit})."
                ),
            )
        )

    depth = _max_nesting(node)
    nest_limit = max(config.caps.nesting, ratchet.nesting.get(func_key, 0))
    if depth > config.caps.nesting:
        observed.nesting[func_key] = depth
    if depth > nest_limit:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:nesting",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function `{node.name}` nesting depth is {depth} "
                    f"(limit {nest_limit})."
                ),
            )
        )


def _check_python_import_node(
    rel_path: str,
    node: ast.Import | ast.ImportFrom,
    is_test: bool,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
) -> None:
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if not is_test:
            observed.private_imports += sum(
                1
                for alias in node.names
                if alias.name != "_" and _is_private_symbol(alias.name)
            )
        elif config.boundaries.forbid_cross_test_imports and module.startswith(
            ("test_", "tests.test_")
        ):
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:cross-test-import",
                    path=rel_path,
                    line=node.lineno,
                    message=f"Cross-test import `{module}` is forbidden.",
                )
            )
        _check_forbidden_import(rel_path, node.lineno, module, config, diagnostics)
        return

    for alias in node.names:
        if (
            is_test
            and config.boundaries.forbid_cross_test_imports
            and alias.name.startswith(("test_", "tests.test_"))
        ):
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:cross-test-import",
                    path=rel_path,
                    line=node.lineno,
                    message=f"Cross-test import `{alias.name}` is forbidden.",
                )
            )
        _check_forbidden_import(rel_path, node.lineno, alias.name, config, diagnostics)


def _check_python_ast(
    rel_path: str,
    text: str,
    is_test: bool,
    config: HypragentConfig,
    ratchet: RatchetState,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
) -> None:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:syntax",
                path=rel_path,
                line=exc.lineno,
                message=f"Python syntax error: {exc.msg}",
            )
        )
        return

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_test:
            _check_python_function(
                rel_path, node, config, ratchet, diagnostics, observed
            )
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            _check_python_import_node(
                rel_path, node, is_test, config, diagnostics, observed
            )


def _check_forbidden_import(
    rel_path: str,
    lineno: int,
    target_mod: str,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> None:
    if not target_mod:
        return
    posix_path = Path(rel_path).as_posix()
    for rule in config.boundaries.forbid_imports:
        if not (posix_path.startswith(rule.source) or f"/{rule.source}" in posix_path):
            continue
        diagnostics.extend(
            Diagnostic(
                rule="hygiene:forbid-import",
                path=rel_path,
                line=lineno,
                message=(
                    f"`{rel_path}` must not import `{target_mod}` "
                    f"(forbidden by boundary `{rule.source}` -> `{banned}`)."
                ),
            )
            for banned in rule.forbid
            if target_mod == banned or target_mod.startswith(f"{banned}.")
        )


def _check_ts_file(
    rel_path: str,
    text: str,
    is_test: bool,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> None:
    for idx, line in enumerate(text.splitlines(), start=1):
        if (
            is_test
            and config.boundaries.forbid_source_scraping
            and _TS_RAW_SCRAPE_RE.search(line)
        ):
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:source-scraping",
                    path=rel_path,
                    line=idx,
                    message="Tests must not scrape `src/` via raw imports or reads.",
                )
            )
        for match in _TS_IMPORT_RE.finditer(line):
            spec = match.group(1)
            if (
                is_test
                and config.boundaries.forbid_cross_test_imports
                and (".test" in spec or ".spec" in spec)
            ):
                diagnostics.append(
                    Diagnostic(
                        rule="hygiene:cross-test-import",
                        path=rel_path,
                        line=idx,
                        message=f"Cross-test import `{spec}` is forbidden.",
                    )
                )
            _check_forbidden_import(rel_path, idx, spec, config, diagnostics)


def _collect_target_files(root: Path, config: HypragentConfig) -> list[Path]:
    scan_dirs: list[Path] = []
    if "python" in config.stacks:
        scan_dirs.extend([root / "src", root / "tests"])
    if has_typescript_stack(config.stacks):
        ts_base = root if config.web_dir == "." else root / config.web_dir
        scan_dirs.append(ts_base / "src")

    seen: set[Path] = set()
    files: list[Path] = []
    for directory in scan_dirs:
        for path in _iter_files(directory, (".py", ".ts", ".tsx", ".svelte")):
            if path not in seen:
                seen.add(path)
                files.append(path)
    return files


def _file_loc_cap(path: Path, is_test: bool, config: HypragentConfig) -> int:
    if is_test:
        return config.caps.test_file_loc
    if path.suffix == ".svelte":
        return config.caps.svelte_file_loc
    return config.caps.file_loc


def _write_downward_ratchet(
    project_root: Path,
    config: HypragentConfig,
    prior: RatchetState,
    observed: RatchetState,
) -> None:
    updated = RatchetState(
        file_loc={
            k: min(v, prior.file_loc[k]) if k in prior.file_loc else v
            for k, v in sorted(observed.file_loc.items())
        },
        function_loc={
            k: min(v, prior.function_loc[k]) if k in prior.function_loc else v
            for k, v in sorted(observed.function_loc.items())
        },
        nesting={
            k: min(v, prior.nesting[k]) if k in prior.nesting else v
            for k, v in sorted(observed.nesting.items())
        },
        private_imports=(
            min(observed.private_imports, prior.private_imports)
            if prior.private_imports > 0
            else observed.private_imports
        ),
    )
    target = project_root / config.ratchet_file
    if (
        not updated.file_loc
        and not updated.function_loc
        and not updated.nesting
        and updated.private_imports == 0
    ):
        target.unlink(missing_ok=True)
        return
    atomic_write_text(target, format_json(updated.model_dump()))


def check_hygiene(
    project_root: Path,
    config: HypragentConfig,
    *,
    update_ratchet: bool = False,
) -> CheckReport:
    """Run Stage 1 hygiene checks (LOC, complexity, boundaries, test signal)."""
    root = project_root.resolve()
    ratchet = _load_ratchet(root, config)
    observed = RatchetState()
    diagnostics: list[Diagnostic] = []
    files = _collect_target_files(root, config)

    for path in files:
        rel_path = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        loc = len(text.splitlines())
        is_test = _is_test_file(rel_path)

        base_cap = _file_loc_cap(path, is_test, config)
        limit = max(base_cap, ratchet.file_loc.get(rel_path, 0))
        if loc > base_cap:
            observed.file_loc[rel_path] = loc
        if loc > limit:
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:file-loc",
                    path=rel_path,
                    message=f"File has {loc} lines (limit {limit}).",
                )
            )

        if path.suffix == ".py":
            _check_python_ast(
                rel_path, text, is_test, config, ratchet, diagnostics, observed
            )
        else:
            _check_ts_file(rel_path, text, is_test, config, diagnostics)

    private_limit = max(config.caps.private_imports, ratchet.private_imports)
    if observed.private_imports > private_limit:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:private-imports",
                message=(
                    f"Found {observed.private_imports} cross-module private import(s) "
                    f"(limit {private_limit})."
                ),
            )
        )

    if update_ratchet and not diagnostics:
        _write_downward_ratchet(root, config, ratchet, observed)

    return CheckReport(
        check="hygiene",
        stage=1,
        ok=not diagnostics,
        diagnostics=diagnostics,
        summary=f"Checked {len(files)} source/test file(s).",
    )
