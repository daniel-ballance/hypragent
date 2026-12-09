"""Cozy, boring, lint-clean seed-once templates for Python projects."""

from __future__ import annotations

from hypragent.config import HypragentConfig, Profile, Stack, has_typescript_stack
from hypragent.steps import stage1_steps
from hypragent.templates.ci import format_step_command


def _future_header(future_annotations: bool) -> str:
    return "from __future__ import annotations\n\n" if future_annotations else ""


def _ruff_call_line(indent: str, lhs: str, func: str, arg_expr: str) -> str:
    single = f"{indent}{lhs}{func}({arg_expr})\n"
    if len(single.rstrip("\n")) <= 88:
        return single
    return f"{indent}{lhs}{func}(\n{indent}    {arg_expr}\n{indent})\n"


def _ruff_from_import(module: str, symbol: str) -> str:
    single = f"from {module} import {symbol}\n"
    if len(single.rstrip("\n")) <= 88:
        return single
    return f"from {module} import (\n    {symbol},\n)\n"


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
    config: HypragentConfig | None = None,
) -> str:
    """Render a concise, `rumdl`-clean starter `README.md`."""
    effective = config or HypragentConfig(
        stacks=["python", "typescript"] if web_dir is not None else ["python"],
        web_dir=web_dir or ".",
    )
    run_hint = {
        "lib": (
            f'uv run python -c "import {package_name}; '
            f'print({package_name}.__version__)"'
        ),
        "cli": f"uv run {project_name} --help",
        "api": f"uv run uvicorn {package_name}.api:app --reload",
    }[profile]
    web_sync = f"pnpm --dir {web_dir} install\n" if web_dir is not None else ""
    verify_cmds = "\n".join(
        format_step_command(step, hypragent_prefix="hypragent")
        for step in stage1_steps(effective, include_sync=False)
    )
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
        f"{verify_cmds}\n"
        "```\n"
    )


def render_agents_md(
    project_name: str,
    package_name: str,
    profile: Profile,
    *,
    web_dir: str | None = None,
) -> str:
    """Render a lean, high-signal starter `AGENTS.md`."""
    layout_lines = [
        f"- `src/{package_name}/__init__.py` — Leaf package entrypoint (lazy imports).",
    ]
    if profile == "cli":
        layout_lines.append(
            f"- `src/{package_name}/cli.py` — Typer + Rich CLI entrypoint."
        )
        layout_lines.append(
            f"- `src/{package_name}/settings.py` — Centralized `pydantic-settings`."
        )
    elif profile == "api":
        layout_lines.append(
            f"- `src/{package_name}/api.py` — FastAPI application entrypoint."
        )
        layout_lines.append(
            f"- `src/{package_name}/settings.py` — Centralized `pydantic-settings`."
        )
    if web_dir is not None:
        layout_lines.append(
            f"- `{web_dir}/` — Companion TypeScript package (`package.json`, "
            "`tsconfig.json`, `vite.config.ts`)."
        )
    layout_lines.extend(
        [
            "- `tests/` — Fast, deterministic behavioral, startup, and property tests.",
            (
                "- `pyproject.toml` — Consolidated config (`uv`, `ruff`, `ty`, "
                "`deptry`, `vulture`, `pytest`, `rumdl`, `hypragent`)."
            ),
            (
                "- `.githooks/` — Managed Conventional Commits wrappers "
                "(`hypragent hooks sync`)."
            ),
            (
                "- `Makefile` — Shortcuts (`make sync`, `make hooks`, "
                "`make fmt`, `make check`, `make check-commits`)."
            ),
            "- `.vscode/` — Workspace editor parity synced with `pyproject.toml`.",
        ]
    )
    layout_block = "\n".join(layout_lines)
    return (
        "# AGENTS.md\n\n"
        f"Engineering orientation and hard invariants for `{project_name}`.\n\n"
        "## Orientation\n\n"
        f"{layout_block}\n\n"
        "## Hard Invariants\n\n"
        "1. **Boring, small modules:** Favor clarity, shallow nesting, and early "
        "extraction over god-files.\n"
        "2. **Consolidated config:** Keep tooling settings in `pyproject.toml` and "
        "keep `.vscode/` synced.\n"
        "3. **Conventional Commits:** Follow Conventional Commits 1.0.0 (types "
        "and policy configured under `[tool.hypragent.commits]` in `pyproject.toml`), "
        "enforced via `hypragent hooks sync` and `make check-commits`.\n"
        "4. **Quarantine shims:** Isolate upstream library workarounds under "
        "`_shims/<upstream>/` with `SHIM(<pkg>):` and `Remove when:` notes.\n"
        "5. **Behavioral tests only:** Test observable behavior; never scrape `src/` "
        "text, share cross-test imports, or synchronize with bare `sleep()`.\n"
        "6. **Verify before finishing:** Run the commands below with zero warnings "
        "or errors.\n\n"
        "## Verification\n\n"
        "```bash\n"
        "make check\n"
        "make check-commits\n"
        "```\n"
    )


def render_makefile(
    project_name: str,
    *,
    web_dir: str | None = None,
    config: HypragentConfig | None = None,
) -> str:
    """Render a self-documenting `Makefile` from the Stage 1 step registry."""
    effective = config or HypragentConfig(
        stacks=["python", "typescript"] if web_dir is not None else ["python"],
        web_dir=web_dir or ".",
    )
    pnpm_var = "PNPM ?= pnpm\n" if web_dir is not None else ""
    web_sync = f"\t$(PNPM) --dir {web_dir} install\n" if web_dir is not None else ""
    web_fmt = f"\t$(PNPM) --dir {web_dir} run fmt\n" if web_dir is not None else ""
    web_test = f"\t$(PNPM) --dir {web_dir} test\n" if web_dir is not None else ""
    check_lines = "\n".join(
        f"\t{format_step_command(step, hypragent_prefix='$(HYPRAGENT)')}"
        for step in stage1_steps(effective, include_sync=False)
    )
    check_lines = check_lines.replace("\tuv ", "\t$(UV) ").replace(
        "\tpnpm ", "\t$(PNPM) "
    )
    return (
        "SHELL := /usr/bin/env bash\n"
        ".DEFAULT_GOAL := help\n\n"
        "UV ?= uv\n"
        f"{pnpm_var}"
        "HYPRAGENT ?= hypragent\n"
        "PYTEST_ARGS ?=\n"
        "COMMIT_BASE ?=\n\n"
        ".PHONY: help sync hooks fmt test check check-commits\n\n"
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
        f"{check_lines}\n"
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
        "console = Console()\n\n\n"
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
        "from fastapi import FastAPI\n\n"
        f"{app_stmt}\n\n"
        '@app.get("/health")\n'
        "def health() -> dict[str, str]:\n"
        '    """Return liveness status."""\n'
        '    return {"status": "ok"}\n'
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
    if profile == "cli":
        expected_line = f'    expected = f"{project_name} {{__version__}}"\n'
        if len(expected_line.rstrip("\n")) > 88:
            expected_line = (
                f'    name = "{project_name}"\n'
                '    expected = f"{name} {__version__}"\n'
            )
        return (
            f"{future}"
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
            "    assert load_settings().debug is False\n\n\n"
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
            "from fastapi.testclient import TestClient\n"
            "from hypothesis import given\n"
            "from hypothesis import strategies as st\n\n"
            f"{_ruff_from_import(f'{package_name}.api', 'app')}"
            f"{_ruff_from_import(f'{package_name}.settings', 'load_settings')}\n"
            "client = TestClient(app)\n\n\n"
            "def test_health_endpoint_returns_ok() -> None:\n"
            '    response = client.get("/health")\n'
            "    assert response.status_code == 200\n"
            '    assert response.json() == {"status": "ok"}\n'
            "    assert load_settings().debug is False\n\n\n"
            "@given(\n"
            '    slug=st.from_regex(r"[a-z0-9-]{1,20}", fullmatch=True).filter(\n'
            '        lambda s: s != "health",\n'
            "    )\n"
            ")\n"
            "def test_unknown_routes_return_404(slug: str) -> None:\n"
            '    response = client.get(f"/{slug}")\n'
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
        "from hypothesis import given\n"
        "from hypothesis import strategies as st\n\n"
        f"{_ruff_from_import(package_name, '__version__')}\n\n"
        "def test_package_version_matches_installed_metadata() -> None:\n"
        f"{meta_call}"
        "    assert __version__ == expected\n\n\n"
        "@given(suffix=st.text(max_size=24))\n"
        "def test_version_tag_preserves_prefix(suffix: str) -> None:\n"
        '    tagged = f"{__version__}:{suffix}"\n'
        "    assert tagged.startswith(__version__)\n"
    )


def render_startup_test(
    package_name: str,
    profile: Profile,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a deterministic `sys.modules` startup-budget test for leaf imports."""
    forbidden: dict[Profile, tuple[str, ...]] = {
        "lib": (),
        "cli": ("typer", "rich", "pydantic_settings"),
        "api": ("fastapi", "uvicorn", "pydantic_settings"),
    }
    mods = ", ".join(f'"{mod}"' for mod in forbidden[profile])
    future = _future_header(future_annotations)
    return (
        '"""Deterministic `sys.modules` startup-budget test."""\n\n'
        f"{future}"
        "import json\n"
        "import subprocess\n"
        "import sys\n\n"
        f"_FORBIDDEN_ON_LEAF_IMPORT = ({mods})\n\n\n"
        "def test_leaf_package_import_stays_lazy() -> None:\n"
        f'    pkg = "{package_name}"\n'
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
        "    eager = [mod for mod in _FORBIDDEN_ON_LEAF_IMPORT if mod in loaded]\n"
        '    assert eager == [], f"Leaf import eagerly loaded: {eager}"\n'
    )
