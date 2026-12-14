"""Existing projects can start with their own regression and live checks."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import GateConfig

runner = CliRunner()


@pytest.mark.parametrize("manifest", ["pyproject.toml", "package.json"])
def test_project_commands_need_no_managed_files(tmp_path: Path, manifest: str) -> None:
    check = [
        sys.executable,
        "-c",
        "from pathlib import Path; Path('checked').write_text('yes')",
    ]
    probe = [
        sys.executable,
        "-c",
        "from pathlib import Path; print(Path('checked').read_text())",
    ]
    if manifest == "pyproject.toml":
        content = (
            f"[tool.hypragent.gate.commands]\nunit = {json.dumps(check)}\n"
            '[[tool.hypragent.live.targets]]\nname = "probe"\n'
            f'command = {json.dumps(probe)}\nexpect_stdout = "yes"\n'
        )
    else:
        content = json.dumps(
            {
                "hypragent": {
                    "gate": {"commands": {"unit": check}},
                    "live": {
                        "targets": [
                            {"name": "probe", "command": probe, "expect_stdout": "yes"}
                        ]
                    },
                }
            }
        )
    (tmp_path / manifest).write_text(content)
    child = tmp_path / "src"
    child.mkdir()
    args = ["gate", str(child), "--through", "3", "--require-live", "probe", "--json"]
    plan = runner.invoke(app, [*args, "--plan"])
    assert plan.exit_code == 0, plan.output
    assert not (tmp_path / "checked").exists()
    res = runner.invoke(app, args)
    assert res.exit_code == 0, res.output
    assert [s["name"] for s in json.loads(res.stdout)["steps"]] == [
        "project: unit",
        "verify",
        "live",
    ]
    assert (tmp_path / manifest).read_text() == content
    assert not (tmp_path / ".vscode").exists()
    assert not (tmp_path / ".githooks").exists()


def test_custom_steps_preserve_failures_and_skip_reasons(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent.gate]\nskip=["project: omit"]\n'
        '[tool.hypragent.gate.commands]\nomit=["missing"]\n'
        f"test={json.dumps([sys.executable, '-c', 'raise SystemExit(9)'])}\n"
    )
    res = runner.invoke(app, ["gate", str(tmp_path), "--compact"])
    assert res.exit_code == 1
    skipped, failed = json.loads(res.stdout)["steps"]
    assert skipped["status"] == "skip" and "gate.skip" in skipped["summary"]
    assert failed["exit_code"] == 9 and failed["name"] == "project: test"


@pytest.mark.parametrize("commands", [{}, {"": ["true"]}, {"x": []}, {"x": [" "]}])
def test_invalid_custom_commands_are_rejected(commands: dict[str, list[str]]) -> None:
    with pytest.raises(ValueError):
        GateConfig(commands=commands)


@pytest.mark.parametrize("group", ["hooks", "vscode"])
def test_nested_parity_uses_nearest_manifest(tmp_path: Path, group: str) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    project = tmp_path / "nested"
    src = project / "src"
    src.mkdir(parents=True)
    for root in (tmp_path, project):
        (root / "pyproject.toml").write_text("[tool.hypragent]\n")
    res = runner.invoke(app, [group, "sync", str(src), "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["project_root"] == str(project)
    assert runner.invoke(app, [group, "check", str(src)]).exit_code == 0
    for root in (tmp_path, src):
        assert not (root / ".vscode").exists()
        assert not (root / ".githooks").exists()
    active = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert active.returncode == 1
