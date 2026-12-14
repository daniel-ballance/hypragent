"""Declarative `[tool.hypragent]` / `package.json["hypragent"]` config loader."""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    ValidationError,
    field_validator,
)

from hypragent.fs import read_json_object
from hypragent.process import DEFAULT_OUTPUT_LIMIT
from hypragent.stage_config import (
    ImportBudgetRule,
    LiveConfig,
    LiveHttpMethod,
    LiveSmokeTarget,
    LiveTargetKind,
    LiveTier,
    PerfBenchmark,
    PerfConfig,
    TestsConfig,
    VerifyConfig,
    VerifyTarget,
    validate_repo_relative_path,
)

__all__ = [
    "BoundariesConfig",
    "CapsConfig",
    "CommitsConfig",
    "ForbidImportRule",
    "GateConfig",
    "HypragentConfig",
    "ImportBudgetRule",
    "LiveConfig",
    "LiveHttpMethod",
    "LiveSmokeTarget",
    "LiveTargetKind",
    "LiveTier",
    "PackageIndexConfig",
    "PerfBenchmark",
    "PerfConfig",
    "Profile",
    "ShimsConfig",
    "Stack",
    "TestsConfig",
    "VSCodeConfig",
    "VerifyConfig",
    "VerifyTarget",
    "WebFramework",
    "default_commit_types",
    "default_stacks",
    "detect_python_source_dirs",
    "detect_web_framework",
    "discover_source_files",
    "has_typescript_stack",
    "is_test_file",
    "load_config",
    "parse_pyproject_config",
    "resolve_project_root",
    "scan_project_files",
    "validate_repo_relative_path",
]

Stack = Literal["python", "rust-pyo3", "typescript", "typescript-web"]
WebFramework = Literal["react", "svelte"]
Profile = Literal["lib", "cli", "api"]

IGNORED_SCAN_DIRS = frozenset(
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
        ".mypy_cache",
        ".hypragent",
    }
)
_CODE_SUFFIXES = (".py", ".ts", ".tsx", ".svelte")


def has_typescript_stack(stacks: Sequence[Stack]) -> bool:
    """Return True if TypeScript (pure or web) is enabled in `stacks`."""
    return "typescript" in stacks or "typescript-web" in stacks


def detect_web_framework(package_data: dict[str, object]) -> WebFramework | None:
    """Infer an optional UI framework from `package.json` dependencies."""
    deps: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        table = package_data.get(section)
        if isinstance(table, dict):
            deps.update(str(k) for k in table)
    if "svelte" in deps:
        return "svelte"
    if "react" in deps:
        return "react"
    return None


def default_stacks() -> list[Stack]:
    """Return the default enabled stack list."""
    return ["python"]


def default_commit_types() -> list[str]:
    """Return the default policy list of allowed Conventional Commit types."""
    return [
        "feat",
        "fix",
        "refactor",
        "docs",
        "test",
        "perf",
        "chore",
        "ci",
        "build",
        "style",
        "revert",
    ]


def _format_validation_error(label: str, exc: ValidationError) -> str:
    lines = [f"Invalid configuration in {label}:"]
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<root>"
        msg = err.get("msg", "invalid value")
        lines.append(f"  - {loc}: {msg}")
    return "\n".join(lines)


class VSCodeConfig(BaseModel):
    """Workspace `.vscode/` parity settings."""

    model_config = ConfigDict(extra="forbid")

    sync: bool = True
    extra_recommendations: list[str] = Field(default_factory=list)
    extra_settings: dict[str, object] = Field(default_factory=dict)


class CommitsConfig(BaseModel):
    """Conventional Commits 1.0.0 policy settings.

    Spec MUST rules are always enforced. Options below configure stricter
    project policy and git-workflow best practices.
    """

    model_config = ConfigDict(extra="forbid")

    allowed_types: list[str] | None = Field(default_factory=default_commit_types)
    require_lowercase_type: bool = True
    require_lowercase_scope: bool = True
    forbid_trailing_period: bool = True
    max_header_length: StrictInt | None = 100
    max_line_length: StrictInt | None = 100
    forbid_bare_breaking_change: bool = True
    forbid_mid_body_breaking_change: bool = True
    allow_autosquash_in_hook: bool = True
    rewrite_revert_hook: bool = True

    @field_validator("allowed_types")
    @classmethod
    def _validate_allowed_types(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(value) == 0:
            raise ValueError("`allowed_types` must be non-empty or omitted/null.")
        return value

    @field_validator("max_header_length")
    @classmethod
    def _validate_max_header(cls, value: int | None) -> int | None:
        if value is not None and value < 10:
            raise ValueError("`max_header_length` must be at least 10 (or null).")
        return value

    @field_validator("max_line_length")
    @classmethod
    def _validate_max_line(cls, value: int | None) -> int | None:
        if value is not None and value < 20:
            raise ValueError("`max_line_length` must be at least 20 (or null).")
        return value


class PackageIndexConfig(BaseModel):
    """Generic custom Python package index written to `[[tool.uv.index]]`."""

    model_config = ConfigDict(extra="forbid")

    name: str = "custom"
    url: str
    default: bool = True


class ForbidImportRule(BaseModel):
    """One architectural import-boundary rule checked by `hypragent hygiene`."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(alias="from")
    exclude: list[str] = Field(default_factory=list)
    forbid: list[str]

    @field_validator("source")
    @classmethod
    def _validate_source(cls, value: str) -> str:
        return validate_repo_relative_path(value, "from", allow_dot=True)

    @field_validator("exclude")
    @classmethod
    def _validate_exclude(cls, value: list[str]) -> list[str]:
        return [validate_repo_relative_path(item, "exclude") for item in value]

    @field_validator("forbid")
    @classmethod
    def _validate_forbid(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("`forbid` must list at least one module or prefix.")
        return value


class CapsConfig(BaseModel):
    """Size and complexity caps enforced by `hypragent hygiene`."""

    model_config = ConfigDict(extra="forbid")

    file_loc: StrictInt = 650
    svelte_file_loc: StrictInt = 700
    test_file_loc: StrictInt = 750
    function_loc: StrictInt = 120
    nesting: StrictInt = 6
    private_imports: StrictInt = 0

    @field_validator("file_loc", "svelte_file_loc", "test_file_loc", "function_loc")
    @classmethod
    def _positive_cap(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Size caps must be positive integers.")
        return value

    @field_validator("nesting")
    @classmethod
    def _positive_nesting(cls, value: int) -> int:
        if value < 1:
            raise ValueError("`nesting` cap must be at least 1.")
        return value

    @field_validator("private_imports")
    @classmethod
    def _non_negative_private(cls, value: int) -> int:
        if value < 0:
            raise ValueError("`private_imports` cap must be >= 0.")
        return value


class BoundariesConfig(BaseModel):
    """Import-boundary and test-hygiene settings for `hypragent hygiene`."""

    model_config = ConfigDict(extra="forbid")

    forbid_imports: list[ForbidImportRule] = Field(default_factory=list)
    forbid_source_scraping: bool = True
    forbid_cross_test_imports: bool = True
    forbid_scattered_configs: bool = True


class ShimsConfig(BaseModel):
    """Quarantine and tagging settings for `hypragent shims`."""

    model_config = ConfigDict(extra="forbid")

    quarantine_dirs: list[str] = Field(default_factory=lambda: ["_shims"])
    require_remove_when: bool = True
    require_tag_on_setattr: bool = True
    require_tag_on_import_patch: bool = True


class GateConfig(BaseModel):
    """Stage 1 gate customization under `[tool.hypragent.gate]`."""

    model_config = ConfigDict(extra="forbid")

    skip: list[str] = Field(default_factory=list)
    frozen: bool = False
    timeout_seconds: StrictInt = Field(default=600, ge=1)
    max_output_bytes: StrictInt = Field(default=DEFAULT_OUTPUT_LIMIT, ge=1)
    commands: dict[str, list[str]] | None = Field(
        default=None,
        min_length=1,
        description="Use these named argv lists in place of the Stage 1 preset.",
    )

    @field_validator("commands")
    @classmethod
    def _validate_commands(
        cls, value: dict[str, list[str]] | None
    ) -> dict[str, list[str]] | None:
        seen: set[str] = set()
        for name, argv in (value or {}).items():
            if not name.strip() or name.strip() != name or name.lower() in seen:
                raise ValueError("Use distinct, non-blank names for gate commands.")
            seen.add(name.lower())
            if not argv or not argv[0].strip() or any("\0" in arg for arg in argv):
                raise ValueError(f"Invalid argv for gate command {name!r}.")
        return value


class HypragentConfig(BaseModel):
    """Top-level `hypragent` config loaded from `pyproject.toml` or `package.json`."""

    model_config = ConfigDict(extra="forbid")

    stacks: list[Stack] = Field(default_factory=default_stacks)
    web_framework: WebFramework | None = None
    web_dir: str = "."
    source_dirs: list[str] = Field(default_factory=list)
    ratchet_file: str = ".hypragent/ratchet.json"
    index: PackageIndexConfig | None = None
    vscode: VSCodeConfig = Field(default_factory=VSCodeConfig)
    commits: CommitsConfig = Field(default_factory=CommitsConfig)
    caps: CapsConfig = Field(default_factory=CapsConfig)
    boundaries: BoundariesConfig = Field(default_factory=BoundariesConfig)
    shims: ShimsConfig = Field(default_factory=ShimsConfig)
    gate: GateConfig = Field(default_factory=GateConfig)
    tests: TestsConfig = Field(default_factory=TestsConfig)
    verify: VerifyConfig = Field(default_factory=VerifyConfig)
    live: LiveConfig = Field(default_factory=LiveConfig)
    perf: PerfConfig = Field(default_factory=PerfConfig)

    @field_validator("ratchet_file")
    @classmethod
    def _validate_ratchet(cls, value: str) -> str:
        return validate_repo_relative_path(value, "ratchet_file")

    @field_validator("stacks")
    @classmethod
    def _validate_stacks(cls, value: list[Stack]) -> list[Stack]:
        if not value:
            raise ValueError("`stacks` must contain at least one stack.")
        deduped: list[Stack] = []
        for item in value:
            if item not in deduped:
                deduped.append(item)
        return deduped

    @field_validator("web_dir")
    @classmethod
    def _validate_web_dir(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or cleaned == ".":
            return "."
        return validate_repo_relative_path(cleaned, "web_dir", allow_dot=True)

    @field_validator("source_dirs")
    @classmethod
    def _validate_source_dirs(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            norm = validate_repo_relative_path(item, "source_dirs", allow_dot=True)
            if norm not in cleaned:
                cleaned.append(norm)
        return cleaned


def _load_package_json_config(package_json: Path) -> HypragentConfig:
    loaded = read_json_object(package_json)
    inferred_framework = detect_web_framework(loaded)
    raw_config = loaded.get("hypragent")
    if raw_config is None:
        return HypragentConfig(stacks=["typescript"], web_framework=inferred_framework)
    if not isinstance(raw_config, dict):
        raise ValueError(f'`"hypragent"` in {package_json} must be a JSON object.')

    merged = dict(raw_config)
    merged.setdefault("stacks", ["typescript"])
    if "web_framework" not in merged and inferred_framework is not None:
        merged["web_framework"] = inferred_framework
    try:
        return HypragentConfig.model_validate(merged)
    except ValidationError as exc:
        raise ValueError(_format_validation_error(str(package_json), exc)) from exc


def parse_pyproject_config(raw_toml: str, label: str) -> HypragentConfig:
    """Parse `[tool.hypragent]` directly from a TOML string."""
    try:
        parsed = tomllib.loads(raw_toml)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Failed to read {label}: {exc}") from exc

    tool_section = parsed.get("tool")
    if not isinstance(tool_section, dict):
        return HypragentConfig()
    raw_config = tool_section.get("hypragent")
    if raw_config is None:
        return HypragentConfig()
    if not isinstance(raw_config, dict):
        raise ValueError(f"[tool.hypragent] in {label} must be a TOML table.")
    try:
        return HypragentConfig.model_validate(raw_config)
    except ValidationError as exc:
        raise ValueError(
            _format_validation_error(f"[tool.hypragent] in {label}", exc)
        ) from exc


def _inspect_pyproject(pyproject_path: Path) -> tuple[bool, bool, str]:
    """Return `(has_hypragent_section, has_project_table, raw_text)`."""
    try:
        raw_toml = pyproject_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Failed to read {pyproject_path}: {exc}") from exc
    try:
        parsed = tomllib.loads(raw_toml)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Failed to read {pyproject_path}: {exc}") from exc
    tool_section = parsed.get("tool")
    has_hypr = isinstance(tool_section, dict) and "hypragent" in tool_section
    has_project = isinstance(parsed.get("project"), dict)
    return has_hypr, has_project, raw_toml


def _companion_owner(package: Path) -> Path:
    """Respect explicit package ownership and stop at Git boundaries."""
    if (package / ".git").exists() or "hypragent" in read_json_object(
        package / "package.json"
    ):
        return package
    for parent in package.parents:
        manifest = parent / "pyproject.toml"
        if manifest.is_file():
            has_config, _, raw = _inspect_pyproject(manifest)
            if has_config:
                cfg = parse_pyproject_config(raw, str(manifest))
                if has_typescript_stack(cfg.stacks) and parent / cfg.web_dir == package:
                    return parent
            break
        if (parent / ".git").exists():
            break
    return package


def resolve_project_root(start: Path) -> Path:
    """Walk upward from `start` to find `pyproject.toml`, `package.json`, or `.git`."""
    current = start.resolve()
    if current.is_file():
        current = current.parent
    fallback = current
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
        if (candidate / "package.json").is_file():
            return _companion_owner(candidate)
        if (candidate / ".git").exists():
            return candidate
    return fallback


def load_config(
    project_root: Path,
    *,
    prefer_package_json: bool = False,
) -> HypragentConfig:
    """Load `hypragent` config from `pyproject.toml` or `package.json`."""
    root = project_root.resolve()
    pyproject_path = root / "pyproject.toml"
    package_json = root / "package.json"

    if prefer_package_json and package_json.is_file():
        return _load_package_json_config(package_json)

    if pyproject_path.is_file():
        has_hypr, has_project, raw_toml = _inspect_pyproject(pyproject_path)
        if has_hypr:
            return parse_pyproject_config(raw_toml, str(pyproject_path))
        if package_json.is_file():
            pkg_data = read_json_object(package_json)
            if "hypragent" in pkg_data or not has_project:
                return _load_package_json_config(package_json)
        return parse_pyproject_config(raw_toml, str(pyproject_path))

    discovered = resolve_project_root(root)
    if package_json.is_file() and discovered == root:
        return _load_package_json_config(package_json)

    if discovered != root:
        return load_config(discovered, prefer_package_json=prefer_package_json)

    return HypragentConfig()


def detect_python_source_dirs(
    project_root: Path, *, include_tests: bool = True
) -> list[str]:
    """Detect Python source directories (`src/` or flat-layout package dirs)."""
    root = project_root.resolve()
    dirs: list[str] = []
    if (root / "src").is_dir():
        dirs.append("src")
    elif root.is_dir():
        dirs.extend(
            child.name
            for child in sorted(root.iterdir())
            if child.is_dir()
            and not child.name.startswith(".")
            and child.name not in IGNORED_SCAN_DIRS
            and child.name != "tests"
            and (child / "__init__.py").is_file()
        )
    if include_tests and (root / "tests").is_dir():
        dirs.append("tests")
    return dirs


def is_test_file(path: Path) -> bool:
    """Identify tests by project-relative path across all scanners."""
    return (
        "tests" in path.parts[:-1]
        or path.match("test_*.py")
        or path.match("*_test.py")
        or path.name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
    )


def scan_project_files(
    root: Path, base: Path, suffixes: tuple[str, ...], *, case_sensitive: bool = True
) -> list[Path]:
    """Prune ignored trees before traversal and sort only matching files."""
    if (
        IGNORED_SCAN_DIRS.intersection(base.relative_to(root).parts)
        or not base.is_dir()
    ):
        return []
    found: list[Path] = []
    for folder, directories, files in base.walk():
        directories[:] = [d for d in directories if d not in IGNORED_SCAN_DIRS]
        for name in files:
            path = folder / name
            suffix = path.suffix if case_sensitive else path.suffix.lower()
            if suffix in suffixes and path.is_file():
                found.append(path)
    return sorted(found)


def _auto_detect_scan_targets(
    root: Path, config: HypragentConfig, *, include_tests: bool
) -> tuple[list[Path], list[Path]]:
    scan_dirs: list[Path] = []
    extra_files: list[Path] = []
    if "python" in config.stacks:
        py_dirs = detect_python_source_dirs(root, include_tests=include_tests)
        scan_dirs.extend(root / rel for rel in py_dirs)
        if root.is_dir():
            extra_files.extend(
                p for p in sorted(root.iterdir()) if p.is_file() and p.suffix == ".py"
            )
    if has_typescript_stack(config.stacks):
        ts_base = root if config.web_dir == "." else root / config.web_dir
        if (ts_base / "src").is_dir():
            scan_dirs.append(ts_base / "src")
        else:
            ts_dirs = [
                ts_base / name
                for name in ("lib", "app", "packages")
                if (ts_base / name).is_dir()
            ]
            if ts_dirs:
                scan_dirs.extend(ts_dirs)
            elif ts_base.is_dir():
                extra_files.extend(
                    p
                    for p in sorted(ts_base.iterdir())
                    if p.is_file() and p.suffix in (".ts", ".tsx", ".svelte")
                )
        if include_tests and (ts_base / "tests").is_dir():
            scan_dirs.append(ts_base / "tests")
    return scan_dirs, extra_files


def discover_source_files(
    project_root: Path,
    config: HypragentConfig,
    *,
    include_tests: bool = False,
) -> list[Path]:
    """Discover source (and optionally test) files honoring `source_dirs` & layout."""
    root = project_root.resolve()
    if config.source_dirs:
        scan_dirs = [root if rel == "." else root / rel for rel in config.source_dirs]
        if (
            include_tests
            and (root / "tests").is_dir()
            and root not in scan_dirs
            and (root / "tests") not in scan_dirs
        ):
            scan_dirs.append(root / "tests")
        extra_files: list[Path] = []
    else:
        scan_dirs, extra_files = _auto_detect_scan_targets(
            root, config, include_tests=include_tests
        )

    seen: set[Path] = set()
    files: list[Path] = []
    for directory in scan_dirs:
        for path in scan_project_files(root, directory, _CODE_SUFFIXES):
            if path not in seen:
                seen.add(path)
                files.append(path)
    for path in extra_files:
        if path not in seen:
            seen.add(path)
            files.append(path)
    return [p for p in files if include_tests or not is_test_file(p.relative_to(root))]
