"""Frozen gates must fail before package managers can repair the checkout."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import GateConfig, HypragentConfig
from hypragent.fs import clean_subprocess_env
from hypragent.steps import pipeline_steps

runner = CliRunner()


def _frozen(root: Path, *options: str, expected: int = 1) -> dict[str, Any]:
    res = runner.invoke(app, ["gate", str(root), "--frozen", "--json", *options])
    assert res.exit_code == expected, res.output
    return json.loads(res.stdout)


def test_stale_uv_lock_stops_even_collect_all_before_sync(tmp_path: Path) -> None:
    manifest = tmp_path / "pyproject.toml"
    lock = tmp_path / "uv.lock"
    manifest.write_text(
        '[project]\nname="app"\nversion="1.0"\nrequires-python=">=3.12"\n'
        '[tool.hypragent.gate]\nskip=["uv lock --check"]\n'
        '[tool.hypragent.gate.commands]\nunit=["missing-test"]\n'
    )
    subprocess.run(
        ["uv", "lock", "--offline"],
        check=True,
        cwd=tmp_path,
        env=clean_subprocess_env(),
    )
    before = lock.read_bytes()
    _frozen(tmp_path, "--from-stage", "0", "--through", "0", expected=0)
    stale = manifest.read_text().replace('version="1.0"', 'version="2.0"')
    manifest.write_text(stale)
    report = _frozen(tmp_path, "--full", "--sync", "--no-fail-fast")
    assert report["failed_step"] == "uv lock --check"
    assert report["not_run"][:3] == ["uv sync", "deps", "project: unit"]
    assert not (tmp_path / ".venv").exists()
    assert manifest.read_bytes() == stale.encode()
    assert lock.read_bytes() == before


def test_missing_lock_never_created(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}")
    report = _frozen(tmp_path, "--sync")
    assert "Missing pnpm-lock.yaml" in report["steps"][0]["output"]
    assert not (tmp_path / "pnpm-lock.yaml").exists()
    assert not (tmp_path / "node_modules").exists()


@pytest.mark.parametrize("content", [b"", b"  \n# placeholder\n", b"{}\n"])
def test_empty_lock_cannot_be_recreated_by_frozen_install(
    tmp_path: Path, content: bytes
) -> None:
    (tmp_path / "package.json").write_text("{}")
    lock = tmp_path / "pnpm-lock.yaml"
    lock.write_bytes(content)
    report = _frozen(tmp_path, "--sync", "--no-fail-fast")
    assert "lockfileVersion" in report["steps"][0]["output"]
    assert report["not_run"][0] == "pnpm install"
    assert lock.read_bytes() == content


@pytest.mark.skipif(shutil.which("pnpm") is None, reason="needs pnpm")
def test_pnpm_workspace_member_checked_without_lock_rewrite(tmp_path: Path) -> None:
    manifest = tmp_path / "package.json"
    member = tmp_path / "packages/lib/package.json"
    member.parent.mkdir(parents=True)
    member.write_text('{"name":"lib","version":"1.0.0"}')
    manifest.write_text(
        json.dumps(
            {
                "name": "demo",
                "private": True,
                "hypragent": {
                    "gate": {
                        "frozen": True,
                        "commands": {"test": [sys.executable, "-V"]},
                    }
                },
            }
        )
    )
    workspace = tmp_path / "pnpm-workspace.yaml"
    workspace.write_text("packages:\n  - 'packages/*'\n")
    subprocess.run(
        ["pnpm", "install", "--offline", "--lockfile-only", "--ignore-scripts"],
        check=True,
        cwd=tmp_path,
    )
    lock = tmp_path / "pnpm-lock.yaml"
    lock.write_text(lock.read_text() + "# keep this comment\n")
    original = {p: p.read_bytes() for p in (manifest, member, lock, workspace)}
    res = runner.invoke(app, ["gate", str(tmp_path), "--compact"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["steps"][0]["name"] == "pnpm lock check"
    assert original == {p: p.read_bytes() for p in original}
    member.write_text('{"name":"lib","dependencies":{"missing":"1.0.0"}}')
    stale = {**original, member: member.read_bytes()}
    report = _frozen(tmp_path, "--sync", "--no-fail-fast")
    assert report["failed_step"] == "pnpm lock check"
    assert report["not_run"] == ["pnpm install", "project: test"]
    assert stale == {p: p.read_bytes() for p in stale}
    assert not (tmp_path / "node_modules").exists()
    member.write_bytes(original[member])
    _frozen(tmp_path, "--sync", expected=0)
    assert original == {p: p.read_bytes() for p in original}


def test_plan_protects_all_builtin_installers(tmp_path: Path) -> None:
    config = HypragentConfig(
        stacks=["python", "typescript-web", "rust-pyo3"],
        web_dir="web",
        gate=GateConfig(frozen=True),
    )
    steps = pipeline_steps(config, include_sync=True, project_root=tmp_path)
    assert [s.lock_file for s in steps[:3]] == [
        "uv.lock",
        "pnpm-lock.yaml",
        "Cargo.lock",
    ]
    assert steps[1].cwd_rel == "web"
    commands = {step.name: step.shell_command() for step in steps}
    assert commands["uv sync"] == "uv sync --locked"
    assert commands["web: pnpm install"].endswith("install --frozen-lockfile")
    assert commands["pytest"].startswith("uv run --locked pytest")
    assert commands["cargo clippy"].startswith("cargo clippy --locked")
    assert commands["cargo test"] == "cargo test --locked"


def test_shared_lock_uses_companion_importer(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent]\nstacks=["python", "typescript-web"]\nweb_dir="web"\n'
    )
    (tmp_path / "uv.lock").write_text("version = 1\n")
    (tmp_path / "pnpm-workspace.yaml").write_text("packages: [web]\n")
    (tmp_path / "web").mkdir()
    (tmp_path / "web/package.json").write_text('{"dependencies":{"a":"2.0.0"}}')
    (tmp_path / "pnpm-lock.yaml").write_text(
        "importers:\n  .:\n    dependencies:\n      a:\n        version: 1.0.0\n"
        "  web:\n    dependencies:\n      a:\n        version: 2.0.0\n"
    )
    res = runner.invoke(app, ["deps", str(tmp_path), "--offline", "--strict", "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["dependencies"][0]["locked_version"] == "2.0.0"


def test_frozen_check_detects_same_name_with_changed_constraint(tmp_path: Path) -> None:
    # An offline index preserves the specifier. A path source overrides it in uv.
    with ZipFile(tmp_path / "local_example-1.0-py3-none-any.whl", "w") as wheel:
        wheel.writestr(
            "local_example-1.0.dist-info/METADATA",
            "Metadata-Version: 2.3\nName: local-example\nVersion: 1.0\n",
        )
    manifest = tmp_path / "pyproject.toml"
    manifest.write_text(
        '[project]\nname="app"\nversion="1.0"\nrequires-python=">=3.12"\n'
        'dependencies=["local-example>=1"]\n'
        '[tool.uv]\nno-index=true\nfind-links=["."]\n'
    )
    subprocess.run(
        ["uv", "lock", "--offline"],
        check=True,
        cwd=tmp_path,
        env=clean_subprocess_env(),
    )
    stale = manifest.read_text().replace("local-example>=1", "local-example>=1000")
    manifest.write_text(stale)
    lock = tmp_path / "uv.lock"
    before = lock.read_bytes()
    audit = runner.invoke(
        app, ["deps", str(tmp_path), "--strict", "--offline", "--json"]
    )
    assert audit.exit_code == 0, audit.output
    assert json.loads(audit.stdout)["dependencies"][0]["name"] == "local-example"
    result = _frozen(tmp_path, "--from-stage", "0", "--through", "0", "--sync")
    assert result["failed_step"] == "uv lock --check"
    assert manifest.read_text() == stale and lock.read_bytes() == before
    assert not (tmp_path / ".venv").exists()
