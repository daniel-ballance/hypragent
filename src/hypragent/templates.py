"""Cozy, boring, lint-clean seed-once templates for `hypragent init`."""

from __future__ import annotations

from hypragent.config import Profile, Stack


def render_gitignore(stacks: list[Stack]) -> str:
    """Render a minimal `.gitignore` covering Python and any opted-in stacks."""
    lines = [
        "# Python & tooling caches",
        "__pycache__/",
        "*.py[cod]",
        "*.egg-info/",
        ".venv/",
        ".pytest_cache/",
        ".ruff_cache/",
        ".rumdl_cache/",
        "dist/",
        "build/",
    ]
    if "rust-pyo3" in stacks:
        lines.extend(["", "# Rust", "target/"])
    if "typescript-web" in stacks:
        lines.extend(["", "# Web", "node_modules/", ".vite/"])
    lines.extend(["", "# OS / editor local state", ".DS_Store", "*.swp", ""])
    return "\n".join(lines)


def render_readme_md(project_name: str, package_name: str, profile: Profile) -> str:
    """Render a concise, `rumdl`-clean starter `README.md`."""
    run_hint = {
        "lib": f'uv run python -c "import {package_name}; print({package_name}.__version__)"',
        "cli": f"uv run {project_name} --help",
        "api": f"uv run uvicorn {package_name}.api:app --reload",
    }[profile]
    return (
        f"# {project_name}\n\n"
        f"Bootstrapped with `hypragent` using strict, cozy Python defaults consolidated in `pyproject.toml`.\n\n"
        "## Quickstart\n\n"
        "```bash\n"
        "uv sync\n"
        f"{run_hint}\n"
        "```\n\n"
        "## Verification\n\n"
        "```bash\n"
        "uv run ruff check .\n"
        "uv run ty check\n"
        "uv run rumdl check .\n"
        "uv run pytest\n"
        "```\n"
    )


def render_agents_md(project_name: str, package_name: str, profile: Profile) -> str:
    """Render a lean, high-signal starter `AGENTS.md`."""
    layout_lines = [
        f"- `src/{package_name}/__init__.py` — Leaf package entrypoint (keep imports lazy).",
    ]
    if profile == "cli":
        layout_lines.append(f"- `src/{package_name}/cli.py` — Typer + Rich CLI entrypoint.")
        layout_lines.append(
            f"- `src/{package_name}/settings.py` — Centralized `pydantic-settings` configuration."
        )
    elif profile == "api":
        layout_lines.append(f"- `src/{package_name}/api.py` — FastAPI application entrypoint.")
        layout_lines.append(
            f"- `src/{package_name}/settings.py` — Centralized `pydantic-settings` configuration."
        )
    layout_lines.extend(
        [
            "- `tests/` — Fast, deterministic behavioral and property-based tests.",
            "- `pyproject.toml` — Consolidated config (`uv`, `ruff`, `ty`, `pytest`, `rumdl`, `hypragent`).",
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
        "1. **Boring, small modules:** Favor clarity, shallow nesting, and early extraction over god-files.\n"
        "2. **Consolidated config:** Keep tooling settings in `pyproject.toml` and keep `.vscode/` synced.\n"
        "3. **Quarantine shims:** Isolate upstream library workarounds under `_shims/<upstream>/` with `SHIM(<pkg>):` and `Remove when:` notes.\n"
        "4. **Behavioral tests only:** Test observable behavior; never scrape `src/` text, share cross-test imports, or synchronize with bare `sleep()`.\n"
        "5. **Verify before finishing:** Run the commands below with zero warnings or errors.\n\n"
        "## Verification\n\n"
        "```bash\n"
        "uv run ruff check .\n"
        "uv run ty check\n"
        "uv run rumdl check .\n"
        "uv run pytest\n"
        "git diff --check\n"
        "```\n"
    )


def render_ci_workflow() -> str:
    """Render a fast GitHub Actions Stage 1 verification workflow."""
    return (
        "name: CI\n\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n\n"
        "concurrency:\n"
        "  group: ${{ github.workflow }}-${{ github.ref }}\n"
        "  cancel-in-progress: true\n\n"
        "jobs:\n"
        "  verify:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n\n"
        "      - name: Install uv\n"
        "        uses: astral-sh/setup-uv@v5\n"
        "        with:\n"
        "          enable-cache: true\n\n"
        "      - name: Sync environment\n"
        "        run: uv sync\n\n"
        "      - name: Run static checks and tests\n"
        "        run: |\n"
        "          uv run ruff check .\n"
        "          uv run ty check\n"
        "          uv run rumdl check .\n"
        "          uv run pytest\n"
        "          git diff --check\n"
    )


def render_package_init(project_name: str) -> str:
    """Render a minimal, lazy-safe package `__init__.py`."""
    return (
        f'"""{project_name} package."""\n\n'
        "from __future__ import annotations\n\n"
        '__version__ = "0.1.0"\n'
        '__all__ = ["__version__"]\n'
    )


def render_settings_module(project_name: str, package_name: str) -> str:
    """Render a centralized `pydantic-settings` module."""
    env_prefix = f"{package_name.upper()}_"
    return (
        f'"""Centralized configuration for `{project_name}`."""\n\n'
        "from __future__ import annotations\n\n"
        "from pydantic_settings import BaseSettings, SettingsConfigDict\n\n\n"
        "class Settings(BaseSettings):\n"
        '    """Application settings loaded from environment variables and `.env`."""\n\n'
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


def render_cli_module(project_name: str, package_name: str) -> str:
    """Render a lean, strictly typed Typer + Rich CLI entrypoint."""
    return (
        f'"""Command-line interface for `{project_name}`."""\n\n'
        "from __future__ import annotations\n\n"
        "import typer\n"
        "from rich.console import Console\n\n"
        f"from {package_name} import __version__\n\n"
        f'app = typer.Typer(name="{project_name}", add_completion=False, no_args_is_help=True)\n'
        "console = Console()\n\n\n"
        "@app.callback()\n"
        "def main() -> None:\n"
        f'    """CLI entrypoint for `{project_name}`."""\n\n\n'
        "@app.command()\n"
        "def version() -> None:\n"
        '    """Print the installed package version."""\n'
        f'    console.print(f"{project_name} {{__version__}}")\n'
    )


def render_api_module(project_name: str) -> str:
    """Render a cozy, strictly typed FastAPI starter app."""
    return (
        f'"""HTTP API entrypoint for `{project_name}`."""\n\n'
        "from __future__ import annotations\n\n"
        "from fastapi import FastAPI\n\n"
        f'app = FastAPI(title="{project_name}")\n\n\n'
        '@app.get("/health")\n'
        "def health() -> dict[str, str]:\n"
        '    """Return liveness status."""\n'
        '    return {"status": "ok"}\n'
    )


def render_smoke_test(project_name: str, package_name: str, profile: Profile) -> str:
    """Render one real behavioral smoke test for the chosen profile."""
    if profile == "cli":
        return (
            "from __future__ import annotations\n\n"
            "from typer.testing import CliRunner\n\n"
            f"from {package_name} import __version__\n"
            f"from {package_name}.cli import app\n\n"
            "runner = CliRunner()\n\n\n"
            "def test_cli_version_reports_package_version() -> None:\n"
            '    result = runner.invoke(app, ["version"])\n'
            "    assert result.exit_code == 0\n"
            f'    assert "{project_name} " + __version__ in result.stdout\n'
        )
    if profile == "api":
        return (
            "from __future__ import annotations\n\n"
            "from fastapi.testclient import TestClient\n\n"
            f"from {package_name}.api import app\n\n\n"
            "def test_health_endpoint_returns_ok() -> None:\n"
            "    client = TestClient(app)\n"
            '    response = client.get("/health")\n'
            "    assert response.status_code == 200\n"
            '    assert response.json() == {"status": "ok"}\n'
        )
    return (
        "from __future__ import annotations\n\n"
        f"import {package_name}\n\n\n"
        "def test_package_exposes_version() -> None:\n"
        f"    assert isinstance({package_name}.__version__, str)\n"
        f"    assert {package_name}.__version__\n"
    )
