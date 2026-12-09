# TypeScript Golden Stack (with Optional React & Svelte)

Prioritize fast, strict, low-ceremony TypeScript tooling that delivers immediate deterministic signal—whether you are writing a standalone TypeScript library, CLI, or Node service, or layering an optional React or Svelte UI shell on top of pure TypeScript logic cores.

## Blessed Go-Tos

| Use case | Go-to | Avoid / Standardize Away From |
| --- | --- | --- |
| Package manager & workspaces | `pnpm` (`--frozen-lockfile`) | Mixed `npm`/`yarn`/`pnpm` lockfiles |
| Bundler & dev server | `vite` | Legacy `webpack` setups |
| Type checking | `typescript` (`strict: true`) + `svelte-check` (Svelte) / `tsc --noEmit` (React/TS) | Loose `tsconfig` or `any` escape hatches |
| Formatting | `oxfmt` | Prettier sprawl or formatter conflicts with linters |
| Linting | `oxlint` (`--deny-warnings`) | Slow multi-plugin ESLint sprawling configs unless a specific rule is missing |
| Dead code, exports & unused deps | `knip` | Unused components, orphan helpers, stale `package.json` deps |
| Markdown linting & formatting | `rumdl` | Unlinted docs and agent skill files |
| Unit, component & bench testing | `vitest` | Slow legacy test runners |
| Property-based testing | `fast-check` | Hardcoded example-only tests on parsers/reducers |
| HTTP APIs (standalone TS) | `hono` + `@hono/node-server` | Heavy framework boilerplate with loose typing |
| Live browser & mobile validation | Playwright (Chromium + WebKit) + real iOS Simulators | Relying solely on jsdom / happy-dom |
| Optional web UI frameworks | **React Web** or **Svelte 5** (runes)—optional; pick at most one per app | Requiring a UI framework for pure TS packages, or mixing frameworks inside one app |

## TypeScript & Web-Specific "What" Invariants

1. **Strict TypeScript by default:**
   - Enable `strict: true`, `noUncheckedIndexedAccess: true`, and `verbatimModuleSyntax: true`.
   - Treat `any` and `@ts-ignore` as code smells; narrow `unknown` cleanly at API and storage boundaries.
   - Treat all linter warnings as errors (`oxlint --deny-warnings`) and fail gates on unused files, exports, or dependencies (`knip`).

2. **Thin UI shells, pure logic cores:**
   - Keep `.tsx` and `.svelte` components focused on rendering and user wiring; push state transitions, reducers, wire decoding, formatting, and sorting into pure `.ts` modules.
   - Pure state modules are trivial to test deterministically with `vitest` and `fast-check` in milliseconds, without mounting DOM trees.

3. **Single source of truth for wire contracts:**
   - Mirror backend wire constants and schemas (e.g., Python ↔ TypeScript) in one canonical protocol module and verify parity mechanically so frontend and backend never drift silently.

4. **Behavioral tests & real-browser truth:**
   - Ban source-scraping tests (`?raw`, `readFileSync` on `src/`, `import.meta.glob` with `raw`) and cross-test imports.
   - Use `vitest` for fast deterministic logic and reducer properties, and Playwright + real iOS Simulators for real layout, safe areas, keyboards, Safari/WebKit quirks, accessibility, console errors, and paint performance.

5. **Bundle & render performance budgets:**
   - Gate production gzip JS/CSS bundle growth explicitly (e.g., catch unexpected dependency bloat on upgrades or refactors).
   - Lazy-load heavy optional views, editors, and highlighters; measure render compute, First Contentful Paint, CLS, and main-thread jank (Long Animation Frames) instead of guessing.
