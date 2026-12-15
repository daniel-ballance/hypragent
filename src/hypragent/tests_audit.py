"""Stage 1 checks for sleep-based synchronization, source scraping and slow tests."""

from __future__ import annotations

import ast
import io
import os
import re
import tokenize
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

from hypragent.config import (
    HypragentConfig,
    TestsConfig,
    detect_python_source_dirs,
    discover_source_files,
    is_test_file,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import clean_subprocess_env
from hypragent.process import run_text

_SLEEP = {"time.sleep", "asyncio.sleep", "anyio.sleep"}
_INSPECT = {"inspect.getsource", "inspect.getsourcelines"}
_TS_TOKENS = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`"""
    r"|(?<![\w$])(?:setTimeout|import\.meta\.glob|readFileSync)\s*\(|[()]|\braw\b"
)
_DURATION = re.compile(r"^[ \t]*(\d+(?:\.\d+)?)s[ \t]+call[ \t]+(.+)$", re.M)


def _calls_in_scope(
    scope: ast.AST, inherited: dict[str, str]
) -> Iterator[tuple[ast.Call, dict[str, str]]]:
    aliases = inherited.copy()
    inner: list[ast.AST] = []
    calls: list[ast.Call] = []
    pending = list(reversed(list(ast.iter_child_nodes(scope))))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inner.append(node)
            aliases[node.name] = node.name
            continue
        if isinstance(node, ast.arg):
            aliases[node.arg] = ""
        elif isinstance(node, ast.Import):
            aliases.update({a.asname or a.name: a.name for a in node.names})
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and not node.level
        ):
            aliases.update(
                {a.asname or a.name: f"{node.module}.{a.name}" for a in node.names}
            )
        elif isinstance(node, ast.Call):
            calls.append(node)
        pending.extend(reversed(list(ast.iter_child_nodes(node))))
    for call in calls:
        yield call, aliases
    for child in inner:
        yield from _calls_in_scope(child, aliases)


def _name(node: ast.expr, aliases: dict[str, str]) -> str:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value, aliases)}.{node.attr}"
    return ""


def _source_path(node: ast.expr, aliases: dict[str, str], roots: set[str]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(roots.intersection(node.value.replace("\\", "/").split("/")))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _source_path(node.left, aliases, roots) or _source_path(
            node.right, aliases, roots
        )
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath":
            return _source_path(node.func.value, aliases, roots) or any(
                _source_path(arg, aliases, roots) for arg in node.args
            )
        if _name(node.func, aliases) in {"Path", "pathlib.Path", "os.path.join"}:
            return any(_source_path(arg, aliases, roots) for arg in node.args)
    return False


def _scrapes_source(
    call: ast.Call, name: str, aliases: dict[str, str], roots: set[str]
) -> bool:
    if name in _INSPECT:
        return True
    if name.rsplit(".", 1)[-1] not in {"open", "read_text", "read_bytes"}:
        return False
    if isinstance(call.func, ast.Attribute) and _source_path(
        call.func.value, aliases, roots
    ):
        return True
    paths = [*call.args[:1], *(kw.value for kw in call.keywords if kw.arg == "file")]
    return any(_source_path(arg, aliases, roots) for arg in paths)


def _finding(rule: str, path: str, line: int) -> Diagnostic:
    message = (
        "Use an event or condition, or document the delay with an ALLOW_SLEEP: comment."
        if rule == "tests:sleep-sync"
        else "Exercise public behavior instead of inspecting implementation source."
    )
    return Diagnostic(rule=rule, path=path, line=line, message=message)


def _python_checks(
    path: str, source: str, config: TestsConfig, roots: set[str]
) -> list[Diagnostic]:
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return [
            Diagnostic(rule="tests:syntax", path=path, line=exc.lineno, message=exc.msg)
        ]
    sleep_escapes: set[int] = set()
    source_escapes: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        if token.string.startswith("# ALLOW_SLEEP:"):
            sleep_escapes.add(token.start[0])
        elif token.string.startswith("# ALLOW_SOURCE_READ:"):
            source_escapes.add(token.start[0])
    diagnostics: list[Diagnostic] = []
    for node, aliases in _calls_in_scope(tree, {}):
        name = _name(node.func, aliases)
        if (
            config.forbid_sleep
            and name in _SLEEP
            and node.lineno not in sleep_escapes
            and node.lineno - 1 not in sleep_escapes
        ):
            diagnostics.append(_finding("tests:sleep-sync", path, node.lineno))
        if (
            config.forbid_source_scraping
            and _scrapes_source(node, name, aliases, roots)
            and node.lineno not in source_escapes
            and node.lineno - 1 not in source_escapes
        ):
            diagnostics.append(_finding("tests:source-scraping", path, node.lineno))
    return diagnostics


def _ts_checks(
    path: str, source: str, config: TestsConfig, roots: set[str]
) -> list[Diagnostic]:
    sleep_escapes: set[int] = set()
    source_escapes: set[int] = set()
    sleeps: set[int] = set()
    scrapes: set[int] = set()
    # Inherit the enclosing read/glob when its path uses nested calls.
    contexts = [("", 0)]
    line = 1
    offset = 0
    for token in _TS_TOKENS.finditer(source):
        value = token.group()
        line += source.count("\n", offset, token.start())
        offset = token.start()
        enclosing, start_line = contexts[-1]
        if value.startswith("/"):
            if value.startswith("// ALLOW_SLEEP:"):
                sleep_escapes.add(line)
            elif value.startswith("// ALLOW_SOURCE_READ:"):
                source_escapes.add(line)
            continue
        if value.endswith("("):
            name = value[:-1].rstrip()
            if name == "setTimeout":
                sleeps.add(line)
            contexts.append(
                (name, line)
                if name in {"readFileSync", "import.meta.glob"}
                else contexts[-1]
            )
            continue
        if value == ")":
            if len(contexts) > 1:
                contexts.pop()
            continue
        if enclosing == "import.meta.glob" and re.search(r"\braw\b", value):
            scrapes.add(start_line)
        elif "?raw" in value:
            scrapes.add(line)
        elif enclosing == "readFileSync" and roots.intersection(
            value[1:-1].replace("\\", "/").split("/")[:-1]
        ):
            scrapes.add(start_line)

    diagnostics = [
        _finding("tests:sleep-sync", path, n)
        for n in sorted(sleeps)
        if config.forbid_sleep and n not in sleep_escapes and n - 1 not in sleep_escapes
    ]
    if config.forbid_source_scraping:
        diagnostics.extend(
            _finding("tests:source-scraping", path, n)
            for n in sorted(scrapes)
            if n not in source_escapes and n - 1 not in source_escapes
        )
    return diagnostics


def parse_pytest_durations(output: str) -> list[tuple[str, float]]:
    """Return (test node ID, call duration in milliseconds) from pytest output."""
    return [
        (m[2].strip(), float(Decimal(m[1]) * 1000)) for m in _DURATION.finditer(output)
    ]


def duration_diagnostics(output: str, limit_ms: int) -> list[Diagnostic]:
    """Apply the configured call-time limit to one pytest run."""
    return [
        Diagnostic(
            rule="tests:slow-test",
            path=node_id.partition("::")[0],
            message=f"{node_id} took {ms:g} ms (limit {limit_ms} ms).",
        )
        for node_id, ms in parse_pytest_durations(output)
        if ms > limit_ms
    ]


def _check_durations(
    root: Path, limit_ms: int, config: HypragentConfig
) -> list[Diagnostic]:
    local = root / ".venv" / "bin" / "pytest"
    argv = (
        [str(local)]
        if local.is_file() and os.access(local, os.X_OK)
        else ["uv", "run", "pytest"]
    )
    try:
        run = run_text(
            [*argv, "--durations=0", "-q", "--durations-min=0"],
            cwd=root,
            env=clean_subprocess_env(),
            timeout=config.gate.timeout_seconds,
            limit=config.gate.max_output_bytes,
        )
    except (OSError, ValueError) as exc:
        return [Diagnostic(rule="tests:duration-command", message=str(exc))]
    diagnostics = duration_diagnostics(run.stdout, limit_ms)
    if run.returncode:
        diagnostics.append(
            Diagnostic(
                rule="tests:duration-command",
                message=f"pytest exited with code {run.returncode}.",
                hint=(run.stderr or run.stdout).strip(),
            )
        )
    return diagnostics


def discover_test_files(root: Path, config: HypragentConfig) -> list[Path]:
    """List the files eligible for the static test audit."""
    return [
        path
        for path in discover_source_files(root, config, include_tests=True)
        if path.suffix in {".py", ".ts", ".tsx"}
        and is_test_file(path.relative_to(root))
    ]


def check_tests(
    project_root: Path, config: HypragentConfig, *, check_durations: bool = False
) -> CheckReport:
    """Audit discovered tests, optionally measuring Python test call durations."""
    root = resolve_project_root(project_root)
    files = discover_test_files(root, config)
    diagnostics: list[Diagnostic] = []
    roots = {Path(d).name for d in config.source_dirs if d != "."}
    if not roots:
        roots.update(detect_python_source_dirs(root, include_tests=False))
        ts_root = root / config.web_dir
        if not (ts_root / "src").is_dir():
            roots.update(
                n for n in ("lib", "app", "packages") if (ts_root / n).is_dir()
            )
    roots.add("src")
    rules = config.tests
    if "forbid_source_scraping" not in rules.model_fields_set:
        rules = rules.model_copy(
            update={"forbid_source_scraping": config.boundaries.forbid_source_scraping}
        )
    for path in files:
        check = _python_checks if path.suffix == ".py" else _ts_checks
        diagnostics.extend(
            check(
                path.relative_to(root).as_posix(),
                path.read_text(encoding="utf-8"),
                rules,
                roots,
            )
        )
    limit = config.tests.max_test_duration_ms
    if check_durations and limit is not None and "python" in config.stacks:
        diagnostics.extend(_check_durations(root, limit, config))
    return CheckReport(
        check="tests",
        stage=1,
        ok=not diagnostics,
        diagnostics=diagnostics,
        skipped=not files and not check_durations,
        summary=f"Audited {len(files)} test file(s).",
    )
