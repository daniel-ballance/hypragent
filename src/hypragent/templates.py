"""Cozy, boring, lint-clean seed-once templates for `hypragent init`."""

from __future__ import annotations

from hypragent.config import Profile, Stack, has_typescript_stack


def _future_header(future_annotations: bool) -> str:
    return "from __future__ import annotations\n\n" if future_annotations else ""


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
    web_verify = (
        f"pnpm --dir {web_dir} run fmt:check\n"
        f"pnpm --dir {web_dir} run lint\n"
        f"pnpm --dir {web_dir} run check\n"
        f"pnpm --dir {web_dir} run deadcode\n"
        f"pnpm --dir {web_dir} test\n"
        f"pnpm --dir {web_dir} run build\n"
        if web_dir is not None
        else ""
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
        "uv run ruff format --check .\n"
        "uv run ruff check .\n"
        "uv run ty check\n"
        "uv run deptry src\n"
        "uv run vulture\n"
        "uv run rumdl check .\n"
        "uv run pytest\n"
        f"{web_verify}"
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


def render_makefile(project_name: str, *, web_dir: str | None = None) -> str:
    """Render a self-documenting `Makefile` delegating hooks and commits to CLI."""
    pnpm_var = "PNPM ?= pnpm\n" if web_dir is not None else ""
    web_sync = f"\t$(PNPM) --dir {web_dir} install\n" if web_dir is not None else ""
    web_fmt = f"\t$(PNPM) --dir {web_dir} run fmt\n" if web_dir is not None else ""
    web_check = (
        f"\t$(PNPM) --dir {web_dir} run fmt:check\n"
        f"\t$(PNPM) --dir {web_dir} run lint\n"
        f"\t$(PNPM) --dir {web_dir} run check\n"
        f"\t$(PNPM) --dir {web_dir} run deadcode\n"
        f"\t$(PNPM) --dir {web_dir} test\n"
        f"\t$(PNPM) --dir {web_dir} run build\n"
        if web_dir is not None
        else ""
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
        'test: ## Run pytest suite (override via PYTEST_ARGS="-k ...")\n'
        "\t$(UV) run pytest $(PYTEST_ARGS)\n\n"
        "check-commits: ## Validate commits since merge-base with target branch\n"
        "\t$(HYPRAGENT) commits check --range "
        '$(if $(COMMIT_BASE),--base "$(COMMIT_BASE)")\n\n'
        "check: ## Run full Stage 1 verification gate\n"
        "\t$(UV) run ruff format --check .\n"
        "\t$(UV) run ruff check .\n"
        "\t$(UV) run ty check\n"
        "\t$(UV) run deptry src\n"
        "\t$(UV) run vulture\n"
        "\t$(UV) run rumdl check .\n"
        "\t$(UV) run pytest\n"
        f"{web_check}"
        "\tgit diff --check\n"
    )


def render_ci_workflow(*, web_dir: str | None = None) -> str:
    """Render a fast GitHub Actions Stage 1 verification workflow."""
    web_setup = (
        "\n"
        "      - name: Install pnpm\n"
        "        uses: pnpm/action-setup@v4\n\n"
        "      - name: Setup Node.js\n"
        "        uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: '22'\n"
        "          cache: 'pnpm'\n"
        f"          cache-dependency-path: {web_dir}/pnpm-lock.yaml\n\n"
        "      - name: Install TypeScript dependencies\n"
        f"        run: pnpm --dir {web_dir} install --frozen-lockfile\n"
        if web_dir is not None
        else ""
    )
    web_checks = (
        f"          pnpm --dir {web_dir} run fmt:check\n"
        f"          pnpm --dir {web_dir} run lint\n"
        f"          pnpm --dir {web_dir} run check\n"
        f"          pnpm --dir {web_dir} run deadcode\n"
        f"          pnpm --dir {web_dir} test\n"
        f"          pnpm --dir {web_dir} run build\n"
        if web_dir is not None
        else ""
    )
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
        "      - uses: actions/checkout@v4\n"
        "        with:\n"
        "          fetch-depth: 0\n\n"
        "      - name: Install uv\n"
        "        uses: astral-sh/setup-uv@v5\n"
        "        with:\n"
        "          enable-cache: true\n\n"
        "      - name: Sync environment\n"
        "        run: uv sync\n"
        f"{web_setup}\n"
        "      - name: Run static checks and tests\n"
        "        run: |\n"
        "          uv run ruff format --check .\n"
        "          uv run ruff check .\n"
        "          uv run ty check\n"
        "          uv run deptry src\n"
        "          uv run vulture\n"
        "          uv run rumdl check .\n"
        "          uv run pytest\n"
        f"{web_checks}"
        "          git diff --check\n\n"
        "      - name: Validate PR commits and title\n"
        "        if: github.event_name == 'pull_request'\n"
        "        env:\n"
        "          PR_TITLE: ${{ github.event.pull_request.title }}\n"
        "          BASE_REF: origin/${{ github.base_ref }}\n"
        "        run: |\n"
        '          uvx hypragent commits check --range --base "$BASE_REF"\n'
        '          uvx hypragent commits check --message "$PR_TITLE"\n'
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
    env_prefix = f"{package_name.upper()}_"
    return (
        f'"""Centralized configuration for `{project_name}`."""\n\n'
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
    return (
        f'"""Command-line interface for `{project_name}`."""\n\n'
        f"{_future_header(future_annotations)}"
        "import typer\n"
        "from rich.console import Console\n\n"
        f"from {package_name} import __version__\n\n"
        "app = typer.Typer(\n"
        f'    name="{project_name}",\n'
        "    add_completion=False,\n"
        "    no_args_is_help=True,\n"
        ")\n"
        "console = Console()\n\n\n"
        "@app.callback()\n"
        "def main() -> None:\n"
        f'    """CLI entrypoint for `{project_name}`."""\n\n\n'
        "@app.command()\n"
        "def version() -> None:\n"
        '    """Print the installed package version."""\n'
        f'    console.print(f"{project_name} {{__version__}}")\n'
    )


def render_api_module(
    project_name: str,
    *,
    future_annotations: bool = True,
) -> str:
    """Render a cozy, strictly typed FastAPI starter app."""
    return (
        f'"""HTTP API entrypoint for `{project_name}`."""\n\n'
        f"{_future_header(future_annotations)}"
        "from fastapi import FastAPI\n\n"
        f'app = FastAPI(title="{project_name}")\n\n\n'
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
    """Render one real behavioral smoke test for the chosen profile."""
    future = _future_header(future_annotations)
    if profile == "cli":
        return (
            f"{future}"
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
            f"{future}"
            "from fastapi.testclient import TestClient\n\n"
            f"from {package_name}.api import app\n\n\n"
            "def test_health_endpoint_returns_ok() -> None:\n"
            "    client = TestClient(app)\n"
            '    response = client.get("/health")\n'
            "    assert response.status_code == 200\n"
            '    assert response.json() == {"status": "ok"}\n'
        )
    return (
        f"{future}"
        f"import {package_name}\n\n\n"
        "def test_package_exposes_version() -> None:\n"
        f"    assert isinstance({package_name}.__version__, str)\n"
        f"    assert {package_name}.__version__\n"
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
    one_line_cmd = (
        f'    code = "import json, sys, {package_name}; '
        'print(json.dumps(sorted(sys.modules)))"\n'
    )
    code_stmt = (
        one_line_cmd
        if len(one_line_cmd.rstrip("\n")) <= 88
        else (
            "    code = (\n"
            f'        "import json, sys, {package_name}; "\n'
            '        "print(json.dumps(sorted(sys.modules)))"\n'
            "    )\n"
        )
    )
    return (
        '"""Deterministic `sys.modules` startup-budget test."""\n\n'
        f"{future}"
        "import json\n"
        "import subprocess\n"
        "import sys\n\n"
        f"_FORBIDDEN_ON_LEAF_IMPORT = ({mods})\n\n\n"
        "def test_leaf_package_import_stays_lazy() -> None:\n"
        f"{code_stmt}"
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
