# AGENTS.md

- Inspect `pyproject.toml`, `Makefile`, and `uv run hypragent --help` as the
  source of truth for config, boundaries, and commands.
- Prefer public APIs. Isolate dependency workarounds in `_shims/` with
  `SHIM(package): reason` and `Remove when: package >= X.Y` comments.
- Verify changes with `uv run hypragent gate` (or `uv run hypragent gate --full`).
- Use Conventional Commits (`uv run hypragent commits check --range --base main`).
