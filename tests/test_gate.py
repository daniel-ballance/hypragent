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


def test_plan_uses_real_registry_without_running_setup_or_targets(
    tmp_path: Path,
) -> None:
    child = tmp_path / "web"
    child.mkdir()
    (child / "package.json").write_text("{}")
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "order.qnt").touch()
    command = [sys.executable, "-c", "from pathlib import Path; Path('ran').touch()"]
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent]\nstacks=["python","typescript"]\nweb_dir="web"\n'
        '[tool.hypragent.gate]\nskip=["ruff check"]\n'
        '[[tool.hypragent.verify.targets]]\nname="proof"\nspec="proof.txt"\n'
        f"command={json.dumps(command)}\n"
        '[[tool.hypragent.live.targets]]\nname="probe"\nkind="cli"\n'
        'env={TEST="private value"}\n'
        f"command={json.dumps(command)}\n"
        "[tool.hypragent.perf]\nmax_bundle_kb=42\n"
        '[[tool.hypragent.perf.benchmarks]]\nname="startup"\n'
        f"command={json.dumps(command)}\n"
    )
    before = set(tmp_path.rglob("*"))
    args = ["gate", str(child), "--full", "--sync", "--plan"]
    res = runner.invoke(app, [*args, "--json"])
    assert res.exit_code == 0, res.output
    assert "private value" not in res.stdout
    plan = json.loads(res.stdout)
    assert plan["mode"] == "plan" and "ok" not in plan
    assert plan["project_root"] == str(tmp_path)
    assert plan["stacks"] == ["python", "typescript"]
    cfg = HypragentConfig(stacks=["python", "typescript"], web_dir="web")
    registry = pipeline_steps(
        cfg, from_stage=0, through_stage=4, include_sync=True, project_root=tmp_path
    )
    assert [s["command"] for s in plan["steps"]] == [
        s.shell_command() for s in registry
    ]
    steps = {s["name"]: s for s in plan["steps"]}
    assert steps["uv sync"]["setup"] and steps["web: pnpm install"]["setup"]
    assert "gate.skip" in steps["ruff check"]["skip_reason"]
    assert steps["tests"]["skip_reason"]
    assert steps["verify"]["targets"] == [
        {"name": "proof", "kind": "checker"},
        {"name": "specs/order.qnt", "kind": "drift-only"},
    ]
    assert steps["live"]["targets"] == [{"name": "probe", "kind": "cli"}]
    assert steps["perf"]["targets"] == [
        {"name": "web/dist", "kind": "bundle"},
        {"name": "startup", "kind": "benchmark"},
    ]
    human = runner.invoke(app, args)
    assert human.exit_code == 0 and "no checks run" in human.stdout
    assert "probe (cli)" in human.stdout and "PASS" not in human.stdout
    assert set(tmp_path.rglob("*")) == before


def test_plan_and_run_agree_on_empty_and_disabled_stages(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"hypragent":{"gate":{"skip":["live"]}}}')
    args = ["gate", str(tmp_path), "--from-stage", "2", "--through", "4", "--compact"]
    plan = json.loads(runner.invoke(app, [*args, "--plan"]).stdout)
    run = runner.invoke(app, args)
    assert run.exit_code == 1
    result = json.loads(run.stdout)
    assert result["failed_step"] == "no checks ran"
    assert result["not_run"] == []
    assert [s["summary"] for s in result["steps"]] == [
        s["skip_reason"] for s in plan["steps"]
    ]


def test_compact_and_full_report_share_one_execution(tmp_path: Path) -> None:
    cmd = [
        sys.executable,
        "-c",
        "from pathlib import Path; Path('runs').open('a').write('X'); print('oops')",
    ]
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.hypragent.live.targets]]\nname="invoice"\n'
        f"command={json.dumps(cmd)}\n"
        'expect_json_contains={paid=true}\nuncovered_layers=["dashboard"]\n'
    )
    path = tmp_path / "artifacts" / "gate.json"
    args = ["gate", str(tmp_path), "--from-stage", "2", "--through", "4"]
    res = runner.invoke(app, [*args, "--compact", "--report", str(path)])
    assert res.exit_code == 1 and not res.stderr
    assert (tmp_path / "runs").read_text() == "X"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    compact, full = json.loads(res.stdout), json.loads(path.read_text())
    assert compact["compact"] is True
    for result in (compact, full):
        assert not result["ok"] and result["failed_step"] == "live"
        assert result["not_run"] == ["perf"]
        assert [s["status"] for s in result["steps"]] == ["skip", "fail"]
        live = result["steps"][1]
        assert live["command"] == "hypragent live"
        assert live["diagnostics"][0]["rule"] == "live:invalid-json"
        assert live["evidence"]["uncovered_layers"] == ["dashboard"]
        target = live["evidence"]["targets"][0]
        assert target["name"] == "invoice" and not target["ok"]
        assert "oops" in (tmp_path / target["artifact_path"]).read_text()
    assert "output" not in compact["steps"][1]
    assert "oops" not in res.stdout
    assert "oops" in full["steps"][1]["evidence"]["targets"][0]["command"]


def test_no_fail_fast_keeps_step_errors_and_continues(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.hypragent.live.targets]]\nname="works"\n'
        f"command={json.dumps([sys.executable, '-c', 'pass'])}\n"
    )
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "bad.qnt").write_text("// Covers: ../outside.py\n")
    args = ["gate", str(tmp_path), "--from-stage", "2", "--through", "4", "--json"]
    early = runner.invoke(app, args)
    assert early.exit_code == 1
    assert json.loads(early.stdout)["not_run"] == ["live", "perf"]
    assert not (tmp_path / ".hypragent").exists()
    res = runner.invoke(app, [*args, "--no-fail-fast"])
    assert res.exit_code == 1
    result = json.loads(res.stdout)
    assert result["not_run"] == [] and result["failed_step"] == "verify"
    assert [s["status"] for s in result["steps"]] == ["fail", "pass", "skip"]
    assert result["steps"][0]["diagnostics"][0]["rule"] == "gate:step-error"


@pytest.mark.skipif(os.name != "posix", reason="Temporary executable uses a shebang")
def test_verbose_step_output_is_bounded_only_in_compact_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shim = tmp_path / "uv"
    shim.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "sys.stdout.buffer.write(b'head\\xff' + b'x'*20000 + b'tail')\n"
        "sys.exit(7 if 'pytest' in sys.argv else 0)\n"
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    skip = [
        s.name
        for s in stage1_steps(HypragentConfig())
        if s.name not in {"ruff check", "pytest"}
    ]
    (tmp_path / "pyproject.toml").write_text(
        f"[tool.hypragent.gate]\nskip={json.dumps(skip)}\n"
    )
    path = tmp_path / "report.json"
    res = runner.invoke(
        app, ["gate", str(tmp_path), "--compact", "--report", str(path)]
    )
    assert res.exit_code == 1
    lite = {s["name"]: s for s in json.loads(res.stdout)["steps"]}
    full = {s["name"]: s for s in json.loads(path.read_text())["steps"]}
    assert lite["ruff check"]["status"] == "pass" and "output" not in lite["ruff check"]
    assert len(full["ruff check"]["output"]) > 20000
    failure = lite["pytest"]
    assert failure["exit_code"] == 7 and failure["output_truncated"]
    assert failure["output"].startswith("head�") and failure["output"].endswith("tail")
    assert len(failure["output"]) <= 4000
    assert len(full["pytest"]["output"]) > 20000


def test_gate_rejects_report_with_preview_and_handles_missing_project(
    tmp_path: Path,
) -> None:
    path = tmp_path / "report.json"
    for args in (
        [str(tmp_path), "--plan", "--report", str(path)],
        [str(tmp_path / "missing")],
        [str(tmp_path), "--from-stage", "9"],
        [str(tmp_path), "--through", "bad"],
        [str(tmp_path), "--from-stage", "2", "--through", "1"],
    ):
        res = runner.invoke(app, ["gate", *args, "--compact"])
        assert res.exit_code == 2
        assert json.loads(res.stdout)["ok"] is False
    assert not path.exists()


@pytest.mark.parametrize(
    ("names", "skip", "stages", "error"),
    [
        ([], False, ["--full"], "missing"),
        (["example"], True, ["--full"], "gate.skip"),
        (["example"], False, [], "Stage 3"),
        (["example", "example"], False, ["--full"], "2 definitions"),
    ],
)
def test_required_live_is_checked_before_sync_or_checks(
    tmp_path: Path, names: list[str], skip: bool, stages: list[str], error: str
) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "hypragent": {
                    "gate": {"skip": ["live"] if skip else []},
                    "live": {
                        "targets": [{"name": n, "command": ["false"]} for n in names]
                    },
                }
            }
        )
    )
    args = [
        "gate",
        str(tmp_path),
        *stages,
        "--require-live",
        "example",
        "--sync",
        "--compact",
    ]
    for extra in ([], ["--plan"]):
        res = runner.invoke(app, [*args, *extra])
        assert res.exit_code == 2, res.output
        payload = json.loads(res.stdout)
        assert not payload["ok"] and error in payload["error"]
        assert [p.name for p in tmp_path.iterdir()] == ["package.json"]


def test_requiring_live_targets_preserves_all_other_checks(tmp_path: Path) -> None:
    checks = ("one", "two", "other")
    (tmp_path / "pyproject.toml").write_text(
        "".join(
            f'[[tool.hypragent.live.targets]]\nname="{name}"\n'
            f"command={json.dumps([sys.executable, '-c', 'print(1)'])}\n"
            for name in checks
        )
    )
    args = [
        "gate",
        str(tmp_path),
        "--from-stage",
        "3",
        "--through",
        "3",
        "--require-live",
        "one",
        "--require-live",
        "two",
        "--compact",
    ]
    plan = json.loads(runner.invoke(app, [*args, "--plan"]).stdout)
    assert plan["required_live"] == ["one", "two"]
    res = runner.invoke(app, args)
    assert res.exit_code == 0
    result = json.loads(res.stdout)
    assert result["required_live"] == plan["required_live"]
    assert [t["name"] for t in result["steps"][0]["evidence"]["targets"]] == list(
        checks
    )
    # A passing required example cannot mask an unchecked regression elsewhere.
    with (tmp_path / "pyproject.toml").open("a") as stream:
        stream.write('expect_stdout = "other"\n')
    res = runner.invoke(app, args)
    assert res.exit_code == 1
    assert json.loads(res.stdout)["failed_step"] == "live"


def test_compact_diagnostics_report_omissions(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent.gate]\nskip=["vscode check","hooks check"]\n'
        '[[tool.hypragent.boundaries.forbid_imports]]\nfrom="."\nforbid=["rich"]\n'
    )
    (tmp_path / "app.py").write_text("import rich\n" * 14)
    res = runner.invoke(app, ["gate", str(tmp_path), "--compact"])
    assert res.exit_code == 1
    failed = json.loads(res.stdout)["steps"][-1]
    assert len(failed["diagnostics"]) == 10 and failed["diagnostics_omitted"] == 4
    first = failed["diagnostics"][0]
    assert first["path"] == "app.py" and first["line"] == 1
    assert first["rule"] == "hygiene:forbid-import"


def test_plan_and_audit_ignore_tool_trees_in_a_flat_repo(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent]\nsource_dirs=[".", "node_modules/pkg"]\n'
        '[tool.hypragent.verify]\nscan_dirs=["specs", "specs/build/generated"]\n'
    )
    for name in (
        "specs/z.qnt",
        "specs/a.TLA",
        "specs/build/generated/b.lean",
        "node_modules/pkg/code.test.ts",
        "lib/.venv/test_stale.py",
        "src/__pycache__/test_bad.py",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    res = runner.invoke(app, ["gate", str(tmp_path), "--full", "--plan", "--json"])
    assert res.exit_code == 0
    steps = {s["name"]: s for s in json.loads(res.stdout)["steps"]}
    assert [t["name"] for t in steps["verify"]["targets"]] == [
        "specs/a.TLA",
        "specs/z.qnt",
    ]
    assert steps["tests"]["skip_reason"]
    (tmp_path / "src/test_real.py").touch()
    audit = runner.invoke(app, ["tests", str(tmp_path), "--json"])
    assert json.loads(audit.stdout)["summary"] == "Audited 1 test file(s)."
