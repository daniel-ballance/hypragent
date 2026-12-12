"""GitHub Actions workflows delegating checks to `hypragent gate`."""

from __future__ import annotations

import json
import re
import subprocess
from importlib.metadata import distribution
from pathlib import Path
from urllib.parse import unquote, urlsplit

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.hooks import HYPRAGENT_INSTALL_URL


def _installer_revision() -> str:
    """Use the installation's VCS revision, or the local generator checkout."""
    raw = distribution("hypragent").read_text("direct_url.json")
    metadata = json.loads(raw or "{}")
    revision = str(metadata.get("vcs_info", {}).get("commit_id", ""))
    source = urlsplit(metadata.get("url", ""))
    if source.scheme == "file" and "dir_info" in metadata:
        folder = Path(unquote(source.path))
        if (folder / ".git").exists():
            revision = subprocess.run(
                ["git", "rev-parse", "--verify", "HEAD"],
                cwd=folder,
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
    if re.fullmatch("[0-9a-f]{40}", revision):
        return revision
    # Source archives and wheels may lack VCS provenance. Use a published commit.
    return "b0651c2679c95106b7469c5280faf5305037dba8"


def _render_install_hypragent_step() -> str:
    return (
        "      - name: Install hypragent\n"
        "        run: |\n"
        f"          uv tool install {HYPRAGENT_INSTALL_URL}@{_installer_revision()}\n"
        '          echo "$(uv tool dir --bin)" >> "$GITHUB_PATH"\n'
    )


def _render_commit_check_steps() -> str:
    return (
        "      - name: Validate PR commits and title\n"
        "        if: github.event_name == 'pull_request'\n"
        "        env:\n"
        "          PR_TITLE: ${{ github.event.pull_request.title }}\n"
        "          BASE_REF: origin/${{ github.base_ref }}\n"
        "        run: |\n"
        '          git diff --check "$BASE_REF"...HEAD\n'
        '          if ! git diff --quiet "$BASE_REF"...HEAD -- pyproject.toml '
        "package.json .hypragent/ratchet.json; then\n"
        '            echo "::notice::Review changes to project policy and baselines."\n'
        "          fi\n"
        '          hypragent commits check --range --base "$BASE_REF"\n'
        '          hypragent commits check --message "$PR_TITLE"\n\n'
        "      - name: Validate push commit\n"
        "        if: github.event_name == 'push'\n"
        "        run: |\n"
        "          if git rev-parse --verify -q HEAD~1 >/dev/null; then\n"
        "            hypragent commits check --rev-range HEAD~1..HEAD\n"
        "          else\n"
        '            msg="$(git log -1 --format=%B HEAD)"\n'
        '            hypragent commits check --message "$msg"\n'
        "          fi\n"
    )


def render_ci_workflow(
    *,
    config: HypragentConfig | None = None,
    web_dir: str | None = None,
) -> str:
    """Render a GitHub Actions workflow for Python or full-stack repos."""
    effective = config or HypragentConfig(
        stacks=["python", "typescript"] if web_dir is not None else ["python"],
        web_dir=web_dir or ".",
    )
    has_ts = has_typescript_stack(effective.stacks)
    effective_web_dir = (
        web_dir if web_dir is not None else (effective.web_dir if has_ts else None)
    )
    if effective_web_dir == ".":
        effective_web_dir = "web" if has_ts and "python" in effective.stacks else None

    web_setup = (
        "\n"
        "      - name: Install pnpm\n"
        "        uses: pnpm/action-setup@v4\n"
        "        with:\n"
        "          version: 12\n\n"
        "      - name: Setup Node.js\n"
        "        uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: '22'\n"
        "          cache: 'pnpm'\n"
        f"          cache-dependency-path: {effective_web_dir}/pnpm-lock.yaml\n\n"
        "      - name: Install TypeScript dependencies\n"
        f"        run: pnpm --dir {effective_web_dir} install --frozen-lockfile\n"
        if effective_web_dir is not None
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
        f"{_render_install_hypragent_step()}\n"
        "      - name: Sync environment\n"
        "        run: uv sync --locked\n"
        f"{web_setup}\n"
        "      - name: Run configured verification gate\n"
        "        run: hypragent gate --full\n\n"
        f"{_render_commit_check_steps()}"
    )


def render_ts_ci_workflow() -> str:
    """Render a GitHub Actions workflow for standalone TypeScript repos."""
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
        "      - name: Install pnpm\n"
        "        uses: pnpm/action-setup@v4\n"
        "        with:\n"
        "          version: 12\n\n"
        "      - name: Setup Node.js\n"
        "        uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: '22'\n"
        "          cache: 'pnpm'\n\n"
        "      - name: Install uv\n"
        "        uses: astral-sh/setup-uv@v5\n"
        "        with:\n"
        "          enable-cache: true\n\n"
        f"{_render_install_hypragent_step()}\n"
        "      - name: Install dependencies\n"
        "        run: pnpm install --frozen-lockfile\n\n"
        "      - name: Run configured verification gate\n"
        "        run: hypragent gate --full\n\n"
        f"{_render_commit_check_steps()}"
    )
