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
        "lib": (
            f'uv run python -c "import {package_name}; '
            f'print({package_name}.__version__)"'
        ),
        "cli": f"uv run {project_name} --help",
        "api": f"uv run uvicorn {package_name}.api:app --reload",
    }[profile]
    return (
        f"# {project_name}\n\n"
        "Bootstrapped with `hypragent` using strict, cozy Python defaults "
        "consolidated in `pyproject.toml`.\n\n"
        "## Quickstart\n\n"
        "```bash\n"
        "uv sync\n"
        f"{run_hint}\n"
        "```\n\n"
        "## Verification\n\n"
        "```bash\n"
        "uv run ruff format --check .\n"
        "uv run ruff check .\n"
        "uv run ty check\n"
        "uv run rumdl check .\n"
        "uv run pytest\n"
        "```\n"
    )


def render_agents_md(project_name: str, package_name: str, profile: Profile) -> str:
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
    layout_lines.extend(
        [
            "- `tests/` — Fast, deterministic behavioral and property-based tests.",
            (
                "- `pyproject.toml` — Consolidated config (`uv`, `ruff`, `ty`, "
                "`pytest`, `rumdl`, `hypragent`)."
            ),
            "- `.githooks/commit-msg` — Conventional Commits git hook (`make hooks`).",
            (
                "- `Makefile` — Cozy shortcuts (`make sync`, `make hooks`, "
                "`make fmt`, `make check`)."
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
        "3. **Conventional Commits:** Use Conventional Commits (`feat`, `fix`, "
        "`refactor`, `docs`, `test`, `perf`, `chore`, `ci`, `build`, `style`) for "
        "every commit message, enforced via `make hooks` (`.githooks/commit-msg`).\n"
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


def render_commit_msg_hook() -> str:
    """Render a zero-dependency POSIX `commit-msg` hook for Conventional Commits."""
    pattern = (
        "^(feat|fix|refactor|docs|test|perf|chore|ci|build|style)"
        r"(\([a-zA-Z0-9][a-zA-Z0-9._/-]*\))?!?: [^[:space:]].*$"
    )
    return (
        "#!/usr/bin/env sh\n"
        "# Enforce Conventional Commits on commit subjects.\n"
        "set -eu\n\n"
        'msg_file="${1:-}"\n'
        'if [ -z "$msg_file" ] || [ ! -f "$msg_file" ]; then\n'
        '  echo "commit-msg: missing commit message file" >&2\n'
        "  exit 2\n"
        "fi\n\n"
        'subject=""\n'
        'while IFS= read -r line || [ -n "$line" ]; do\n'
        "  line=\"$(printf '%s' \"$line\" | tr -d '\\r')\"\n"
        '  case "$line" in\n'
        '    ""|\\#*) continue ;;\n'
        '    *) subject="$line"; break ;;\n'
        "  esac\n"
        'done < "$msg_file"\n\n'
        'if [ -z "$subject" ]; then\n'
        '  echo "commit-msg: commit message is empty." >&2\n'
        "  exit 1\n"
        "fi\n\n"
        'case "$subject" in\n'
        '  "Merge "*|"Revert \\""*|"fixup! "*|"squash! "*|"amend! "*)\n'
        "    exit 0\n"
        "    ;;\n"
        "esac\n\n"
        f"if printf '%s\\n' \"$subject\" | grep -Eq '{pattern}'; then\n"
        "  exit 0\n"
        "fi\n\n"
        "cat >&2 <<EOF\n"
        "commit-msg: commit subject must follow Conventional Commits:\n"
        "  <type>[optional (scope)][optional !]: <description>\n\n"
        "Allowed types: feat, fix, refactor, docs, test, perf, chore, ci, "
        "build, style\n"
        "Examples:\n"
        "  feat(cli): add status command\n"
        "  fix(core): handle empty payload\n"
        "  docs: document release process\n\n"
        "Got:\n"
        "  $subject\n"
        "EOF\n"
        "exit 1\n"
    )


def render_makefile(project_name: str) -> str:
    """Render a self-documenting `Makefile` with hook, format, and check targets."""
    return (
        "SHELL := /usr/bin/env bash\n"
        ".DEFAULT_GOAL := help\n\n"
        "UV ?= uv\n"
        "PYTEST_ARGS ?=\n"
        "COMMIT_RANGE ?= origin/main..HEAD\n\n"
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
        "sync: ## Sync Python dependencies with uv\n"
        "\t$(UV) sync\n\n"
        "hooks: ## Activate repository git hooks (.githooks/commit-msg)\n"
        "\tgit config core.hooksPath .githooks\n"
        "\tchmod +x .githooks/commit-msg\n"
        '\t@echo "Git hooks active (core.hooksPath=.githooks)."\n\n'
        "##@ Verify & Format\n"
        "fmt: ## Auto-format Python and Markdown files\n"
        "\t$(UV) run ruff format .\n"
        "\t$(UV) run ruff check --fix .\n"
        "\t$(UV) run rumdl fmt .\n\n"
        'test: ## Run pytest suite (override via PYTEST_ARGS="-k ...")\n'
        "\t$(UV) run pytest $(PYTEST_ARGS)\n\n"
        "check-commits: ## Verify commit subjects in COMMIT_RANGE\n"
        "\t@set -euo pipefail; \\\n"
        '\trange="$(COMMIT_RANGE)"; \\\n'
        '\tif ! git rev-parse --verify -q "$${range%%..*}" >/dev/null 2>&1; then \\\n'
        '\t\trange="HEAD"; \\\n'
        "\tfi; \\\n"
        '\tshas=$$(git rev-list --no-merges "$$range" 2>/dev/null || true); \\\n'
        '\tif [ -z "$$shas" ]; then \\\n'
        '\t\techo "No non-merge commits in $$range."; \\\n'
        "\t\texit 0; \\\n"
        "\tfi; \\\n"
        "\ttmp=$$(mktemp); trap 'rm -f \"$$tmp\"' EXIT; \\\n"
        "\tfor sha in $$shas; do \\\n"
        '\t\tgit show -s --format=%B "$$sha" > "$$tmp"; \\\n'
        '\t\tif ! sh .githooks/commit-msg "$$tmp"; then \\\n'
        '\t\t\techo "Commit $$sha failed Conventional Commits check." >&2; \\\n'
        "\t\t\texit 1; \\\n"
        "\t\tfi; \\\n"
        "\tdone; \\\n"
        '\techo "All commits in $$range follow Conventional Commits."\n\n'
        "check: ## Run full Stage 1 verification gate\n"
        "\t$(UV) run ruff format --check .\n"
        "\t$(UV) run ruff check .\n"
        "\t$(UV) run ty check\n"
        "\t$(UV) run rumdl check .\n"
        "\t$(UV) run pytest\n"
        "\tgit diff --check\n"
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
        "          uv run ruff format --check .\n"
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


def render_cli_module(project_name: str, package_name: str) -> str:
    """Render a lean, strictly typed Typer + Rich CLI entrypoint."""
    return (
        f'"""Command-line interface for `{project_name}`."""\n\n'
        "from __future__ import annotations\n\n"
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
