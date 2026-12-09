"""Deterministic `sys.modules` startup-budget tests (zero timing flakiness)."""

from __future__ import annotations

import json
import subprocess
import sys

_FORBIDDEN_ON_LEAF_IMPORT = ("typer", "rich", "pydantic", "tomlkit")
_FORBIDDEN_ON_CLI_HELP = ("tomlkit",)


def _loaded_modules(code: str) -> set[str]:
    proc = subprocess.run(
        [sys.executable, "-c", code],
        text=True,
        capture_output=True,
        check=True,
    )
    return set(json.loads(proc.stdout))


def test_leaf_package_import_stays_lazy() -> None:
    loaded = _loaded_modules(
        "import json, sys, hypragent; print(json.dumps(sorted(sys.modules)))"
    )
    eager = [mod for mod in _FORBIDDEN_ON_LEAF_IMPORT if mod in loaded]
    assert eager == [], f"Leaf import eagerly loaded heavy modules: {eager}"


def test_cli_help_does_not_load_init_only_dependencies() -> None:
    loaded = _loaded_modules(
        "import json, sys; from hypragent.cli import app; "
        "print(json.dumps(sorted(sys.modules)))"
    )
    eager = [mod for mod in _FORBIDDEN_ON_CLI_HELP if mod in loaded]
    assert eager == [], f"CLI import eagerly loaded init-only modules: {eager}"
