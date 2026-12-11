"""Schema validation tests for Stages 1-4 config models."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from hypragent.config import (
    CapsConfig,
    CommitsConfig,
    ImportBudgetRule,
    LiveConfig,
    LiveSmokeTarget,
    PerfBenchmark,
    PerfConfig,
    SkillsConfig,
    TestsConfig,
    VerifyConfig,
    VerifyTarget,
    parse_pyproject_config,
    validate_repo_relative_path,
)


def test_stage_config_roundtrip_from_pyproject_toml() -> None:
    raw = """
[tool.hypragent]
stacks = ["python", "typescript"]

[tool.hypragent.tests]
forbid_sleep = true
forbid_source_scraping = true
max_test_duration_ms = 2500

[tool.hypragent.verify]
scan_dirs = ["specs", "formal"]
fail_on_uncommitted_drift = true

[[tool.hypragent.verify.targets]]
name = "lock-spec"
spec = "specs/lock.qnt"
covers = ["src/app/lock.py"]
command = ["quint", "verify", "specs/lock.qnt"]
timeout_seconds = 90

[tool.hypragent.live]
artifacts_dir = ".hypragent/live"

[[tool.hypragent.live.targets]]
name = "health"
kind = "api"
command = ["python", "-m", "http.server", "{port}"]
cwd = "."
ready_url = "http://127.0.0.1:{port}/health"
expect_status = 200
expect_stdout = "ok"
timeout_seconds = 15
tier = "tier2"
uncovered_layers = ["real TLS termination"]

[tool.hypragent.perf]
baseline_file = ".hypragent/perf-baseline.json"
max_bundle_kb = 250.0
max_bundle_gzip_kb = 80.0
max_regression_pct = 15.0
min_regression_ms = 40.0

[[tool.hypragent.perf.import_budgets]]
name = "leaf"
import_module = "hypragent"
forbid = ["typer", "rich"]

[[tool.hypragent.perf.import_budgets]]
name = "cli-help"
cli_callable = "hypragent.cli:app"
cli_args = ["--help"]
forbid = ["pydantic"]

[[tool.hypragent.perf.benchmarks]]
name = "version"
command = ["python", "-c", "print(1)"]
cwd = "."
runs = 3
warmup = 1
max_ms = 500.0

[tool.hypragent.skills]
target_dir = ".agents/skills"
enabled = ["live-qa", "formal-verify", "perf-profile"]
"""
    cfg = parse_pyproject_config(raw, "pyproject.toml")
    assert cfg.tests.forbid_sleep is True
    assert cfg.tests.forbid_source_scraping is True
    assert cfg.tests.max_test_duration_ms == 2500
    assert cfg.tests == TestsConfig(
        forbid_sleep=True,
        forbid_source_scraping=True,
        max_test_duration_ms=2500,
    )

    assert cfg.verify.scan_dirs == ["specs", "formal"]
    assert cfg.verify.fail_on_uncommitted_drift is True
    vtarget = cfg.verify.targets[0]
    assert (vtarget.name, vtarget.spec, vtarget.covers, vtarget.command) == (
        "lock-spec",
        "specs/lock.qnt",
        ["src/app/lock.py"],
        ["quint", "verify", "specs/lock.qnt"],
    )
    assert vtarget.timeout_seconds == 90
    assert cfg.verify == VerifyConfig(
        targets=[VerifyTarget(**vtarget.model_dump())],
        scan_dirs=["specs", "formal"],
        fail_on_uncommitted_drift=True,
    )

    assert cfg.live.artifacts_dir == ".hypragent/live"
    ltarget = cfg.live.targets[0]
    assert (
        ltarget.name,
        ltarget.kind,
        ltarget.cwd,
        ltarget.ready_url,
        ltarget.expect_status,
        ltarget.expect_stdout,
        ltarget.timeout_seconds,
        ltarget.tier,
        ltarget.uncovered_layers,
    ) == (
        "health",
        "api",
        ".",
        "http://127.0.0.1:{port}/health",
        200,
        "ok",
        15,
        "tier2",
        ["real TLS termination"],
    )
    assert cfg.live == LiveConfig(
        targets=[LiveSmokeTarget(**ltarget.model_dump())],
        artifacts_dir=".hypragent/live",
    )

    assert (
        cfg.perf.baseline_file,
        cfg.perf.max_bundle_kb,
        cfg.perf.max_bundle_gzip_kb,
        cfg.perf.max_regression_pct,
        cfg.perf.min_regression_ms,
    ) == (".hypragent/perf-baseline.json", 250.0, 80.0, 15.0, 40.0)
    assert cfg.perf.import_budgets[1].cli_args == ["--help"]
    bench = cfg.perf.benchmarks[0]
    assert (bench.runs, bench.warmup, bench.max_ms) == (3, 1, 500.0)
    assert cfg.perf == PerfConfig(
        baseline_file=".hypragent/perf-baseline.json",
        import_budgets=[
            ImportBudgetRule(
                name="leaf",
                import_module="hypragent",
                forbid=["typer", "rich"],
            ),
            ImportBudgetRule(
                name="cli-help",
                cli_callable="hypragent.cli:app",
                cli_args=["--help"],
                forbid=["pydantic"],
            ),
        ],
        benchmarks=[PerfBenchmark(**bench.model_dump())],
        max_bundle_kb=250.0,
        max_bundle_gzip_kb=80.0,
        max_regression_pct=15.0,
        min_regression_ms=40.0,
    )

    assert cfg.skills == SkillsConfig(
        target_dir=".agents/skills",
        enabled=["live-qa", "formal-verify", "perf-profile"],
    )


def test_stage_config_rejects_path_traversal_and_invalid_rules() -> None:
    with pytest.raises(ValueError, match="relative path inside the repository"):
        validate_repo_relative_path("../escape", "spec")
    with pytest.raises(ValueError, match="must set exactly one"):
        ImportBudgetRule(name="bad", forbid=["typer"])
    with pytest.raises(ValueError, match="module:attr"):
        ImportBudgetRule(name="bad", cli_callable="not_a_callable", forbid=["typer"])
    with pytest.raises(ValueError, match="ready_url"):
        LiveSmokeTarget(name="api", kind="api", command=["uvicorn", "app:app"])
    with pytest.raises(ValueError, match="non-GET"):
        LiveSmokeTarget(
            name="api-get-body",
            kind="api",
            command=["uvicorn", "app:app"],
            ready_url="http://127.0.0.1:{port}/health",
            request_json={"a": 1},
        )
    with pytest.raises(ValueError, match="only supported for `api`/`web`"):
        LiveSmokeTarget(
            name="cli-post",
            kind="cli",
            command=["echo", "hi"],
            method="POST",
        )
    post_target = LiveSmokeTarget(
        name="api-post",
        kind="api",
        command=["uvicorn", "app:app"],
        ready_url="http://127.0.0.1:{port}/items",
        method="POST",
        request_json={"entries": []},
    )
    assert post_target.method == "POST"
    assert post_target.request_json == {"entries": []}


@given(flag=st.booleans())
def test_numeric_config_fields_reject_booleans(flag: bool) -> None:
    """StrictInt fields never silently coerce `True`/`False` to `1`/`0`."""
    with pytest.raises(ValidationError):
        PerfBenchmark.model_validate(
            {"name": "b", "command": ["echo", "ok"], "runs": flag}
        )
    with pytest.raises(ValidationError):
        PerfBenchmark.model_validate(
            {"name": "b", "command": ["echo", "ok"], "warmup": flag}
        )
    with pytest.raises(ValidationError):
        CapsConfig.model_validate({"file_loc": flag})
    with pytest.raises(ValidationError):
        CommitsConfig.model_validate({"max_header_length": flag})
    with pytest.raises(ValidationError):
        TestsConfig.model_validate({"max_test_duration_ms": flag})
    with pytest.raises(ValidationError):
        VerifyTarget.model_validate(
            {"name": "v", "spec": "specs/a.qnt", "timeout_seconds": flag}
        )


@pytest.mark.parametrize("bad_float", [float("nan"), float("inf"), float("-inf")])
def test_perf_float_thresholds_reject_non_finite_values(bad_float: float) -> None:
    """Non-finite float thresholds cannot silently bypass perf comparisons."""
    with pytest.raises(ValidationError):
        PerfBenchmark.model_validate(
            {"name": "b", "command": ["echo", "ok"], "max_ms": bad_float}
        )
    for field in (
        "max_bundle_kb",
        "max_bundle_gzip_kb",
        "max_regression_pct",
        "min_regression_ms",
    ):
        with pytest.raises(ValidationError):
            PerfConfig.model_validate({field: bad_float})


def test_schema_cli_outputs_valid_hypragent_json_schema() -> None:
    import json

    from typer.testing import CliRunner

    from hypragent.cli import app

    res = CliRunner().invoke(app, ["schema"])
    assert res.exit_code == 0, res.output
    schema = json.loads(res.stdout)
    assert schema["title"] == "HypragentConfig"
    props = schema["properties"]
    assert {"stacks", "boundaries", "verify", "live", "perf"}.issubset(props)
    live_defs = schema["$defs"]["LiveSmokeTarget"]["properties"]
    assert {"method", "request_json"}.issubset(live_defs)
