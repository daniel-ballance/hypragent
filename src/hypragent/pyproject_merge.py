"""Format-preserving `pyproject.toml` merging for `hypragent init`."""

from __future__ import annotations

import re
from collections.abc import Sequence

import tomlkit
from tomlkit.container import Container, OutOfOrderTableProxy
from tomlkit.items import AbstractTable, AoT, Array, InlineTable

from hypragent.config import (
    PackageIndexConfig,
    Profile,
    Stack,
    WebFramework,
    has_typescript_stack,
)

_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PY_LOWER_RE = re.compile(r"(?:>=|==|~=)\s*3\.(\d+)")
_PY_ANY_RE = re.compile(r"3\.(\d+)")

TableLike = Container | AbstractTable | OutOfOrderTableProxy
TABLE_TYPES = (Container, AbstractTable, OutOfOrderTableProxy)

_BASE_DEV_DEPS: tuple[str, ...] = (
    "deptry>=0.23.0",
    "hypothesis>=6.100.0",
    "pytest>=8.3.0",
    "ruff>=0.15.0",
    "rumdl>=0.4.0",
    "ty>=1.0.0",
    "vulture>=2.14",
)

_PROFILE_DEPS: dict[Profile, tuple[str, ...]] = {
    "lib": (),
    "cli": ("pydantic-settings>=2.8.0", "rich>=14.0.0", "typer>=0.15.0"),
    "api": (
        "fastapi>=0.115.0",
        "pydantic>=2.10.0",
        "pydantic-settings>=2.8.0",
        "uvicorn>=0.34.0",
    ),
}

_BANNED_APIS: dict[str, str] = {
    "argparse": "Use Typer and Rich for CLI commands.",
    "optparse": "Use Typer and Rich for CLI commands.",
    "click": "Use Typer and Rich for CLI commands.",
    "requests": "Use httpx2 (or httpx) for HTTP requests.",
    "aiohttp": "Use httpx2 (or httpx) for HTTP requests.",
    "urllib.request": "Use httpx2 (or httpx) for HTTP requests.",
    "urllib3": "Use httpx2 (or httpx) for HTTP requests.",
    "unittest": "Use pytest instead of unittest.",
    "unittest.mock": (
        "Prefer real collaborators, tempdirs, or narrow fakes over unittest.mock."
    ),
    "yaml.load": "Use yaml.safe_load only.",
}

_VULTURE_IGNORE_DECORATORS: list[str] = [
    "@*.command",
    "@*.callback",
    "@*.get",
    "@*.post",
    "@*.put",
    "@*.delete",
    "@*.patch",
    "@field_validator",
    "@model_validator",
]


def normalize_dist_name(raw_name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", raw_name).strip("-").lower()


def to_package_name(project_name: str) -> str:
    """Convert a project distribution name into a valid Python import package name."""
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", project_name).strip("_").lower()
    if not cleaned or cleaned[0].isdigit():
        raise ValueError(
            f"Cannot derive a valid Python package name from {project_name!r}."
        )
    return cleaned


def _req_key(requirement: str) -> str:
    match = _REQ_NAME_RE.match(requirement)
    return normalize_dist_name(match.group(1)) if match else requirement.strip().lower()


def _ensure_table(parent: TableLike, *keys: str) -> TableLike:
    current: TableLike = parent
    for index, key in enumerate(keys):
        existing = current.get(key)
        if existing is None:
            table = tomlkit.table(is_super_table=index < len(keys) - 1)
            current[key] = table
            current = table
        elif isinstance(existing, TABLE_TYPES):
            current = existing
        else:
            raise ValueError(f"Expected TOML table at `{'.'.join(keys)}`.")
    return current


def _ensure_list_items(
    parent: TableLike,
    key: str,
    items: Sequence[str],
    *,
    by_req: bool,
) -> None:
    if not items:
        return
    existing = parent.get(key)
    if existing is None:
        arr = tomlkit.array()
        arr.multiline(True)
        parent[key] = arr
    elif isinstance(existing, Array):
        arr = existing
    else:
        raise ValueError(f"Expected TOML array at `{key}`.")

    seen = {_req_key(str(v)) if by_req else str(v) for v in arr}
    for item in items:
        token = _req_key(item) if by_req else item
        if token not in seen:
            arr.append(item)
            seen.add(token)


def _merge_stacks(hypr: TableLike, requested: Sequence[Stack]) -> list[Stack]:
    """Union requested stacks into existing `[tool.hypragent].stacks` cleanly."""
    existing = hypr.get("stacks")
    if existing is None:
        arr = tomlkit.array()
        for stack in requested:
            if stack not in arr:
                arr.append(stack)
        hypr["stacks"] = arr
        return list(requested)
    if not isinstance(existing, Array):
        raise ValueError("Expected TOML array at `tool.hypragent.stacks`.")

    current_vals = [str(v) for v in existing]
    for stack in requested:
        if stack in current_vals:
            continue
        # Avoid storing both `typescript` and its `typescript-web` alias together.
        if stack in {"typescript", "typescript-web"} and (
            "typescript" in current_vals or "typescript-web" in current_vals
        ):
            continue
        existing.append(stack)
        current_vals.append(stack)
    result: list[Stack] = []
    for item in current_vals:
        if item == "python":
            result.append("python")
        elif item == "rust-pyo3":
            result.append("rust-pyo3")
        elif item == "typescript":
            result.append("typescript")
        elif item == "typescript-web":
            result.append("typescript-web")
    return result


def _set_default(table: TableLike, key: str, value: object) -> None:
    if key not in table:
        table[key] = value


def infer_python_minor(raw_toml: str) -> int:
    """Infer target Python 3.x minor version from `project.requires-python`."""
    doc = tomlkit.parse(raw_toml)
    project = doc.get("project")
    if isinstance(project, TABLE_TYPES):
        requires = project.get("requires-python")
        if isinstance(requires, str):
            lower_matches = [int(m.group(1)) for m in _PY_LOWER_RE.finditer(requires)]
            if lower_matches:
                return min(lower_matches)
            any_matches = [int(m.group(1)) for m in _PY_ANY_RE.finditer(requires)]
            if any_matches:
                return min(any_matches)
    return 12


def has_configured_uv_index(raw_toml: str) -> bool:
    """Return True if `pyproject.toml` already declares `[[tool.uv.index]]`."""
    doc = tomlkit.parse(raw_toml)
    tool = doc.get("tool")
    if not isinstance(tool, TABLE_TYPES):
        return False
    uv_tbl = tool.get("uv")
    if not isinstance(uv_tbl, TABLE_TYPES):
        return False
    indexes = uv_tbl.get("index")
    return isinstance(indexes, (AoT, Array)) and len(indexes) > 0


def _ensure_uv_index(doc: tomlkit.TOMLDocument, index: PackageIndexConfig) -> None:
    uv_tbl = _ensure_table(doc, "tool", "uv")
    existing = uv_tbl.get("index")
    if existing is None:
        aot = tomlkit.aot()
        uv_tbl["index"] = aot
        existing = aot

    if isinstance(existing, AoT):
        for entry in existing:
            if entry.get("url") == index.url or entry.get("name") == index.name:
                return
        item = tomlkit.table()
        item["name"] = index.name
        item["url"] = index.url
        if index.default:
            item["default"] = True
        existing.append(item)
        return

    if isinstance(existing, Array):
        for entry in existing:
            if isinstance(entry, dict) and (
                entry.get("url") == index.url or entry.get("name") == index.name
            ):
                return
        inline = tomlkit.inline_table()
        inline.append("name", index.name)
        inline.append("url", index.url)
        if index.default:
            inline.append("default", True)
        existing.append(inline)
        return

    raise ValueError("Expected `[[tool.uv.index]]` array or array of tables.")


def _merge_tool_linters(
    doc: tomlkit.TOMLDocument,
    *,
    package_name: str,
    profile: Profile,
    with_db: bool,
    py_minor: int,
    source_roots: Sequence[str] | None = None,
) -> None:
    resolved_roots = (
        list(source_roots)
        if source_roots is not None and len(source_roots) > 0
        else ["src", "tests"]
    )
    ruff = _ensure_table(doc, "tool", "ruff")
    _set_default(ruff, "target-version", f"py3{py_minor}")
    _set_default(ruff, "line-length", 88)
    _set_default(ruff, "src", resolved_roots)

    ruff_lint = _ensure_table(doc, "tool", "ruff", "lint")
    _set_default(
        ruff_lint,
        "select",
        [
            "E",
            "F",
            "W",
            "I",
            "B",
            "UP",
            "SIM",
            "C4",
            "C90",
            "PLR0912",
            "PLR0915",
            "PERF",
            "PIE",
            "PT012",
            "PT015",
            "PT027",
            "PTH1",
            "S506",
            "S602",
            "SLF",
            "T20",
            "TID251",
            "RUF",
        ],
    )
    ruff_mccabe = _ensure_table(doc, "tool", "ruff", "lint", "mccabe")
    _set_default(ruff_mccabe, "max-complexity", 15)

    banned_parent = _ensure_table(
        doc, "tool", "ruff", "lint", "flake8-tidy-imports", "banned-api"
    )
    for mod, msg in _BANNED_APIS.items():
        if mod not in banned_parent:
            inline = tomlkit.inline_table()
            inline.append("msg", msg)
            banned_parent[mod] = inline

    ty_terminal = _ensure_table(doc, "tool", "ty", "terminal")
    _set_default(ty_terminal, "error-on-warning", True)
    ty_rules = _ensure_table(doc, "tool", "ty", "rules")
    _set_default(ty_rules, "all", "error")

    pytest_ini = _ensure_table(doc, "tool", "pytest", "ini_options")
    _set_default(pytest_ini, "testpaths", ["tests"])
    _set_default(pytest_ini, "addopts", ["--strict-markers", "--strict-config", "-ra"])

    rumdl = _ensure_table(doc, "tool", "rumdl")
    _set_default(rumdl, "disable", ["MD013"])
    rumdl_md029 = _ensure_table(doc, "tool", "rumdl", "MD029")
    _set_default(rumdl_md029, "style", "ordered")

    deptry = _ensure_table(doc, "tool", "deptry")
    _set_default(deptry, "known_first_party", [package_name])
    dep002_ignores: list[str] = []
    if profile == "api":
        dep002_ignores.append("uvicorn")
    if with_db:
        dep002_ignores.append("sqlmodel")
    if dep002_ignores:
        per_rule = _ensure_table(doc, "tool", "deptry", "per_rule_ignores")
        _ensure_list_items(per_rule, "DEP002", dep002_ignores, by_req=False)

    vulture = _ensure_table(doc, "tool", "vulture")
    _set_default(vulture, "min_confidence", 60)
    _set_default(vulture, "paths", resolved_roots)
    _set_default(vulture, "ignore_decorators", list(_VULTURE_IGNORE_DECORATORS))
    _set_default(vulture, "ignore_names", ["cls", "model_config", "test_*"])


def _inline_boundary_rule(
    source: str,
    forbid: Sequence[str],
    *,
    exclude: Sequence[str] = (),
) -> InlineTable:
    tbl = tomlkit.inline_table()
    tbl.append("from", source)
    if exclude:
        tbl.append("exclude", list(exclude))
    tbl.append("forbid", list(forbid))
    return tbl


def _seed_starter_boundaries(
    doc: tomlkit.TOMLDocument,
    *,
    package_name: str,
    profile: Profile,
    merged_stacks: Sequence[Stack],
    web_framework: WebFramework | None,
    web_dir: str | None,
) -> None:
    rules: list[InlineTable] = []
    if profile == "cli":
        rules.append(
            _inline_boundary_rule(
                f"src/{package_name}",
                ["typer", "rich"],
                exclude=[f"src/{package_name}/cli.py", f"src/{package_name}/cli"],
            )
        )
        rules.append(
            _inline_boundary_rule(
                f"src/{package_name}/__init__.py",
                ["typer", "rich", "pydantic_settings"],
            )
        )
    elif profile == "api":
        rules.append(
            _inline_boundary_rule(
                f"src/{package_name}",
                ["fastapi", "uvicorn"],
                exclude=[f"src/{package_name}/api.py", f"src/{package_name}/api"],
            )
        )
        rules.append(
            _inline_boundary_rule(
                f"src/{package_name}/__init__.py",
                ["fastapi", "uvicorn", "pydantic_settings"],
            )
        )
    if web_framework in {"react", "svelte"} and has_typescript_stack(merged_stacks):
        ts_prefix = f"{web_dir or 'web'}/src/lib"
        rules.append(_inline_boundary_rule(ts_prefix, ["react", "react-dom", "svelte"]))
    if not rules:
        return
    boundaries = _ensure_table(doc, "tool", "hypragent", "boundaries")
    if "forbid_imports" not in boundaries:
        arr = tomlkit.array()
        arr.multiline(True)
        for rule in rules:
            arr.append(rule)
        boundaries["forbid_imports"] = arr


def _seed_starter_live_and_perf(
    doc: tomlkit.TOMLDocument,
    *,
    project_name: str,
    package_name: str,
    profile: Profile,
) -> None:
    if profile not in {"cli", "api"}:
        return
    live_tbl = _ensure_table(doc, "tool", "hypragent", "live")
    if "targets" not in live_tbl:
        live_aot = tomlkit.aot()
        target = tomlkit.table()
        if profile == "cli":
            target["name"] = "cli-version"
            target["kind"] = "cli"
            target["command"] = ["uv", "run", project_name, "version"]
            target["expect_stdout_exact"] = f"{project_name} 0.1.0\n"
            env = tomlkit.inline_table()
            env.update({"COLUMNS": "9", "FORCE_COLOR": "1"})
            target["env"] = env
        else:
            target["name"] = "api-health"
            target["kind"] = "api"
            target["command"] = [
                "uv",
                "run",
                "uvicorn",
                f"{package_name}.api:app",
                "--host",
                "127.0.0.1",
                "--port",
                "{port}",
            ]
            target["ready_url"] = "http://127.0.0.1:{port}/health"
            target["expect_status"] = 200
            target["expect_stdout_exact"] = '{"status":"ok"}'
        target["tier"] = "tier2"
        live_aot.append(target)
        live_tbl["targets"] = live_aot

    perf_tbl = _ensure_table(doc, "tool", "hypragent", "perf")
    if "import_budgets" not in perf_tbl:
        budgets_aot = tomlkit.aot()
        budget = tomlkit.table()
        budget["name"] = "leaf-import"
        budget["import_module"] = package_name
        budget["forbid"] = (
            ["typer", "rich", "pydantic_settings"]
            if profile == "cli"
            else ["fastapi", "uvicorn", "pydantic_settings"]
        )
        budgets_aot.append(budget)
        perf_tbl["import_budgets"] = budgets_aot


def merge_pyproject_toml(
    raw_toml: str,
    *,
    project_name: str,
    package_name: str,
    profile: Profile,
    stacks: Sequence[Stack],
    web_framework: WebFramework | None,
    with_db: bool,
    web_dir: str | None = None,
    index: PackageIndexConfig | None = None,
    add_cli_script: bool = True,
    source_roots: Sequence[str] | None = None,
    seed_starter_stages: bool = False,
) -> str:
    """Merge strict hypragent defaults into `pyproject.toml`, preserving comments."""
    doc = tomlkit.parse(raw_toml)

    runtime_deps = list(_PROFILE_DEPS[profile])
    if with_db:
        runtime_deps.append("sqlmodel>=0.0.24")

    # Preserve tooling-only pyproject.toml files unless runtime deps/scripts are needed.
    wants_cli_script = profile == "cli" and add_cli_script
    existing_project = doc.get("project")
    if isinstance(existing_project, TABLE_TYPES) or runtime_deps or wants_cli_script:
        project = _ensure_table(doc, "project")
        if runtime_deps:
            _ensure_list_items(project, "dependencies", runtime_deps, by_req=True)
        if wants_cli_script:
            scripts = _ensure_table(project, "scripts")
            _set_default(scripts, project_name, f"{package_name}.cli:app")
    elif existing_project is not None:
        raise ValueError("Expected TOML table at `project`.")

    dep_groups = _ensure_table(doc, "dependency-groups")
    dev_deps = list(_BASE_DEV_DEPS)
    if profile == "api":
        dev_deps.append("httpx2>=2.18.0")
    _ensure_list_items(dep_groups, "dev", sorted(dev_deps), by_req=True)

    py_minor = infer_python_minor(raw_toml)
    _merge_tool_linters(
        doc,
        package_name=package_name,
        profile=profile,
        with_db=with_db,
        py_minor=py_minor,
        source_roots=source_roots,
    )

    hypr = _ensure_table(doc, "tool", "hypragent")
    merged_stacks = _merge_stacks(hypr, stacks)
    if web_framework is not None:
        _set_default(hypr, "web_framework", web_framework)
    if has_typescript_stack(merged_stacks) and "python" in merged_stacks:
        _set_default(hypr, "web_dir", web_dir or "web")
    hypr_vscode = _ensure_table(doc, "tool", "hypragent", "vscode")
    _set_default(hypr_vscode, "sync", True)
    hypr_tests = _ensure_table(doc, "tool", "hypragent", "tests")
    _set_default(hypr_tests, "max_test_duration_ms", 5000)

    if seed_starter_stages:
        _seed_starter_boundaries(
            doc,
            package_name=package_name,
            profile=profile,
            merged_stacks=merged_stacks,
            web_framework=web_framework,
            web_dir=web_dir,
        )
        _seed_starter_live_and_perf(
            doc,
            project_name=project_name,
            package_name=package_name,
            profile=profile,
        )

    if index is not None:
        _ensure_uv_index(doc, index)
        hypr_index = _ensure_table(doc, "tool", "hypragent", "index")
        _set_default(hypr_index, "name", index.name)
        _set_default(hypr_index, "url", index.url)
        _set_default(hypr_index, "default", index.default)

    rendered = tomlkit.dumps(doc)
    return rendered if rendered.endswith("\n") else rendered + "\n"
