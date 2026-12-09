# TypeScript & Web Toolkit Architecture

This document extends `hypragent`'s "what → how" architecture to **TypeScript** as a first-class standalone language (libraries, CLIs, and HTTP APIs), with **React 19** and **Svelte 5** as optional UI frameworks—applying the same principles of strict deterministic signal, minimal config sprawl, cozy defaults, and full `.vscode/` editor parity.

## First-Class Topologies

TypeScript projects show up in three shapes; `hypragent` supports all of them without forcing unneeded boilerplate onto any of them:

1. **Standalone Pure TypeScript (`lib`, `cli`, `api`):** Zero UI framework, zero DOM, and zero `pyproject.toml` required:
   - `hypragent init my-ts-lib --stack typescript` (default `--profile lib`)
   - `hypragent init my-ts-cli --stack typescript --profile cli` (zero-dep Node `parseArgs` CLI)
   - `hypragent init my-ts-api --stack typescript --profile api` (strict `hono` + `@hono/node-server` API)
   `hypragent` reads its config from a top-level `"hypragent"` key inside `package.json` (or infers defaults automatically on brownfield repos).
2. **Standalone Web App (Optional React or Svelte):** Adds an optional UI framework on top of the exact same strict TypeScript core:
   - `hypragent init my-web --stack typescript --web-framework react`
   - `hypragent init my-web --stack typescript --web-framework svelte`
3. **Full-Stack Python + TypeScript Repo:** A Python backend (`src/<pkg>/`, root `pyproject.toml`) paired with a companion TypeScript package in `web/`:
   - `hypragent init my-app --profile api --with typescript --web-framework svelte` (or omit `--web-framework` for pure TypeScript)
   Root `pyproject.toml` holds `[tool.hypragent]` (including `web_dir = "web"`) and `[tool.rumdl]`, `web/` holds the lean TypeScript config, and **one shared root `.vscode/`** stays synced for both Python and TypeScript.

## Minimizing Config Sprawl

JavaScript and TypeScript repositories notoriously explode into a dozen root dotfiles (`.eslintrc`, `.prettierrc`, `jest.config.js`, `knip.json`, `vitest.config.ts`, `tsconfig.app.json`, `tsconfig.node.json`, etc.). To keep the surface boring and consolidated, every TypeScript package uses **three canonical files**:

1. **`package.json`** — Scripts, dependencies, inline `"knip"` dead-code configuration (no separate `knip.json`), and `"hypragent"` metadata in standalone TypeScript repos.
2. **`tsconfig.json`** — One strict TypeScript configuration (`strict: true`, `noUncheckedIndexedAccess: true`, `verbatimModuleSyntax: true`, `noFallthroughCasesInSwitch: true`, `noImplicitOverride: true`, `isolatedModules: true`). Only split into multiple `tsconfig.*.json` files when distinct runtimes genuinely require it.
3. **`vite.config.ts`** — Unified Vite 8 + Vitest 5 configuration (`defineConfig` from `vitest/config`, eliminating a separate `vitest.config.ts`).

Extras appear **only when needed** (YAGNI):

- `svelte.config.js` and `index.html` only in Svelte web apps (`index.html` only in React/Svelte web apps).
- `pnpm-workspace.yaml` only when `pnpm` or a multi-package workspace requires it.
- `.oxlintrc.json` / `.oxfmtrc.json` only when a repo needs custom overrides beyond CLI defaults (`oxlint --deny-warnings`, `oxfmt`).
- Standalone TypeScript repos install `rumdl` as a devDependency for Markdown checks—no Python or `.rumdl.toml` required.

## Minimal Starter Layouts

Pure TypeScript starters keep zero browser/UI clutter, while optional React and Svelte starters keep thin UI shells backed by pure logic cores so `vitest` and `fast-check` hammer real logic without DOM overhead:

```text
my-ts-lib/                    # --stack typescript [--profile lib|cli|api]
├── package.json              # deps, scripts, inline "knip" & "hypragent"
├── tsconfig.json             # strict TS (Node types, no DOM)
├── vite.config.ts            # Vite lib/Node build + Vitest unified
├── Makefile                  # sync, hooks, fmt, test, check, check-commits
├── AGENTS.md / README.md
├── .githooks/                # managed Conventional Commits hooks
├── .vscode/                  # Oxc + workspace TS SDK + rumdl
└── src/
    ├── index.ts              # (or cli.ts / api.ts + server.ts)
    └── lib/
        ├── state.ts          # pure typed domain logic
        └── state.test.ts     # fast behavioral + fast-check property tests
```

With `--web-framework react` or `--web-framework svelte`, `hypragent init` adds `index.html`, `src/styles/tokens.css`, thin `src/main.{tsx,ts}` + `src/App.{tsx,svelte}` shells (plus `svelte.config.js` for Svelte), still backed by `src/lib/state.ts` and `src/lib/state.test.ts`.

## Mapping TypeScript & Web to the 5-Stage Delivery Loop

| Stage | TypeScript & Web Checks & Guardrails |
| --- | --- |
| **Stage 0 — Deps, Vulns & Shims** | Read-only npm latest-GA audit from `pnpm-lock.yaml`, `pnpm audit` + OSV vulnerability scan, coupled peer-dependency ceiling analysis (for example, `svelte-check`'s `typescript` peer range), and `SHIM(<pkg>):` / `Remove when:` index across `src/` joined against upstream bumps. |
| **Stage 1 — Hygiene, Strict Static & Tests** | `oxfmt --check`, `oxlint --deny-warnings`, `tsc --noEmit` (or `svelte-check` for Svelte), `knip` (unused files, exports, types, and `package.json` deps), `vitest run`, `vite build`, `rumdl check`, `hypragent vscode check`, `hypragent hooks check`, downward-only size ratchets (<= 650 lines TS/TSX, <= 700 lines Svelte, <= 750 lines tests), and static bans on source-scraping (`?raw`, `readFileSync` on `src/`, `import.meta.glob` raw) and cross-test imports. |
| **Stage 2 — Formal Verification** | `fast-check` property-based suites on reducers, parsers, CLI/API routes, and wire decoders (plus `TLA+` / `Quint` when modeling client ↔ server sync protocols), tracked under the same `Synced to commit` drift check. |
| **Stage 3 — Live Validation** | For CLIs/APIs: driving the built Node artifact directly. For optional web UIs: deterministic Playwright smoke gate (Chromium + WebKit: console/page errors, failed requests, CLS, horizontal overflow, a11y checks) followed by tiered real iOS Simulator QA for safe areas, real keyboards, Safari dynamic chrome, rotation, and PWA behavior. |
| **Stage 4 — Performance** | Offline gzip JS/CSS bundle-size ceiling on `dist/` (failing on unexpected dependency bloat), deterministic Vitest compute benchmarks for hot paths, and real-browser FCP + Long Animation Frame (LoAF) jank budgets for web UIs. |

## Cross-Stack Python ↔ TypeScript Parity

In full-stack repos (`python` + `typescript`):

- **Single source of truth for wire contracts:** Shared event names, status unions, and payload constants live in one canonical backend module (`protocol.py`) mirrored in one frontend module (`protocol.ts`), with a fast Stage 1 check failing immediately if either side drifts.
- **Unified dev & build flow (recommended architecture):** Serve the built static `dist/` from the Python backend in production while configuring Vite HMR to proxy API/SSE routes during development—using the exact same auth and wire contracts.
- **Unified root `.vscode/`:** `hypragent vscode sync` writes one `.vscode/settings.json` and `.vscode/extensions.json` covering Python (`ruff` + `ty`), TypeScript (`oxc.oxc-vscode` + workspace TS SDK at `web/node_modules/typescript/lib` + optional `svelte.svelte-vscode`), and Markdown (`rumdl`).

## Complementary `.vscode/` Parity for TypeScript

When `typescript` (or `typescript-web`) is enabled, `hypragent vscode sync` layers these workspace keys alongside Markdown (and Python, if present):

- **Extensions:** `oxc.oxc-vscode`, `rvben.rumdl`, plus `svelte.svelte-vscode` only when `web_framework = "svelte"` (no `even-better-toml` in pure TypeScript repos).
- **Settings:**
  - `"typescript.tsdk"` pointing at the workspace's pinned `node_modules/typescript/lib` (or `web/node_modules/typescript/lib` in full-stack repos) so VS Code never disagrees with `tsc` / `svelte-check`.
  - `"oxc.typeAware": true` and `"editor.codeActionsOnSave": { "source.fixAll.oxc": "explicit" }` on TS/TSX/JS (and Svelte).
  - Single default formatter per file type (`oxc.oxc-vscode` for TS/JS/CSS/JSON/Svelte matching CLI `oxfmt`, `rvben.rumdl` for Markdown)—zero Prettier/ESLint conflicts.
