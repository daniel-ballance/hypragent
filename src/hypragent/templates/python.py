"""Cozy, boring, lint-clean seed-once templates for Python projects."""

from __future__ import annotations

from hypragent.config import Profile, Stack, has_typescript_stack


def _future_header(future_annotations: bool) -> str:
    return "from __future__ import annotations\n\n" if future_annotations else ""


def _ruff_call_line(indent: str, lhs: str, func: str, arg_expr: str) -> str:
    single = f"{indent}{lhs}{func}({arg_expr})\n"
    if len(single.rstrip("\n")) <= 88:
        return single
    return f"{indent}{lhs}{func}(\n{indent}    {arg_expr}\n{indent})\n"


def _ruff_from_import(module: str, *symbols: str) -> str:
    joined = ", ".join(symbols)
    single = f"from {module} import {joined}\n"
    if len(single.rstrip("\n")) <= 88:
        return single
    body = "".join(f"    {sym},\n" for sym in symbols)
    return f"from {module} import (\n{body})\n"


def render_gitignore(stacks: list[Stack]) -> str:
    """Render a minimal `.gitignore` covering Python, `.env`, and opted-in stacks."""
    lines = [
        "# Python & tooling caches",
        "__pycache__/",
        "*.py[cod]",
        "*.egg-info/",
        ".venv/",
        ".env",
        ".pytest_cache/",
        ".ruff_cache/",
        ".rumdl_cache/",
        ".hypragent/live/",
        "dist/",
        "build/",
    ]
    if "rust-pyo3" in stacks:
        lines.extend(["", "# Rust", "target/"])
    if has_typescript_stack(stacks):
        lines.extend(["", "# TypeScript / Web", "node_modules/", ".vite/"])
    lines.extend(["", "# OS / editor local state", ".DS_Store", "*.swp", ""])
    return "\n".join(lines)


def render_readme_md(
    project_name: str,
    package_name: str,
    profile: Profile,
    *,
    web_dir: str | None = None,
) -> str:
    """Render a concise, `rumdl`-clean starter `README.md`."""
    run_hint = {
        "lib": (
            f'uv run python -c "import {package_name}; '
            f'print({package_name}.__version__)"'
        ),
        "cli": f"uv run {project_name} --help",
        "api": f"uv run uvicorn {package_name}.api:app --reload",
    }[profile]
    web_sync = f"pnpm --dir {web_dir} install\n" if web_dir is not None else ""
    return (
        f"# {project_name}\n\n"
        "Bootstrapped with `hypragent` using strict, cozy Python defaults "
        "consolidated in `pyproject.toml`.\n\n"
        "## Quickstart\n\n"
        "```bash\n"
        "uv sync\n"
        f"{web_sync}"
        f"{run_hint}\n"
        "```\n\n"
        "## Verification\n\n"
        "```bash\n"
        "make check\n"
        "make gate-full  # all configured checks before delivery\n"
        "```\n"
    )


def render_agents_md(
    project_name: str,
    package_name: str,
    profile: Profile,
    *,
    web_dir: str | None = None,
) -> str:
    """Render a minimal, non-redundant starter `AGENTS.md`."""
    _ = (project_name, package_name, profile)
    web_note = f" (and `{web_dir}/package.json`)" if web_dir is not None else ""
    return (
        "# AGENTS.md\n\n"
        f"- Treat `pyproject.toml`{web_note}, `Makefile`, and `.vscode/` as the\n"
        "  source of truth for config, boundaries, and editor parity.\n"
        "- Exercise the requested behavior with a focused example or regression test.\n"
        "- Prefer public APIs. Isolate dependency workarounds in `_shims/` with\n"
        "  `SHIM(package): reason` and `Remove when: package >= X.Y` comments.\n"
        "- Run `make check` during development and `make gate-full` before delivery.\n"
        "  Report what the example demonstrated and any relevant coverage gaps.\n"
        "- Use Conventional Commits. Run `make check-commits` once a base branch\n"
        "  exists. Activate local hooks with `make hooks`.\n"
    )


def render_makefile(
    project_name: str,
    *,
    web_dir: str | None = None,
) -> str:
    """Render a self-documenting `Makefile` delegating Stage 1 to `hypragent gate`."""
    pnpm_var = "PNPM ?= pnpm\n" if web_dir is not None else ""
    web_sync = f"\t$(PNPM) --dir {web_dir} install\n" if web_dir is not None else ""
    web_fmt = f"\t$(PNPM) --dir {web_dir} run fmt\n" if web_dir is not None else ""
    web_test = f"\t$(PNPM) --dir {web_dir} test\n" if web_dir is not None else ""
    return (
        "SHELL := /usr/bin/env bash\n"
        ".DEFAULT_GOAL := help\n\n"
        "UV ?= uv\n"
        f"{pnpm_var}"
        "HYPRAGENT ?= hypragent\n"
        "PYTEST_ARGS ?=\n"
        "COMMIT_BASE ?=\n\n"
        ".PHONY: help sync hooks fmt test check gate-full check-commits\n\n"
        "##@ General\n"
        "help: ## Show available targets\n"
        '\t@awk \'BEGIN {FS = ":.*##"; '
        f'printf "\\n\\033[1m{project_name} Makefile\\033[0m\\n"}} \\\n'
        '\t\t/^##@/ { printf "\\n\\033[1;36m%s\\033[0m\\n", substr($$0, 5) } \\\n'
        '\t\t/^[a-zA-Z0-9_-]+:.*##/ { printf "  \\033[36m%-15s\\033[0m %s\\n", '
        "$$1, $$2 } \\\n"
        '\t\tEND { printf "\\n" }\' $(MAKEFILE_LIST)\n\n'
        "##@ Setup\n"
        "sync: ## Sync dependencies\n"
        "\t$(UV) sync\n"
        f"{web_sync}\n"
        "hooks: ## Sync and activate managed git hooks (.githooks/)\n"
        "\t$(HYPRAGENT) hooks sync\n\n"
        "##@ Verify & Format\n"
        "fmt: ## Auto-format source and Markdown files\n"
        "\t$(UV) run ruff format .\n"
        "\t$(UV) run ruff check --fix .\n"
        f"{web_fmt}"
        "\t$(UV) run rumdl fmt .\n\n"
        'test: ## Run test suite (override via PYTEST_ARGS="-k ...")\n'
        "\t$(UV) run pytest $(PYTEST_ARGS)\n"
        f"{web_test}\n"
        "check-commits: ## Validate commits since merge-base with target branch\n"
        "\t$(HYPRAGENT) commits check --range "
        '$(if $(COMMIT_BASE),--base "$(COMMIT_BASE)")\n\n'
        "check: ## Run full Stage 1 verification gate\n"
        "\t$(HYPRAGENT) gate\n\n"
        "gate-full: ## Run full Stages 0-4 verification pipeline\n"
        "\t$(HYPRAGENT) gate --full\n"
    )


def render_package_init(
    project_name: str,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a minimal, lazy-safe package `__init__.py`."""
    return (
        f'"""{project_name} package."""\n\n'
        f"{_future_header(future_annotations)}"
        '__version__ = "0.1.0"\n'
        '__all__ = ["__version__"]\n'
    )


def render_settings_module(
    project_name: str,
    package_name: str,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a centralized `pydantic-settings` module."""
    _ = project_name
    env_prefix = f"{package_name.upper()}_"
    return (
        '"""Centralized application configuration."""\n\n'
        f"{_future_header(future_annotations)}"
        "from pydantic_settings import BaseSettings, SettingsConfigDict\n\n\n"
        "class Settings(BaseSettings):\n"
        '    """Settings loaded from environment variables and `.env`."""\n\n'
        "    model_config = SettingsConfigDict(\n"
        f'        env_prefix="{env_prefix}",\n'
        '        env_file=".env",\n'
        '        extra="ignore",\n'
        "    )\n\n"
        "    debug: bool = False\n\n\n"
        "def load_settings() -> Settings:\n"
        '    """Load validated settings for the current environment."""\n'
        "    return Settings()\n"
    )


def render_cli_module(
    project_name: str,
    package_name: str,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a lean, strictly typed Typer + Rich CLI entrypoint."""
    print_stmt = _ruff_call_line(
        "    ",
        "",
        "console.print",
        f'f"{project_name} {{__version__}}"',
    )
    return (
        '"""Command-line interface entrypoint."""\n\n'
        f"{_future_header(future_annotations)}"
        "import typer\n"
        "from rich.console import Console\n\n"
        f"{_ruff_from_import(package_name, '__version__')}\n"
        "app = typer.Typer(\n"
        f'    name="{project_name}",\n'
        "    add_completion=False,\n"
        "    no_args_is_help=True,\n"
        ")\n"
        "console = Console(soft_wrap=True, highlight=False)\n\n\n"
        "@app.callback()\n"
        "def main() -> None:\n"
        '    """Root CLI callback."""\n\n\n'
        "@app.command()\n"
        "def version() -> None:\n"
        '    """Print the installed package version."""\n'
        f"{print_stmt}"
    )


def render_api_module(
    project_name: str,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a cozy, strictly typed FastAPI starter app."""
    app_stmt = _ruff_call_line("", "app = ", "FastAPI", f'title="{project_name}"')
    return (
        '"""HTTP API entrypoint."""\n\n'
        f"{_future_header(future_annotations)}"
        "from fastapi import FastAPI\n"
        "from pydantic import BaseModel\n\n"
        f"{app_stmt}\n\n"
        "class HealthResponse(BaseModel):\n"
        '    """Liveness probe response."""\n\n'
        "    status: str\n\n\n"
        '@app.get("/health")\n'
        "def health() -> HealthResponse:\n"
        '    """Return liveness status."""\n'
        '    return HealthResponse(status="ok")\n'
    )


def render_smoke_test(
    project_name: str,
    package_name: str,
    profile: Profile,
    *,
    future_annotations: bool = True,
) -> str:
    """Render behavioral + Hypothesis property smoke tests for the chosen profile."""
    future = _future_header(future_annotations)
    debug_var = f"{package_name.upper()}_DEBUG"
    settings_test = (
        "def test_debug_setting(monkeypatch: pytest.MonkeyPatch) -> None:\n"
        + _ruff_call_line("    ", "", "monkeypatch.setenv", f'"{debug_var}", "1"')
        + "    assert load_settings().debug is True\n\n\n"
    )
    if profile == "cli":
        expected_line = f'    expected = f"{project_name} {{__version__}}"\n'
        if len(expected_line.rstrip("\n")) > 88:
            expected_line = (
                f'    name = "{project_name}"\n'
                '    expected = f"{name} {__version__}"\n'
            )
        return (
            f"{future}"
            "import pytest\n"
            "from hypothesis import given\n"
            "from hypothesis import strategies as st\n"
            "from typer.testing import CliRunner\n\n"
            f"{_ruff_from_import(package_name, '__version__')}"
            f"{_ruff_from_import(f'{package_name}.cli', 'app')}"
            f"{_ruff_from_import(f'{package_name}.settings', 'load_settings')}\n"
            "runner = CliRunner()\n\n\n"
            "def test_cli_version_reports_package_version() -> None:\n"
            '    result = runner.invoke(app, ["version"])\n'
            "    assert result.exit_code == 0\n"
            f"{expected_line}"
            "    assert expected in result.stdout\n"
            f"\n\n{settings_test}"
            "@given(\n"
            '    cmd=st.from_regex(r"[a-z]{3,12}", fullmatch=True).filter(\n'
            '        lambda s: s != "version",\n'
            "    )\n"
            ")\n"
            "def test_cli_rejects_unknown_subcommands(cmd: str) -> None:\n"
            "    result = runner.invoke(app, [cmd])\n"
            "    assert result.exit_code != 0\n"
        )
    if profile == "api":
        return (
            f"{future}"
            "import pytest\n"
            "from fastapi.testclient import TestClient\n"
            "from hypothesis import given\n"
            "from hypothesis import strategies as st\n\n"
            f"{_ruff_from_import(f'{package_name}.api', 'HealthResponse', 'app')}"
            f"{_ruff_from_import(f'{package_name}.settings', 'load_settings')}\n"
            "client = TestClient(app)\n\n\n"
            "def test_health_endpoint_returns_ok() -> None:\n"
            '    response = client.get("/health")\n'
            "    assert response.status_code == 200\n"
            "    payload = HealthResponse.model_validate(response.json())\n"
            '    assert payload.status == "ok"\n'
            f"\n\n{settings_test}"
            '@given(slug=st.from_regex(r"[a-z0-9-]{1,20}", fullmatch=True))\n'
            "def test_unknown_routes_return_404(slug: str) -> None:\n"
            '    response = client.get(f"/__missing__/{slug}")\n'
            "    assert response.status_code == 404\n"
        )
    meta_call = _ruff_call_line(
        "    ",
        "expected = ",
        "importlib.metadata.version",
        f'"{project_name}"',
    )
    return (
        f"{future}"
        "import importlib.metadata\n\n"
        f"{_ruff_from_import(package_name, '__version__')}\n\n"
        "def test_package_version_matches_installed_metadata() -> None:\n"
        f"{meta_call}"
        "    assert __version__ == expected\n"
    )


def render_startup_test(
    package_name: str,
    profile: Profile,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a deterministic `sys.modules` startup test backed by `pyproject.toml`."""
    _ = (package_name, profile)
    future = _future_header(future_annotations)
    return (
        '"""Deterministic `sys.modules` startup-budget test."""\n\n'
        f"{future}"
        "import json\n"
        "import subprocess\n"
        "import sys\n"
        "import tomllib\n"
        "from pathlib import Path\n\n"
        "_ROOT = Path(__file__).resolve().parents[1]\n\n\n"
        "def _leaf_import_budget() -> tuple[str, tuple[str, ...]]:\n"
        '    raw = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")\n'
        '    perf = tomllib.loads(raw)["tool"]["hypragent"]["perf"]\n'
        '    for rule in perf["import_budgets"]:\n'
        '        if rule.get("name") == "leaf-import":\n'
        '            forbid = tuple(str(mod) for mod in rule["forbid"])\n'
        '            return str(rule["import_module"]), forbid\n'
        '    msg = "Missing `leaf-import` entry in pyproject.toml"\n'
        "    raise AssertionError(msg)\n\n\n"
        "def test_leaf_package_import_stays_lazy() -> None:\n"
        "    pkg, forbidden = _leaf_import_budget()\n"
        "    code = (\n"
        '        "import importlib, json, sys; "\n'
        '        f"importlib.import_module({pkg!r}); "\n'
        '        "print(json.dumps(sorted(sys.modules)))"\n'
        "    )\n"
        "    proc = subprocess.run(\n"
        '        [sys.executable, "-c", code],\n'
        "        text=True,\n"
        "        capture_output=True,\n"
        "        check=True,\n"
        "    )\n"
        "    loaded = set(json.loads(proc.stdout))\n"
        "    eager = [mod for mod in forbidden if mod in loaded]\n"
        '    assert eager == [], f"Leaf import eagerly loaded: {eager}"\n'
    )
