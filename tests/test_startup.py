"""Deterministic `sys.modules` startup-budget and metadata parity tests."""

from __future__ import annotations

import importlib.metadata
from pathlib import Path

import hypragent
from hypragent.config import HypragentConfig, PerfConfig, load_config
from hypragent.perf import check_perf

_REPO_ROOT = Path(__file__).resolve().parent.parent


def test_package_version_matches_distribution_metadata() -> None:
    assert hypragent.__version__ == importlib.metadata.version("hypragent")


def test_configured_import_budgets_stay_lazy() -> None:
    """Enforce `[tool.hypragent.perf.import_budgets]` as single source of truth."""
    config = load_config(_REPO_ROOT)
    budget_names = {rule.name for rule in config.perf.import_budgets}
    assert {"leaf-import", "cli-help", "cli-version"}.issubset(budget_names)

    budget_only = HypragentConfig(
        perf=PerfConfig(import_budgets=config.perf.import_budgets)
    )
    report = check_perf(_REPO_ROOT, budget_only)
    assert report.ok, [d.message for d in report.diagnostics]


def test_init_help_renders_index_option_without_stripped_brackets() -> None:
    from typer.testing import CliRunner

    from hypragent.cli import app

    res = CliRunner().invoke(app, ["init", "--help"])
    assert res.exit_code == 0
    assert "tool.uv.index" in res.stdout
    assert "[]" not in res.stdout
