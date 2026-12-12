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
from hypragent.tests_audit import check_tests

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
    priv_diags = [d for d in report.diagnostics if d.rule == "hygiene:private-imports"]
    assert priv_diags[0].path == "src/myapp/core/engine.py"
    assert priv_diags[0].line == 2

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


def test_hygiene_forbid_imports_honors_exclude_prefixes(tmp_path: Path) -> None:
    (tmp_path / "src" / "myapp" / "cli").mkdir(parents=True)
    (tmp_path / "src" / "myapp" / "cli" / "app.py").write_text(
        "import typer\n", encoding="utf-8"
    )
    (tmp_path / "src" / "myapp" / "core.py").write_text(
        "import typer\n", encoding="utf-8"
    )

    cfg = HypragentConfig(
        boundaries=BoundariesConfig(
            forbid_imports=[
                ForbidImportRule.model_validate(
                    {
                        "from": "src/myapp",
                        "exclude": ["src/myapp/cli"],
                        "forbid": ["typer"],
                    }
                )
            ]
        )
    )
    report = check_hygiene(tmp_path, cfg)
    assert not report.ok
    flagged = [d.path for d in report.diagnostics if d.rule == "hygiene:forbid-import"]
    assert flagged == ["src/myapp/core.py"]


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
    assert "hygiene:source-scraping" not in rules
    assert [d.rule for d in check_tests(tmp_path, cfg).diagnostics] == [
        "tests:source-scraping"
    ]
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

    # Docstrings and comments mentioning `object.__setattr__(` are ignored by AST scan.
    (src / "docs_only.py").write_text(
        '"""Never call object.__setattr__(x, "a", 1) without a tag."""\n'
        "# Example: object.__setattr__(obj, 'y', 2)\n"
        'MSG = "object.__setattr__(a, b, c)"\n',
        encoding="utf-8",
    )
    assert check_shims(tmp_path, HypragentConfig()).ok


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

    # Empty directory fails hygiene with hygiene:no-files (no false green).
    cli_res = runner.invoke(app, ["hygiene", str(tmp_path), "--json"])
    assert cli_res.exit_code == 1
    payload = json.loads(cli_res.stdout)
    assert payload["check"] == "hygiene"
    assert payload["ok"] is False
    assert payload["diagnostics"][0]["rule"] == "hygiene:no-files"

    # Nonexistent target path exits 2 cleanly.
    missing = runner.invoke(app, ["hygiene", str(tmp_path / "does-not-exist")])
    assert missing.exit_code == 2

    shims_res = runner.invoke(app, ["shims", str(tmp_path), "--json"])
    assert shims_res.exit_code == 0
    assert json.loads(shims_res.stdout)["check"] == "shims"


def test_hygiene_baseline_subdir_resolution_and_flat_layout(tmp_path: Path) -> None:
    pkg = tmp_path / "mypkg"
    pkg.mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        'name = "mypkg"\n'
        'version = "0.1.0"\n\n'
        "[tool.hypragent.caps]\n"
        "file_loc = 4\n",
        encoding="utf-8",
    )
    (pkg / "__init__.py").write_text(
        "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\n", encoding="utf-8"
    )

    # Running from a subdirectory resolves project root upward.
    sub_res = runner.invoke(app, ["hygiene", str(pkg), "--json"])
    assert sub_res.exit_code == 1
    assert json.loads(sub_res.stdout)["diagnostics"][0]["path"] == "mypkg/__init__.py"

    # `--baseline` seeds `.hypragent/ratchet.json` once on a legacy repo.
    base_res = runner.invoke(app, ["hygiene", str(tmp_path), "--baseline", "--json"])
    assert base_res.exit_code == 0, base_res.output
    ratchet_path = tmp_path / ".hypragent" / "ratchet.json"
    assert ratchet_path.is_file()
    assert json.loads(ratchet_path.read_text(encoding="utf-8"))["file_loc"] == {
        "mypkg/__init__.py": 6
    }

    # Subsequent hygiene passes; second `--baseline` refuses to raise/overwrite ratchet.
    assert runner.invoke(app, ["hygiene", str(tmp_path)]).exit_code == 0
    second_base = runner.invoke(app, ["hygiene", str(tmp_path), "--baseline"])
    assert second_base.exit_code == 2

    # Shrinking file + `--update-ratchet` tightens ceiling downward.
    (pkg / "__init__.py").write_text(
        "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n", encoding="utf-8"
    )
    assert (
        runner.invoke(app, ["hygiene", str(tmp_path), "--update-ratchet"]).exit_code
        == 0
    )
    assert json.loads(ratchet_path.read_text(encoding="utf-8"))["file_loc"] == {
        "mypkg/__init__.py": 5
    }


def test_deps_pnpm_importers_python_groups_transitive_shims_and_strict_json(
    tmp_path: Path, monkeypatch: object
) -> None:
    import pytest

    from hypragent import deps as deps_mod

    mp = monkeypatch if isinstance(monkeypatch, pytest.MonkeyPatch) else None
    assert mp is not None

    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        'name = "demo"\n'
        'version = "0.1.0"\n'
        'dependencies = ["fastapi>=0.115.0"]\n\n'
        "[dependency-groups]\n"
        'dev = ["pytest>=8.0.0"]\n\n'
        "[tool.hypragent]\n"
        'stacks = ["python", "typescript"]\n'
        'web_dir = "web"\n',
        encoding="utf-8",
    )
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "fastapi"\nversion = "0.115.0"\n\n'
        '[[package]]\nname = "pytest"\nversion = "8.3.0"\n\n'
        '[[package]]\nname = "starlette"\nversion = "0.41.0"\n',
        encoding="utf-8",
    )
    shim_dir = tmp_path / "src" / "demo" / "_shims"
    shim_dir.mkdir(parents=True)
    # Transitive dependency shim (`starlette` is only in uv.lock, not pyproject.toml).
    (shim_dir / "starlette_fix.py").write_text(
        "# SHIM(starlette): header workaround\n# Remove when: starlette >= 0.42\n",
        encoding="utf-8",
    )

    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "demo-web",
                "dependencies": {"@scope/pkg": "^2.0.0"},
                "devDependencies": {"vitest": "^5.1.2"},
            }
        ),
        encoding="utf-8",
    )
    # Real pnpm v9 lockfile with blank lines, root importer, peers & multi-version.
    (web_dir / "pnpm-lock.yaml").write_text(
        "lockfileVersion: '9.0'\n\n"
        "importers:\n\n"
        "  .:\n"
        "    dependencies:\n"
        "      '@scope/pkg':\n"
        "        specifier: ^2.0.0\n"
        "        version: 2.3.4(react@19.3.1)\n"
        "    devDependencies:\n"
        "      vitest:\n"
        "        specifier: ^5.1.2\n"
        "        version: 5.1.2\n\n"
        "packages:\n\n"
        "  '@scope/pkg@1.0.0':\n"
        "    resolution: {}\n\n"
        "  '@scope/pkg@2.3.4':\n"
        "    resolution: {}\n\n"
        "  vitest@5.1.2:\n"
        "    resolution: {}\n",
        encoding="utf-8",
    )

    cfg = HypragentConfig(stacks=["python", "typescript"], web_dir="web")
    offline_rep = audit_dependencies(tmp_path, cfg, offline=True)
    by_key = {(d.ecosystem, d.name): d for d in offline_rep.dependencies}
    assert by_key[("python", "pytest")].locked_version == "8.3.0"
    assert by_key[("python", "starlette")].locked_version == "0.41.0"
    assert len(by_key[("python", "starlette")].shims) == 1
    # Exact root importer version wins over earlier `1.0.0` in `packages:`.
    assert by_key[("npm", "@scope/pkg")].locked_version == "2.3.4"
    assert by_key[("npm", "vitest")].locked_version == "5.1.2"

    # Strict mode sets `ok: false` in JSON when outdated shimmed dep triggers warning.
    mp.setattr(
        deps_mod,
        "_fetch_pypi_latest",
        lambda name: "0.42.0" if name == "starlette" else None,
    )
    mp.setattr(deps_mod, "_fetch_npm_latest", lambda _name: None)
    strict_cli = runner.invoke(app, ["deps", str(tmp_path), "--strict", "--json"])
    assert strict_cli.exit_code == 1
    strict_payload = json.loads(strict_cli.stdout)
    assert strict_payload["ok"] is False
    assert any("starlette" in w for w in strict_payload["warnings"])


def test_gate_skip_config_and_streaming_callbacks(tmp_path: Path) -> None:
    from hypragent.config import GateConfig
    from hypragent.steps import stage1_steps

    cfg = HypragentConfig(stacks=["python"], gate=GateConfig(skip=["vulture", "rumdl"]))
    names = [s.name for s in stage1_steps(cfg)]
    assert "vulture" not in names
    assert "rumdl" not in names
    assert "pytest" in names

    started: list[str] = []
    finished: list[str] = []
    res = run_stage1_gate(
        tmp_path,
        cfg,
        include_sync=False,
        fail_fast=True,
        on_step_start=lambda step, _i, _n: started.append(step.name),
        on_step_done=lambda out, _i, _n: finished.append(out.name),
    )
    assert started == finished
    assert len(started) == len(res.steps) >= 1
    assert finished[-1] == res.failed_step
    assert res.duration_ms >= 0


def test_multistage_pipeline_gate_orders_stages_0_through_4_and_cli_lists_commands(
    tmp_path: Path,
) -> None:
    from hypragent.gate import run_pipeline_gate
    from hypragent.steps import pipeline_steps

    cfg = HypragentConfig(stacks=["python"])
    steps = pipeline_steps(cfg, from_stage=0, through_stage=4)
    assert steps[0].stage == 0
    assert steps[0].name == "deps"
    assert [s.stage for s in steps[-3:]] == [2, 3, 4]
    assert [s.name for s in steps[-3:]] == ["verify", "live", "perf"]
    assert any(s.stage == 1 and s.name == "tests" for s in steps)

    # An empty pipeline must not claim any successful checks.
    res = run_pipeline_gate(tmp_path, cfg, from_stage=2, through_stage=4)
    assert not res.ok
    assert res.failed_step == "no checks ran"
    assert all(step.status == "skip" and step.summary for step in res.steps)
    assert (res.from_stage, res.through_stage) == (2, 4)
    assert [s.name for s in res.steps] == ["verify", "live", "perf"]

    # Root CLI exposes all Stage 0-4 subcommands cleanly.
    help_res = runner.invoke(app, ["--help"])
    assert help_res.exit_code == 0
    for cmd in (
        "tests",
        "verify",
        "live",
        "perf",
        "schema",
        "gate",
        "deps",
        "hygiene",
    ):
        assert cmd in help_res.stdout

    # Invalid stage ordering exits 2 cleanly.
    bad = runner.invoke(
        app, ["gate", str(tmp_path), "--from-stage", "3", "--through", "1"]
    )
    assert bad.exit_code == 2


def test_hygiene_flags_scattered_configs_and_persists_under_baseline(
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "web" / "src").mkdir(parents=True)
    (tmp_path / "web" / "src" / "index.ts").write_text(
        "export const x = 1;\n", encoding="utf-8"
    )
    (tmp_path / "ruff.toml").write_text("line-length = 88\n", encoding="utf-8")
    (tmp_path / "web" / "knip.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "pytest.ini").mkdir()  # directories are ignored
    (tmp_path / ".flake8").symlink_to(tmp_path / "ruff.toml")  # symlinks ignored

    cfg = HypragentConfig(stacks=["python", "typescript"], web_dir="web")
    rep = check_hygiene(tmp_path, cfg)
    assert not rep.ok
    paths = [d.path for d in rep.diagnostics if d.rule == "hygiene:scattered-config"]
    assert paths == ["ruff.toml", "web/knip.json"]

    # Non-ratchetable: still fails under `--baseline`.
    baselined = check_hygiene(tmp_path, cfg, baseline=True)
    assert not baselined.ok
    assert [
        d.path for d in baselined.diagnostics if d.rule == "hygiene:scattered-config"
    ] == ["ruff.toml", "web/knip.json"]

    # Opt-out works cleanly.
    opt_out = HypragentConfig(
        stacks=["python", "typescript"],
        web_dir="web",
        boundaries=BoundariesConfig(forbid_scattered_configs=False),
    )
    assert check_hygiene(tmp_path, opt_out).ok


def test_hygiene_matches_typescript_subpath_imports(tmp_path: Path) -> None:
    lib_dir = tmp_path / "src" / "lib"
    lib_dir.mkdir(parents=True)
    (lib_dir / "state.ts").write_text(
        'import { createRoot } from "react-dom/client";\n'
        'import { writable } from "svelte/store";\n'
        "export { createRoot, writable };\n",
        encoding="utf-8",
    )
    cfg = HypragentConfig(
        stacks=["typescript"],
        boundaries=BoundariesConfig(
            forbid_imports=[
                ForbidImportRule.model_validate(
                    {"from": "src/lib", "forbid": ["react", "react-dom", "svelte"]}
                )
            ]
        ),
    )
    rep = check_hygiene(tmp_path, cfg)
    assert not rep.ok
    msgs = [d.message for d in rep.diagnostics if d.rule == "hygiene:forbid-import"]
    assert any("react-dom/client" in m for m in msgs)
    assert any("svelte/store" in m for m in msgs)
