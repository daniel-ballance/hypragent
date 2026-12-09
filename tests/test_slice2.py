"""Behavioral and property tests for Slice 2: `hygiene`, `shims`, `deps`, and `gate`."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.cli.init_cmd import (
    PrimaryStackChoice,
    ProfileChoice,
    StackChoice,
    WebFrameworkChoice,
)
from hypragent.config import (
    BoundariesConfig,
    CapsConfig,
    ForbidImportRule,
    HypragentConfig,
)
from hypragent.deps import audit_dependencies
from hypragent.gate import run_stage1_gate
from hypragent.hygiene import check_hygiene
from hypragent.shims import check_shims

runner = CliRunner()


def test_cli_choice_enums_expose_expected_values() -> None:
    assert (
        PrimaryStackChoice.AUTO.value,
        PrimaryStackChoice.PYTHON.value,
        PrimaryStackChoice.TYPESCRIPT.value,
    ) == ("auto", "python", "typescript")
    assert (
        ProfileChoice.LIB.value,
        ProfileChoice.CLI.value,
        ProfileChoice.API.value,
    ) == ("lib", "cli", "api")
    assert (
        StackChoice.RUST_PYO3.value,
        StackChoice.TYPESCRIPT.value,
        StackChoice.TYPESCRIPT_WEB.value,
    ) == ("rust-pyo3", "typescript", "typescript-web")
    assert (WebFrameworkChoice.REACT.value, WebFrameworkChoice.SVELTE.value) == (
        "react",
        "svelte",
    )


def test_hygiene_enforces_caps_boundaries_test_rules_and_downward_ratchet(
    tmp_path: Path,
) -> None:
    src_core = tmp_path / "src" / "myapp" / "core"
    src_core.mkdir(parents=True)
    # 1. File LOC + function LOC + nesting + private import + forbidden import.
    (src_core / "engine.py").write_text(
        "import fastapi\n"
        "from myapp.other import _secret\n\n"
        "def deep(x: int) -> int:\n"
        "    if x > 0:\n"
        "        if x > 1:\n"
        "            if x > 2:\n"
        "                return x\n"
        "    return 0\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_a.py").write_text(
        "from test_b import helper\n",
        encoding="utf-8",
    )

    cfg = HypragentConfig(
        caps=CapsConfig(file_loc=6, function_loc=4, nesting=2, private_imports=0),
        boundaries=BoundariesConfig(
            forbid_imports=[
                ForbidImportRule.model_validate(
                    {"from": "src/myapp/core", "forbid": ["fastapi"]}
                )
            ]
        ),
    )
    report = check_hygiene(tmp_path, cfg)
    assert not report.ok
    assert report.stage == 1
    rules = {d.rule for d in report.diagnostics}
    assert {
        "hygiene:file-loc",
        "hygiene:function-loc",
        "hygiene:nesting",
        "hygiene:private-imports",
        "hygiene:forbid-import",
        "hygiene:cross-test-import",
    }.issubset(rules)

    # Seed a legacy ratchet file covering the current file_loc/function_loc/nesting.
    ratchet_path = tmp_path / ".hypragent" / "ratchet.json"
    ratchet_path.parent.mkdir()
    ratchet_path.write_text(
        json.dumps(
            {
                "file_loc": {"src/myapp/core/engine.py": 12},
                "function_loc": {"src/myapp/core/engine.py:deep": 8},
                "nesting": {"src/myapp/core/engine.py:deep": 3},
                "private_imports": 1,
            }
        ),
        encoding="utf-8",
    )
    # Remove boundary + cross-test violation so ratchet shrinks downward cleanly.
    (src_core / "engine.py").write_text(
        "def deep(x: int) -> int:\n    if x > 0:\n        return x\n    return 0\n",
        encoding="utf-8",
    )
    (tests_dir / "test_a.py").write_text("assert True\n", encoding="utf-8")
    shrunk = check_hygiene(tmp_path, cfg, update_ratchet=True)
    assert shrunk.ok
    # Once all metrics are below default caps, empty ratchet file is removed.
    assert not ratchet_path.exists()


def test_hygiene_catches_typescript_source_scraping_and_cross_test_imports(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "app.test.ts").write_text(
        'import raw from "./app.ts?raw";\n'
        'import { helper } from "./other.test";\n'
        "export { raw, helper };\n",
        encoding="utf-8",
    )
    cfg = HypragentConfig(stacks=["typescript"])
    report = check_hygiene(tmp_path, cfg)
    assert not report.ok
    rules = {d.rule for d in report.diagnostics}
    assert "hygiene:source-scraping" in rules
    assert "hygiene:cross-test-import" in rules


def test_shims_validates_quarantine_remove_when_and_setattr(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "bad.py").write_text(
        "# SHIM(httpx): workaround timeout bug\n"
        "def f(obj: object) -> None:\n"
        "    object.__setattr__(obj, 'x', 1)\n",
        encoding="utf-8",
    )
    bad = check_shims(tmp_path, HypragentConfig())
    assert not bad.ok
    rules = {d.rule for d in bad.diagnostics}
    assert "shims:missing-remove-when" in rules
    assert "shims:unquarantined" in rules

    # Untagged setattr without SHIM/ESCAPE nearby fails too.
    (src / "bad.py").write_text(
        "def f(obj: object) -> None:\n"
        "    x = 1\n"
        "    y = 2\n"
        "    z = 3\n"
        "    object.__setattr__(obj, 'x', x + y + z)\n",
        encoding="utf-8",
    )
    setattr_report = check_shims(tmp_path, HypragentConfig())
    assert any(d.rule == "shims:untagged-setattr" for d in setattr_report.diagnostics)

    # Quarantined shim with Remove when: passes cleanly.
    (src / "bad.py").unlink()
    shim_dir = src / "_shims" / "httpx"
    shim_dir.mkdir(parents=True)
    (shim_dir / "patch.py").write_text(
        "# SHIM(httpx): normalize redirect header\n"
        "# Remove when: httpx >= 0.29 fixes header casing\n"
        "def patch(obj: object) -> None:\n"
        "    object.__setattr__(obj, 'patched', True)\n",
        encoding="utf-8",
    )
    good = check_shims(tmp_path, HypragentConfig())
    assert good.ok


def test_deps_offline_joins_lockfiles_with_active_shims(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        'name = "demo"\n'
        'version = "0.1.0"\n'
        'dependencies = ["pydantic>=2.10.0"]\n\n'
        "[tool.hypragent]\n"
        'stacks = ["python", "typescript"]\n'
        'web_dir = "web"\n',
        encoding="utf-8",
    )
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "pydantic"\nversion = "2.14.4"\n',
        encoding="utf-8",
    )
    shim_dir = tmp_path / "src" / "demo" / "_shims"
    shim_dir.mkdir(parents=True)
    (shim_dir / "pydantic_patch.py").write_text(
        "# SHIM(pydantic): guard schema edge case\n# Remove when: pydantic >= 3.0\n",
        encoding="utf-8",
    )
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "package.json").write_text(
        json.dumps({"name": "demo-web", "dependencies": {"hono": "^5.0.0"}}),
        encoding="utf-8",
    )
    (web_dir / "pnpm-lock.yaml").write_text(
        "lockfileVersion: '9.0'\npackages:\n  hono@5.0.0:\n    resolution: {}\n",
        encoding="utf-8",
    )

    cfg = HypragentConfig(stacks=["python", "typescript"], web_dir="web")
    report = audit_dependencies(tmp_path, cfg, offline=True)
    assert report.ok
    assert len(report.active_shims) == 1
    by_name = {(d.ecosystem, d.name): d for d in report.dependencies}
    assert by_name[("python", "pydantic")].locked_version == "2.14.4"
    assert len(by_name[("python", "pydantic")].shims) == 1
    assert by_name[("npm", "hono")].locked_version == "5.0.0"

    cli_res = runner.invoke(app, ["deps", str(tmp_path), "--offline", "--json"])
    assert cli_res.exit_code == 0, cli_res.output
    assert json.loads(cli_res.stdout)["offline"] is True


def test_gate_runs_stage1_checks_and_reports_failures(tmp_path: Path) -> None:
    cfg = HypragentConfig(stacks=["python"])
    # Empty directory fails early at ruff/uv or hygiene/vscode checks.
    res = run_stage1_gate(tmp_path, cfg, include_sync=False, fail_fast=True)
    assert res.stage == 1
    assert not res.ok
    assert res.failed_step is not None

    cli_res = runner.invoke(app, ["hygiene", str(tmp_path), "--json"])
    assert cli_res.exit_code == 0
    payload = json.loads(cli_res.stdout)
    assert payload["check"] == "hygiene"
    assert payload["ok"] is True

    shims_res = runner.invoke(app, ["shims", str(tmp_path), "--json"])
    assert shims_res.exit_code == 0
    assert json.loads(shims_res.stdout)["check"] == "shims"
