"""Stage 1 architectural hygiene, size/complexity caps, and downward-only ratchets."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.boundaries import check_python_import, check_ts_imports
from hypragent.config import (
    HypragentConfig,
    discover_source_files,
    has_typescript_stack,
    is_test_file,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import atomic_write_text, format_json, read_json_object

_RATCHETABLE_RULES = frozenset(
    {
        "hygiene:file-loc",
        "hygiene:function-loc",
        "hygiene:nesting",
        "hygiene:private-imports",
    }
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
_PYTHON_SCATTERED_CONFIGS: tuple[tuple[str, str], ...] = (
    ("ruff.toml", "`pyproject.toml` (`[tool.ruff]`)"),
    (".ruff.toml", "`pyproject.toml` (`[tool.ruff]`)"),
    (".rumdl.toml", "`pyproject.toml` (`[tool.rumdl]`)"),
    ("rumdl.toml", "`pyproject.toml` (`[tool.rumdl]`)"),
    ("pytest.ini", "`pyproject.toml` (`[tool.pytest.ini_options]`)"),
    (".pytest.ini", "`pyproject.toml` (`[tool.pytest.ini_options]`)"),
    (".flake8", "`pyproject.toml` (`[tool.ruff]`)"),
    ("mypy.ini", "`pyproject.toml` (`[tool.ty]`)"),
    (".mypy.ini", "`pyproject.toml` (`[tool.ty]`)"),
    ("setup.cfg", "`pyproject.toml`"),
)
_TS_SCATTERED_CONFIGS: tuple[tuple[str, str], ...] = (
    ("knip.json", '`package.json` (`"knip"`)'),
    ("knip.jsonc", '`package.json` (`"knip"`)'),
    ("knip.ts", '`package.json` (`"knip"`)'),
    ("knip.config.ts", '`package.json` (`"knip"`)'),
    ("knip.config.js", '`package.json` (`"knip"`)'),
    ("vitest.config.ts", "`vite.config.ts` (`test` block)"),
    ("vitest.config.mts", "`vite.config.ts` (`test` block)"),
    ("vitest.config.js", "`vite.config.ts` (`test` block)"),
    ("vitest.config.mjs", "`vite.config.ts` (`test` block)"),
    (".eslintrc", "`oxlint` in `package.json` scripts"),
    (".eslintrc.js", "`oxlint` in `package.json` scripts"),
    (".eslintrc.cjs", "`oxlint` in `package.json` scripts"),
    (".eslintrc.json", "`oxlint` in `package.json` scripts"),
    (".eslintrc.yml", "`oxlint` in `package.json` scripts"),
    (".eslintrc.yaml", "`oxlint` in `package.json` scripts"),
    ("eslint.config.js", "`oxlint` in `package.json` scripts"),
    ("eslint.config.mjs", "`oxlint` in `package.json` scripts"),
    ("eslint.config.cjs", "`oxlint` in `package.json` scripts"),
    ("eslint.config.ts", "`oxlint` in `package.json` scripts"),
    (".prettierrc", "`oxfmt` in `package.json` scripts"),
    (".prettierrc.json", "`oxfmt` in `package.json` scripts"),
    (".prettierrc.js", "`oxfmt` in `package.json` scripts"),
    (".prettierrc.cjs", "`oxfmt` in `package.json` scripts"),
    (".prettierrc.yml", "`oxfmt` in `package.json` scripts"),
    (".prettierrc.yaml", "`oxfmt` in `package.json` scripts"),
    ("prettier.config.js", "`oxfmt` in `package.json` scripts"),
    ("prettier.config.mjs", "`oxfmt` in `package.json` scripts"),
    ("biome.json", "`oxfmt`/`oxlint` in `package.json` scripts"),
    ("biome.jsonc", "`oxfmt`/`oxlint` in `package.json` scripts"),
)
_STANDALONE_TS_MD_CONFIGS: tuple[tuple[str, str], ...] = (
    (".rumdl.toml", "`package.json` scripts"),
    ("rumdl.toml", "`package.json` scripts"),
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


def _max_nesting(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        is_elif = (
            isinstance(node, ast.If)
            and isinstance(child, ast.If)
            and node.orelse == [child]
            and node.col_offset == child.col_offset
        )
        next_depth = depth + int(isinstance(child, _NESTING_NODES) and not is_elif)
        best = max(best, _max_nesting(child, next_depth))
    return best


def _scoped_nodes(tree: ast.AST, scope: str = "") -> Iterator[tuple[ast.AST, str]]:
    for child in ast.iter_child_nodes(tree):
        name = scope
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = f"{scope}.{child.name}" if scope else child.name
        yield child, name
        yield from _scoped_nodes(child, name)


def _check_python_function(
    rel_path: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    qualified_name: str,
    config: HypragentConfig,
    ratchet: RatchetState,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
) -> None:
    func_key = f"{rel_path}:{qualified_name}"
    end = node.end_lineno or node.lineno
    func_loc = end - node.lineno + 1
    loc_limit = max(config.caps.function_loc, ratchet.function_loc.get(func_key, 0))
    if func_loc > config.caps.function_loc:
        observed.function_loc[func_key] = max(
            func_loc, observed.function_loc.get(func_key, 0)
        )
    if func_loc > loc_limit:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:function-loc",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function `{qualified_name}` is {func_loc} lines "
                    f"(limit {loc_limit})."
                ),
            )
        )

    depth = _max_nesting(node)
    nest_limit = max(config.caps.nesting, ratchet.nesting.get(func_key, 0))
    if depth > config.caps.nesting:
        observed.nesting[func_key] = max(depth, observed.nesting.get(func_key, 0))
    if depth > nest_limit:
        diagnostics.append(
            Diagnostic(
                rule="hygiene:nesting",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function `{qualified_name}` nesting depth is {depth} "
                    f"(limit {nest_limit})."
                ),
            )
        )


def _check_python_ast(
    rel_path: str,
    text: str,
    is_test: bool,
    config: HypragentConfig,
    ratchet: RatchetState,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
    private_sites: list[tuple[str, int, str]],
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

    for node, name in _scoped_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not is_test:
            _check_python_function(
                rel_path, node, name, config, ratchet, diagnostics, observed
            )
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            check_python_import(
                rel_path, node, is_test, config, diagnostics, private_sites
            )


def _file_loc_cap(path: Path, is_test: bool, config: HypragentConfig) -> int:
    if is_test:
        return config.caps.test_file_loc
    if path.suffix == ".svelte":
        return config.caps.svelte_file_loc
    return config.caps.file_loc


def _has_ratchet_debt(state: RatchetState) -> bool:
    return bool(
        state.file_loc
        or state.function_loc
        or state.nesting
        or state.private_imports > 0
    )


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
    if not _has_ratchet_debt(updated):
        target.unlink(missing_ok=True)
        return
    atomic_write_text(target, format_json(updated.model_dump()))


def _scan_hygiene_files(
    root: Path,
    files: list[Path],
    config: HypragentConfig,
    ratchet: RatchetState,
    diagnostics: list[Diagnostic],
    observed: RatchetState,
) -> list[tuple[str, int, str]]:
    private_sites: list[tuple[str, int, str]] = []
    for path in files:
        rel_path = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        loc = len(text.splitlines())
        is_test = is_test_file(Path(rel_path))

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
                rel_path,
                text,
                is_test,
                config,
                ratchet,
                diagnostics,
                observed,
                private_sites,
            )
        else:
            check_ts_imports(rel_path, text, is_test, config, diagnostics)
    return private_sites


def _apply_ratchet_mode(
    root: Path,
    config: HypragentConfig,
    ratchet: RatchetState,
    observed: RatchetState,
    diagnostics: list[Diagnostic],
    file_count: int,
    *,
    baseline: bool,
    update_ratchet: bool,
) -> tuple[list[Diagnostic], str]:
    summary = f"Checked {file_count} source/test file(s)."
    if baseline:
        if _has_ratchet_debt(observed):
            atomic_write_text(
                root / config.ratchet_file, format_json(observed.model_dump())
            )
            summary = (
                f"Checked {file_count} source/test file(s); "
                f"baselined legacy caps in {config.ratchet_file}."
            )
        else:
            summary = (
                f"Checked {file_count} source/test file(s); "
                "no legacy cap debt to baseline."
            )
        remaining = [d for d in diagnostics if d.rule not in _RATCHETABLE_RULES]
        return remaining, summary
    if update_ratchet and not diagnostics:
        _write_downward_ratchet(root, config, ratchet, observed)
    return diagnostics, summary


def _check_scattered_configs(
    root: Path,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> None:
    if not config.boundaries.forbid_scattered_configs:
        return
    locations: list[tuple[Path, tuple[tuple[str, str], ...]]] = []
    if "python" in config.stacks:
        locations.append((root, _PYTHON_SCATTERED_CONFIGS))
    if has_typescript_stack(config.stacks):
        ts_root = root if config.web_dir == "." else root / config.web_dir
        locations.append((ts_root, _TS_SCATTERED_CONFIGS))
        if "python" not in config.stacks:
            locations.append((root, _STANDALONE_TS_MD_CONFIGS))
    seen: set[str] = set()
    for base_dir, specs in locations:
        if not base_dir.is_dir():
            continue
        for filename, target in specs:
            candidate = base_dir / filename
            if candidate.is_symlink() or not candidate.is_file():
                continue
            rel_path = candidate.relative_to(root).as_posix()
            if rel_path in seen:
                continue
            seen.add(rel_path)
            diagnostics.append(
                Diagnostic(
                    rule="hygiene:scattered-config",
                    path=rel_path,
                    message=(
                        f"Standalone tool config `{rel_path}` is forbidden; "
                        f"consolidate into {target}."
                    ),
                )
            )


def _append_private_import_diagnostics(
    private_sites: list[tuple[str, int, str]],
    config: HypragentConfig,
    ratchet: RatchetState,
    observed: RatchetState,
    diagnostics: list[Diagnostic],
) -> None:
    private_count = len(private_sites)
    if private_count > config.caps.private_imports:
        observed.private_imports = private_count
    private_limit = max(config.caps.private_imports, ratchet.private_imports)
    if private_count <= private_limit:
        return
    diagnostics.extend(
        Diagnostic(
            rule="hygiene:private-imports",
            path=site_path,
            line=site_line,
            message=(
                f"Cross-module private import `{symbol}` "
                f"({private_count} total, limit {private_limit})."
            ),
        )
        for site_path, site_line, symbol in private_sites
    )


def check_hygiene(
    project_root: Path,
    config: HypragentConfig,
    *,
    update_ratchet: bool = False,
    baseline: bool = False,
) -> CheckReport:
    """Run Stage 1 hygiene checks (LOC, complexity, boundaries, test signal)."""
    if baseline and update_ratchet:
        raise ValueError("Cannot pass both `--baseline` and `--update-ratchet`.")

    root = resolve_project_root(project_root)
    if baseline and (root / config.ratchet_file).is_file():
        raise ValueError(
            f"Ratchet file `{config.ratchet_file}` already exists; "
            "use `--update-ratchet` to tighten ceilings downward."
        )

    files = discover_source_files(root, config, include_tests=True)
    if not files:
        return CheckReport(
            check="hygiene",
            stage=1,
            ok=False,
            diagnostics=[
                Diagnostic(
                    rule="hygiene:no-files",
                    message=(
                        f"No source or test files found under `{root}`; "
                        "configure `source_dirs` in `[tool.hypragent]` if using "
                        "a custom layout."
                    ),
                )
            ],
            summary="Checked 0 source/test file(s).",
        )

    ratchet = _load_ratchet(root, config)
    observed = RatchetState()
    diagnostics: list[Diagnostic] = []
    private_sites = _scan_hygiene_files(
        root, files, config, ratchet, diagnostics, observed
    )
    _append_private_import_diagnostics(
        private_sites, config, ratchet, observed, diagnostics
    )
    _check_scattered_configs(root, config, diagnostics)

    diagnostics, summary = _apply_ratchet_mode(
        root,
        config,
        ratchet,
        observed,
        diagnostics,
        len(files),
        baseline=baseline,
        update_ratchet=update_ratchet,
    )
    return CheckReport(
        check="hygiene",
        stage=1,
        ok=not diagnostics,
        diagnostics=diagnostics,
        summary=summary,
    )
