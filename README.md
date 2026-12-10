# hypragent

A deterministic CLI toolkit for high-signal **agentic software development**.

## Quickstart

Install `hypragent` as a standalone CLI tool with `uv`:

```bash
uv tool install git+https://github.com/daniel-ballance/hypragent.git
# Or from a local checkout:
uv tool install .
```

Bootstrap a new repo, preview brownfield adoption, or run the verification gate:

```bash
hypragent init my-lib
hypragent init my-cli --profile cli
hypragent init my-ts-lib --stack typescript
hypragent init my-app --profile api --with typescript --web-framework svelte
hypragent init . --dry-run

hypragent hygiene --baseline
hypragent gate
hypragent gate --full
```

Run `hypragent --help` for the full command surface and configure project settings
in `pyproject.toml` (`[tool.hypragent]`) or `package.json["hypragent"]`.

## Scope

Supports **Python**, **Rust via PyO3 + Maturin**, and **TypeScript** (with optional
**React** or **Svelte**), plus workspace-level `.vscode/` parity and managed
Conventional Commits hooks.
