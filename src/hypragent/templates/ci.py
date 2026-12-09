"""GitHub Actions CI workflow templates rendered from the Stage 1 step registry."""

from __future__ import annotations

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.steps import GateStep, stage1_steps


def format_step_command(step: GateStep, *, hypragent_prefix: str) -> str:
    """Render a `GateStep` replacing leading `hypragent` with the target runner."""
    if step.argv and step.argv[0] == "hypragent":
        return " ".join([hypragent_prefix, *step.argv[1:]])
    return step.shell_command()


def _render_check_lines(config: HypragentConfig, *, hypragent_prefix: str) -> str:
    steps = stage1_steps(
        config,
        include_sync=False,
        include_hypragent_checks=True,
    )
    return "\n".join(
        f"          {format_step_command(step, hypragent_prefix=hypragent_prefix)}"
        for step in steps
    )


def _render_commit_check_steps() -> str:
    return (
        "      - name: Validate PR commits and title\n"
        "        if: github.event_name == 'pull_request'\n"
        "        env:\n"
        "          PR_TITLE: ${{ github.event.pull_request.title }}\n"
        "          BASE_REF: origin/${{ github.base_ref }}\n"
        "        run: |\n"
        '          uvx hypragent commits check --range --base "$BASE_REF"\n'
        '          uvx hypragent commits check --message "$PR_TITLE"\n\n'
        "      - name: Validate push commit\n"
        "        if: github.event_name == 'push'\n"
        "        run: uvx hypragent commits check --rev-range HEAD~1..HEAD\n"
    )


def render_ci_workflow(
    *,
    config: HypragentConfig | None = None,
    web_dir: str | None = None,
    hypragent_prefix: str = "uvx hypragent",
) -> str:
    """Render a GitHub Actions Stage 1 workflow for Python or full-stack repos."""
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
    checks_block = _render_check_lines(effective, hypragent_prefix=hypragent_prefix)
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
        "      - name: Run Stage 1 checks and tests\n"
        "        run: |\n"
        f"{checks_block}\n\n"
        f"{_render_commit_check_steps()}"
    )


def render_ts_ci_workflow(*, config: HypragentConfig | None = None) -> str:
    """Render a GitHub Actions Stage 1 workflow for standalone TypeScript repos."""
    effective = config or HypragentConfig(stacks=["typescript"])
    checks_block = _render_check_lines(effective, hypragent_prefix="uvx hypragent")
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
        "      - name: Install uv (for hypragent checks)\n"
        "        uses: astral-sh/setup-uv@v5\n"
        "        with:\n"
        "          enable-cache: true\n\n"
        "      - name: Install dependencies\n"
        "        run: pnpm install --frozen-lockfile\n\n"
        "      - name: Run Stage 1 checks and tests\n"
        "        run: |\n"
        f"{checks_block}\n\n"
        f"{_render_commit_check_steps()}"
    )
