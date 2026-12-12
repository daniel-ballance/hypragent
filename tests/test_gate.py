"""End-to-end evidence and coverage contracts for the gate."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import HypragentConfig, TestsConfig
from hypragent.gate import run_pipeline_gate
from hypragent.steps import pipeline_steps, stage1_steps
from hypragent.templates.ci import render_ci_workflow, render_ts_ci_workflow

runner = CliRunner()


def test_gate_reports_explicit_and_implicit_skips(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.hypragent.gate]\nskip=["live"]\n')
    args = ["gate", str(tmp_path), "--from-stage", "2", "--through", "4"]
    res = runner.invoke(app, args)
    assert res.exit_code == 1
    assert "PASS" not in res.output
    assert "3 skipped" in res.output
    assert "no checks ran" in res.output
    result = json.loads(runner.invoke(app, [*args, "--json"]).stdout)
    assert result["project_root"] == str(tmp_path)
    assert [step["status"] for step in result["steps"]] == ["skip"] * 3
    assert "gate.skip" in result["steps"][1]["summary"]


def test_live_gate_preserves_diagnostics_and_evidence(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.hypragent.live.targets]]\nname="probe"\n'
        f"command={json.dumps([sys.executable, '-c', 'raise SystemExit(1)'])}\n"
        'uncovered_layers=["installed wheel"]\n'
    )
    args = ["gate", str(tmp_path), "--from-stage", "3", "--through", "3"]
    res = runner.invoke(app, [*args, "--json"])
    assert res.exit_code == 1
    step = json.loads(res.stdout)["steps"][0]
    assert step["status"] == "fail"
    assert step["diagnostics"][0]["rule"] == "live:command-failed"
    assert step["diagnostics"][0]["hint"] in step["output"]
    assert step["evidence"]["uncovered_layers"] == ["installed wheel"]
    assert (tmp_path / step["evidence"]["artifacts"][0]).is_file()


def test_offline_gate_rejects_missing_and_incomplete_lock(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies=["my_pkg"]\n')

    def check() -> str:
        res = run_pipeline_gate(
            tmp_path, HypragentConfig(), from_stage=0, through_stage=0
        )
        return res.steps[0].output

    assert "Missing uv.lock" in check()
    lock = tmp_path / "uv.lock"
    lock.write_text("version=1\n")
    assert "my-pkg" in check()
    lock.write_text('[[package]]\nname="my-pkg"\nversion="1.0"\n')
    assert check() == ""
    (tmp_path / "patch.py").write_text("# SHIM(old): patch\n")
    assert "SHIM(old)" in check()


def test_gate_runs_pytest_once_and_enforces_duration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "PATH", f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    )
    (tmp_path / "pyproject.toml").write_text("[tool.hypragent]\n")
    (tmp_path / "test_slow.py").write_text(
        "from pathlib import Path\nimport time\n"
        "def test_slow():\n"
        "    with Path('runs').open('a') as f:\n        f.write('X')\n"
        "    time.sleep(0.04)\n"
    )
    config = HypragentConfig(tests=TestsConfig(max_test_duration_ms=5))
    config.gate.skip = [s.name for s in stage1_steps(config) if s.name != "pytest"]
    result = run_pipeline_gate(tmp_path, config)
    assert result.failed_step == "pytest"
    assert result.steps[-1].diagnostics[0].rule == "tests:slow-test"
    assert (tmp_path / "runs").read_text() == "X"


def test_full_stack_runs_fast_checks_first_and_native_tests(tmp_path: Path) -> None:
    cfg = HypragentConfig(stacks=["python", "typescript", "rust-pyo3"], web_dir="web")
    steps = pipeline_steps(cfg, include_sync=True, from_stage=0, project_root=tmp_path)
    names = [step.name for step in steps]
    assert names[:3] == ["uv sync", "web: pnpm install", "deps"]
    for name in ("pytest", "cargo test", "web: pnpm build"):
        assert names.index("hygiene") < names.index(name)
    assert steps[-1].skip_reason == "Outside a Git worktree."


def test_gate_checks_staged_whitespace(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "file.txt").write_text("trailing  \n")
    subprocess.run(["git", "add", "file.txt"], cwd=tmp_path, check=True)
    cfg = HypragentConfig()
    cfg.gate.skip = [s.name for s in stage1_steps(cfg) if not s.name.startswith("git")]
    assert run_pipeline_gate(tmp_path, cfg).failed_step == "git diff --cached --check"


def test_generated_workflows_pin_the_verifier_and_check_the_pr() -> None:
    for workflow in (render_ci_workflow(), render_ts_ci_workflow()):
        assert re.search(r"hypragent\.git@[0-9a-f]{40}\n", workflow)
        assert "run: hypragent gate --full\n" in workflow
        assert 'git diff --check "$BASE_REF"...HEAD' in workflow
        assert ".hypragent/ratchet.json" in workflow


def test_setup_alone_cannot_pass_the_gate(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.hypragent]\n")
    cfg = HypragentConfig()
    cfg.gate.skip = [step.name for step in stage1_steps(cfg)]
    result = run_pipeline_gate(tmp_path, cfg, include_sync=True)
    assert result.steps[0].name == "uv sync"
    assert result.steps[0].status == "pass"
    assert result.failed_step == "no checks ran"
