"""Declarative config sub-models for Stages 1-4 checks."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    field_validator,
    model_validator,
)

LiveTargetKind = Literal["cli", "api", "web", "command"]
LiveTier = Literal["tier1", "tier2"]
LiveHttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]


def validate_repo_relative_path(
    value: str,
    field_name: str,
    *,
    allow_dot: bool = False,
) -> str:
    """Validate that a configured path stays strictly inside the repository root."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"`{field_name}` must not be empty.")
    if cleaned == ".":
        if allow_dot:
            return "."
        raise ValueError(f"`{field_name}` must name a specific relative path.")
    path = Path(cleaned)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(
            f"`{field_name}` must be a relative path inside the repository: {value!r}."
        )
    normalized = path.as_posix()
    while normalized.startswith("./"):
        normalized = normalized.removeprefix("./")
    if not normalized or normalized == ".":
        if allow_dot:
            return "."
        raise ValueError(f"`{field_name}` must name a specific relative path.")
    return normalized


class TestsConfig(BaseModel):
    """Stage 1 test-signal hygiene settings under `[tool.hypragent.tests]`."""

    __test__: ClassVar[bool] = False
    model_config = ConfigDict(extra="forbid")

    forbid_sleep: bool = True
    forbid_source_scraping: bool = True
    max_test_duration_ms: StrictInt | None = None

    @field_validator("max_test_duration_ms")
    @classmethod
    def _validate_duration(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("`max_test_duration_ms` must be >= 1 (or null).")
        return value


class VerifyTarget(BaseModel):
    """One formal verification artifact or checker under `[tool.hypragent.verify]`."""

    model_config = ConfigDict(extra="forbid")

    name: str
    spec: str
    covers: list[str] = Field(default_factory=list)
    command: list[str] = Field(default_factory=list)
    timeout_seconds: StrictInt = 120

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("`name` must not be empty.")
        return cleaned

    @field_validator("spec")
    @classmethod
    def _validate_spec(cls, value: str) -> str:
        return validate_repo_relative_path(value, "spec")

    @field_validator("covers")
    @classmethod
    def _validate_covers(cls, value: list[str]) -> list[str]:
        return [validate_repo_relative_path(item, "covers") for item in value]

    @field_validator("timeout_seconds")
    @classmethod
    def _validate_timeout(cls, value: int) -> int:
        if value < 1:
            raise ValueError("`timeout_seconds` must be >= 1.")
        return value


class VerifyConfig(BaseModel):
    """Stage 2 formal verification & sync-drift config (`[tool.hypragent.verify]`)."""

    model_config = ConfigDict(extra="forbid")

    targets: list[VerifyTarget] = Field(default_factory=list)
    scan_dirs: list[str] = Field(default_factory=lambda: ["specs", "formal", "models"])
    fail_on_uncommitted_drift: bool = True

    @field_validator("scan_dirs")
    @classmethod
    def _validate_scan_dirs(cls, value: list[str]) -> list[str]:
        return [validate_repo_relative_path(item, "scan_dirs") for item in value]


class LiveSmokeTarget(BaseModel):
    """One deterministic Stage 3 live smoke check under `[tool.hypragent.live]`."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    kind: LiveTargetKind = "command"
    command: list[str]
    cwd: str = "."
    ready_url: str | None = None
    method: LiveHttpMethod = "GET"
    request_json: dict[str, object] | list[object] | None = None
    expect_status: StrictInt = 200
    env: dict[str, str] = Field(default_factory=dict)
    expect_exit_code: StrictInt = Field(default=0, ge=0, le=255)
    expect_stdout: str | None = None
    expect_stdout_exact: str | None = None
    expect_json_contains: dict[str, JsonValue] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Require these fields in a single UTF-8 JSON object on stdout or in "
            "the HTTP body. Extra object keys are allowed. Array order and length "
            "must match."
        ),
    )
    expect_stderr: str | None = None
    expect_stderr_exact: str | None = None
    forbid_stdout: list[str] = Field(default_factory=list)
    forbid_stderr: list[str] = Field(default_factory=list)
    timeout_seconds: StrictInt = 30
    tier: LiveTier = "tier2"
    uncovered_layers: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("`name` must not be empty.")
        return cleaned

    @field_validator("command")
    @classmethod
    def _validate_command(cls, value: list[str]) -> list[str]:
        if not value or any(not part.strip() for part in value):
            raise ValueError("`command` must be a non-empty argv list.")
        return value

    @field_validator("cwd")
    @classmethod
    def _validate_cwd(cls, value: str) -> str:
        return validate_repo_relative_path(value, "cwd", allow_dot=True)

    @field_validator("timeout_seconds")
    @classmethod
    def _validate_timeout(cls, value: int) -> int:
        if value < 1:
            raise ValueError("`timeout_seconds` must be >= 1.")
        return value

    @model_validator(mode="after")
    def _validate_expectations(self) -> LiveSmokeTarget:
        for key, value in self.env.items():
            if not key or "=" in key or "\x00" in key or "\x00" in value:
                raise ValueError("Invalid live environment name or value.")
        modes = (
            self.expect_stdout,
            self.expect_stdout_exact,
            self.expect_json_contains,
        )
        if sum(value is not None for value in modes) > 1:
            raise ValueError(
                "Choose expect_stdout, expect_stdout_exact or expect_json_contains."
            )
        if self.expect_stderr is not None and self.expect_stderr_exact is not None:
            raise ValueError("Choose either expect_stderr or expect_stderr_exact.")
        if "" in self.forbid_stdout or "" in self.forbid_stderr:
            raise ValueError("Forbidden strings cannot be empty.")
        return self

    @model_validator(mode="after")
    def _validate_server_target(self) -> LiveSmokeTarget:
        if self.kind in {"api", "web"}:
            if (
                self.expect_exit_code
                or self.expect_stderr is not None
                or self.expect_stderr_exact is not None
                or self.forbid_stderr
            ):
                raise ValueError(
                    "Exit code and stderr checks require a command or CLI."
                )
            if self.ready_url is None or not self.ready_url.strip():
                raise ValueError(
                    f"`ready_url` is required for `{self.kind}` live target "
                    f"`{self.name}`."
                )
            if self.method == "GET" and self.request_json is not None:
                raise ValueError(
                    f"`request_json` on live target `{self.name}` requires a "
                    "non-GET HTTP `method` (e.g. `POST`)."
                )
        elif self.ready_url is not None or self.expect_status != 200:
            raise ValueError(
                "ready_url and expect_status require an API or web target."
            )
        elif self.method != "GET" or self.request_json is not None:
            raise ValueError(
                f"`method` and `request_json` are only supported for `api`/`web` "
                f"live targets, not `{self.kind}` (`{self.name}`)."
            )
        return self


class LiveConfig(BaseModel):
    """Stage 3 deterministic live smoke settings under `[tool.hypragent.live]`."""

    model_config = ConfigDict(extra="forbid")

    targets: list[LiveSmokeTarget] = Field(default_factory=list)
    artifacts_dir: str = ".hypragent/live"

    @field_validator("artifacts_dir")
    @classmethod
    def _validate_artifacts_dir(cls, value: str) -> str:
        return validate_repo_relative_path(value, "artifacts_dir")


class ImportBudgetRule(BaseModel):
    """Deterministic `sys.modules` lazy-import budget under `[tool.hypragent.perf]`."""

    model_config = ConfigDict(extra="forbid")

    name: str
    timeout_seconds: StrictInt = Field(default=30, ge=1)
    import_module: str | None = None
    cli_callable: str | None = None
    cli_args: list[str] = Field(default_factory=lambda: ["--help"])
    forbid: list[str]

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("`name` must not be empty.")
        return cleaned

    @field_validator("forbid")
    @classmethod
    def _validate_forbid(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("`forbid` must list at least one module name.")
        return value

    @model_validator(mode="after")
    def _validate_entry(self) -> ImportBudgetRule:
        has_mod = self.import_module is not None and self.import_module.strip() != ""
        has_cli = self.cli_callable is not None and self.cli_callable.strip() != ""
        if has_mod == has_cli:
            raise ValueError(
                f"Import budget `{self.name}` must set exactly one of "
                "`import_module` or `cli_callable`."
            )
        if has_cli and ":" not in (self.cli_callable or ""):
            raise ValueError(
                f"`cli_callable` for `{self.name}` must use `module:attr` syntax."
            )
        return self


class PerfBenchmark(BaseModel):
    """One repeatable offline benchmark under `[tool.hypragent.perf]`."""

    model_config = ConfigDict(extra="forbid")

    name: str
    command: list[str]
    cwd: str = "."
    timeout_seconds: StrictInt = Field(default=60, ge=1)
    runs: StrictInt = 5
    warmup: StrictInt = 1
    max_ms: float | None = Field(default=None, allow_inf_nan=False)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("`name` must not be empty.")
        return cleaned

    @field_validator("command")
    @classmethod
    def _validate_command(cls, value: list[str]) -> list[str]:
        if not value or any(not part.strip() for part in value):
            raise ValueError("`command` must be a non-empty argv list.")
        return value

    @field_validator("cwd")
    @classmethod
    def _validate_cwd(cls, value: str) -> str:
        return validate_repo_relative_path(value, "cwd", allow_dot=True)

    @field_validator("runs")
    @classmethod
    def _validate_runs(cls, value: int) -> int:
        if value < 1:
            raise ValueError("`runs` must be >= 1.")
        return value

    @field_validator("warmup")
    @classmethod
    def _validate_warmup(cls, value: int) -> int:
        if value < 0:
            raise ValueError("`warmup` must be >= 0.")
        return value

    @field_validator("max_ms")
    @classmethod
    def _validate_max_ms(cls, value: float | None) -> float | None:
        if value is not None and value <= 0:
            raise ValueError("`max_ms` must be > 0 (or null).")
        return value


class PerfConfig(BaseModel):
    """Stage 4 performance budgets and baseline diffing (`[tool.hypragent.perf]`)."""

    model_config = ConfigDict(extra="forbid")

    baseline_file: str = ".hypragent/perf-baseline.json"
    import_budgets: list[ImportBudgetRule] = Field(default_factory=list)
    benchmarks: list[PerfBenchmark] = Field(default_factory=list)
    max_bundle_kb: float | None = Field(default=None, allow_inf_nan=False)
    max_bundle_gzip_kb: float | None = Field(default=None, allow_inf_nan=False)
    max_regression_pct: float = Field(default=20.0, allow_inf_nan=False)
    min_regression_ms: float = Field(default=50.0, allow_inf_nan=False)

    @field_validator("baseline_file")
    @classmethod
    def _validate_baseline_file(cls, value: str) -> str:
        return validate_repo_relative_path(value, "baseline_file")

    @field_validator("max_bundle_kb", "max_bundle_gzip_kb")
    @classmethod
    def _validate_bundle_cap(cls, value: float | None) -> float | None:
        if value is not None and value <= 0:
            raise ValueError("Bundle size ceilings must be > 0 (or null).")
        return value

    @field_validator("max_regression_pct", "min_regression_ms")
    @classmethod
    def _validate_regression_thresholds(cls, value: float) -> float:
        if value < 0:
            raise ValueError("Regression thresholds must be >= 0.")
        return value
