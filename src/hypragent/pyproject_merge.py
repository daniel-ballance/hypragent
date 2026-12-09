"""Format-preserving `pyproject.toml` merging for `hypragent init`."""

from __future__ import annotations

import re
from collections.abc import Sequence

import tomlkit
from tomlkit.container import Container, OutOfOrderTableProxy
from tomlkit.items import AbstractTable, AoT, Array

from hypragent.config import (
    PackageIndexConfig,
    Profile,
    Stack,
    WebFramework,
    has_typescript_stack,
)

_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PY_VERSION_RE = re.compile(r"3\.(\d+)")

TableLike = Container | AbstractTable | OutOfOrderTableProxy
_TABLE_TYPES = (Container, AbstractTable, OutOfOrderTableProxy)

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
    "api": ("fastapi>=0.115.0", "pydantic-settings>=2.8.0", "uvicorn>=0.34.0"),
}

_BANNED_APIS: dict[str, str] = {
    "argparse": "Use Typer and Rich for CLI commands.",
    "requests": "Use httpx2 (or httpx) for HTTP requests.",
    "aiohttp": "Use httpx2 (or httpx) for HTTP requests.",
    "urllib.request": "Use httpx2 (or httpx) for HTTP requests.",
}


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
        elif isinstance(existing, _TABLE_TYPES):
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


def _set_default(table: TableLike, key: str, value: object) -> None:
    if key not in table:
        table[key] = value


def infer_python_minor(raw_toml: str) -> int:
    """Infer target Python 3.x minor version from `project.requires-python`."""
    doc = tomlkit.parse(raw_toml)
    project = doc.get("project")
    if isinstance(project, _TABLE_TYPES):
        requires = project.get("requires-python")
        if isinstance(requires, str):
            match = _PY_VERSION_RE.search(requires)
            if match:
                return int(match.group(1))
    return 12


def has_configured_uv_index(raw_toml: str) -> bool:
    """Return True if `pyproject.toml` already declares `[[tool.uv.index]]`."""
    doc = tomlkit.parse(raw_toml)
    tool = doc.get("tool")
    if not isinstance(tool, _TABLE_TYPES):
        return False
    uv_tbl = tool.get("uv")
    if not isinstance(uv_tbl, _TABLE_TYPES):
        return False
    indexes = uv_tbl.get("index")
    return isinstance(indexes, (AoT, Array)) and len(indexes) > 0


def _ensure_uv_index(doc: tomlkit.TOMLDocument, index: PackageIndexConfig) -> None:
    uv_tbl = _ensure_table(doc, "tool", "uv")
    existing = uv_tbl.get("index")
    if existing is None:
        aot = tomlkit.aot()
        uv_tbl["index"] = aot
    elif isinstance(existing, AoT):
        aot = existing
    else:
        raise ValueError("Expected `[[tool.uv.index]]` array of tables.")

    for entry in aot:
        if entry.get("url") == index.url or entry.get("name") == index.name:
            return

    item = tomlkit.table()
    item["name"] = index.name
    item["url"] = index.url
    if index.default:
        item["default"] = True
    aot.append(item)


def _merge_tool_linters(
    doc: tomlkit.TOMLDocument,
    *,
    package_name: str,
    profile: Profile,
    with_db: bool,
    py_minor: int,
) -> None:
    ruff = _ensure_table(doc, "tool", "ruff")
    _set_default(ruff, "target-version", f"py3{py_minor}")
    _set_default(ruff, "line-length", 88)
    _set_default(ruff, "src", ["src", "tests"])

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
    _set_default(vulture, "min_confidence", 80)
    _set_default(vulture, "paths", ["src"])


def merge_pyproject_toml(
    raw_toml: str,
    *,
    project_name: str,
    package_name: str,
    profile: Profile,
    stacks: list[Stack],
    web_framework: WebFramework | None,
    with_db: bool,
    index: PackageIndexConfig | None = None,
) -> str:
    """Merge strict hypragent defaults into `pyproject.toml`, preserving comments."""
    doc = tomlkit.parse(raw_toml)
    project = _ensure_table(doc, "project")

    runtime_deps = list(_PROFILE_DEPS[profile])
    if with_db:
        runtime_deps.append("sqlmodel>=0.0.24")
    _ensure_list_items(project, "dependencies", runtime_deps, by_req=True)

    if profile == "cli":
        scripts = _ensure_table(project, "scripts")
        _set_default(scripts, project_name, f"{package_name}.cli:app")

    dep_groups = _ensure_table(doc, "dependency-groups")
    dev_deps = list(_BASE_DEV_DEPS)
    if profile == "api":
        dev_deps.append("httpx>=0.28.0")
    _ensure_list_items(dep_groups, "dev", sorted(dev_deps), by_req=True)

    py_minor = infer_python_minor(raw_toml)
    _merge_tool_linters(
        doc,
        package_name=package_name,
        profile=profile,
        with_db=with_db,
        py_minor=py_minor,
    )

    hypr = _ensure_table(doc, "tool", "hypragent")
    _set_default(hypr, "stacks", list(stacks))
    if web_framework is not None:
        _set_default(hypr, "web_framework", web_framework)
    if has_typescript_stack(stacks) and "python" in stacks:
        _set_default(hypr, "web_dir", "web")
    hypr_vscode = _ensure_table(doc, "tool", "hypragent", "vscode")
    _set_default(hypr_vscode, "sync", True)

    if index is not None:
        _ensure_uv_index(doc, index)
        hypr_index = _ensure_table(doc, "tool", "hypragent", "index")
        _set_default(hypr_index, "name", index.name)
        _set_default(hypr_index, "url", index.url)
        _set_default(hypr_index, "default", index.default)

    rendered = tomlkit.dumps(doc)
    return rendered if rendered.endswith("\n") else rendered + "\n"
