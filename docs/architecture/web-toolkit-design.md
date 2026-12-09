# Web Toolkit Architecture (TypeScript, React Web & Svelte)

This document extends `hypragent`'s "what → how" architecture to the web side—applying the same principles of strict deterministic signal, minimal config sprawl, cozy defaults, and full `.vscode/` editor parity to **TypeScript**, **React Web**, and **Svelte 5**.

## Two First-Class Topologies

Web projects show up in two shapes; `hypragent` should treat both as first-class without forcing awkward boilerplate onto either:

1. **Standalone Web App:** A pure TypeScript + React or Svelte repository (`hypragent init my-web --stack web --framework svelte|react`). No `pyproject.toml` required—`hypragent` reads its config from a top-level `"hypragent"` key inside `package.json`.
2. **Full-Stack Python + Web Repo:** A Python backend (`src/<pkg>/`, root `pyproject.toml`) paired with a frontend package in `web/` (or a `pnpm` workspace for multi-package UIs like `ui/` + `web/`). Root `pyproject.toml` holds `[tool.hypragent]` and `[tool.rumdl]`, `web/` holds the lean web config, and **one shared root `.vscode/`** stays synced for both Python and Web.

## Minimizing Config Sprawl

JavaScript and TypeScript repositories notoriously explode into a dozen root dotfiles (`.eslintrc`, `.prettierrc`, `jest.config.js`, `knip.json`, `vitest.config.ts`, `tsconfig.app.json`, `tsconfig.node.json`, etc.). To keep the surface boring and consolidated, every web package aims for **three canonical files**:

1. **`package.json`** — Scripts, dependencies, inline `"knip"` dead-code configuration (no separate `knip.json`), and `"hypragent"` metadata in standalone web repos.
2. **`tsconfig.json`** — One strict TypeScript configuration (`strict: true`, `noUncheckedIndexedAccess: true`, `verbatimModuleSyntax: true`, `noFallthroughCasesInSwitch: true`, `noImplicitOverride: true`). Only split into multiple `tsconfig.*.json` files when distinct runtimes genuinely require it (for example, Electron main vs. renderer).
3. **`vite.config.ts`** — Unified Vite + Vitest configuration (`defineConfig` from `vitest/config`, eliminating a separate `vitest.config.ts`).

Framework/workspace extras appear **only when needed** (YAGNI):

- `svelte.config.js` only in Svelte apps.
- `pnpm-workspace.yaml` only in multi-package JS/TS workspaces.
- `.oxlintrc.json` / `.oxfmtrc.json` only when a repo needs custom overrides beyond CLI defaults (`oxlint --deny-warnings`, `oxfmt`). *(See Open Decisions below on VoidZero's unified Vite+ option, which folds lint and format into `vite.config.ts` too.)*

## Minimal Starter Layout

Both React and Svelte starters demonstrate **thin UI shells + pure logic cores** from day one so `vitest` and `fast-check` hammer real logic without DOM overhead:

```text
my-web/
├── package.json              # deps, scripts, inline "knip" (+ "hypragent" if standalone)
├── pnpm-lock.yaml
├── tsconfig.json             # strict TS
├── vite.config.ts            # Vite + Vitest unified
├── index.html
├── AGENTS.md                 # lean orientation, invariants, verification commands
├── README.md
├── .gitignore
├── .vscode/
│   ├── settings.json         # Oxc + TS workspace SDK + rumdl (+ Svelte if Svelte)
│   └── extensions.json
└── src/
    ├── main.ts               # thin mount entrypoint
    ├── App.svelte            # (or App.tsx for React) thin view shell
    ├── styles/
    │   └── tokens.css        # minimal design tokens & base reset
    └── lib/
        ├── state.ts          # pure domain/reducer logic (zero DOM imports)
        └── state.test.ts     # fast behavioral + fast-check property tests
```

## Mapping Web to the 5-Stage Delivery Loop

| Stage | Web Checks & Guardrails |
| --- | --- |
| **Stage 0 — Deps, Vulns & Shims** | Read-only npm latest-GA audit from `pnpm-lock.yaml`, `pnpm audit` + OSV vulnerability scan, coupled peer-dependency ceiling analysis (`vite` + framework plugin + `typescript`), and `SHIM(<pkg>):` / `Remove when:` index across `src/` joined against upstream package bumps. |
| **Stage 1 — Hygiene, Strict Static & Tests** | `oxlint --deny-warnings`, `oxfmt --check`, `svelte-check` (Svelte) or `tsc --noEmit` (React/TS), `knip` (unused files, exports, types, and `package.json` deps), `vitest run`, `vite build`, `rumdl check`, `hypragent vscode check`, downward-only size ratchets (<= 650 lines TS/TSX, <= 700 lines Svelte, <= 750 lines tests), and static bans on source-scraping (`?raw`, `readFileSync` on `src/`, `import.meta.glob` raw) and cross-test imports. |
| **Stage 2 — Formal Verification** | `fast-check` property-based suites on reducers, wire decoders, parsers, and UI state transitions (plus `TLA+` / `Quint` when modeling client ↔ server sync protocols), tracked under the same `Synced to commit` drift check. |
| **Stage 3 — Live Validation** | Deterministic Playwright smoke gate (Chromium + WebKit: console/page errors, failed requests, CLS, horizontal overflow, a11y checks) followed by tiered real iOS Simulator QA for safe areas, real keyboards, Safari dynamic chrome, rotation, and PWA behavior—recording uncovered layers explicitly. |
| **Stage 4 — Performance** | Offline gzip JS/CSS bundle-size ceiling on `dist/assets/` (for example, failing when gzip grows > `8 KiB` per extension vs. baseline), deterministic Vitest compute benchmarks for hot render/markdown/diff paths, and real-browser FCP + Long Animation Frame (LoAF) jank budgets. |

## Cross-Stack Python ↔ TypeScript Parity

In full-stack repos (`python` + `typescript-web`):

- **Single source of truth for wire contracts:** Shared event names, status unions, and payload constants live in one canonical backend module (`protocol.py`) mirrored in one frontend module (`protocol.ts`), with a fast Stage 1 check failing immediately if either side drifts.
- **Unified dev & build flow:** Backend serves the built static `dist/` in production while Vite HMR proxies API/SSE routes during development—using the exact same auth and wire contracts.
- **Unified root `.vscode/`:** `hypragent vscode sync` writes one `.vscode/settings.json` and `.vscode/extensions.json` covering Python (`ruff` + `ty`), Web (`oxc.oxc-vscode` + workspace TS SDK + optional `svelte.svelte-vscode`), and Markdown (`rumdl`).

## Complementary `.vscode/` Parity for Web

When `typescript-web` is enabled, `hypragent vscode sync` layers these workspace keys alongside Markdown (and Python, if present):

- **Extensions:** `oxc.oxc-vscode`, `rvben.rumdl`, plus `svelte.svelte-vscode` when `web_framework = "svelte"`.
- **Settings:**
  - `"typescript.tsdk"` pointing at the workspace's pinned `node_modules/typescript/lib` (never letting VS Code's bundled TypeScript disagree with `tsc` / `svelte-check`).
  - `"oxc.typeAware": true` and `"editor.codeActionsOnSave": { "source.fixAll.oxc": "always" }` on TS/TSX/JS (and Svelte).
  - Single default formatter per file type (`oxc.oxc-vscode` / `oxfmt` for TS/JS/CSS/JSON, `svelte.svelte-vscode` for `.svelte`, `rvben.rumdl` for Markdown)—zero Prettier/ESLint conflicts.

## Open Decisions Before Building Web `init`

1. **Standard VoidZero tools vs. unified Vite+ (`vp`):** Should the web stack stay on standard composable `pnpm` + `vite` + `vitest` + `oxlint` + `oxfmt` + `knip` (matching `ara` today), or standardize on VoidZero's unified **Vite+ (`vite-plus` / `vp`)** which also folds lint and format directly into `vite.config.ts`?
2. **Default styling posture:** Plain modern CSS with design tokens (like `ara`, zero extra build/config overhead), Tailwind CSS v4, or plain CSS default with an optional `--with tailwind` flag?
3. **First web build slice:** Start with **standalone web repos** (`hypragent init my-web --stack web --framework svelte|react`), **full-stack Python + Web** (`--profile api --with typescript-web`), or both together via shared web scaffolding modules?
