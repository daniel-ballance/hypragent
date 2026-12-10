"""Deterministic `sys.modules` startup-budget and metadata parity tests."""

from __future__ import annotations

import importlib.metadata
import json
import subprocess
import sys

import hypragent

_FORBIDDEN_ON_LEAF_IMPORT = ("typer", "rich", "pydantic", "tomlkit")
_FORBIDDEN_ON_CLI_HELP = (
    "pydantic",
    "pydantic_core",
    "tomlkit",
    "hypragent.init",
    "hypragent.templates",
    "hypragent.tests_audit",
    "hypragent.verify",
    "hypragent.live",
    "hypragent.perf",
    "hypragent.skills",
)


def _loaded_modules(code: str) -> set[str]:
    proc = subprocess.run(
        [sys.executable, "-c", code],
        text=True,
        capture_output=True,
        check=True,
    )
    return set(json.loads(proc.stdout))


def test_package_version_matches_distribution_metadata() -> None:
    assert hypragent.__version__ == importlib.metadata.version("hypragent")


def test_leaf_package_import_stays_lazy() -> None:
    loaded = _loaded_modules(
        "import json, sys, hypragent; print(json.dumps(sorted(sys.modules)))"
    )
    eager = [mod for mod in _FORBIDDEN_ON_LEAF_IMPORT if mod in loaded]
    assert eager == [], f"Leaf import eagerly loaded heavy modules: {eager}"


def test_cli_help_invocation_keeps_heavy_dependencies_lazy() -> None:
    code = (
        "import io, json, sys; from contextlib import redirect_stdout; "
        "from hypragent.cli import app; "
        "buf = io.StringIO(); "
        "\ntry:\n"
        "  with redirect_stdout(buf): app(['--help'], standalone_mode=False)\n"
        "except SystemExit: pass\n"
        "print(json.dumps(sorted(sys.modules)))"
    )
    loaded = _loaded_modules(code)
    eager = [mod for mod in _FORBIDDEN_ON_CLI_HELP if mod in loaded]
    assert eager == [], f"CLI --help eagerly loaded heavy modules: {eager}"


def test_init_help_renders_index_option_without_stripped_brackets() -> None:
    from typer.testing import CliRunner

    from hypragent.cli import app

    res = CliRunner().invoke(app, ["init", "--help"])
    assert res.exit_code == 0
    assert "tool.uv.index" in res.stdout
    assert "[]" not in res.stdout
