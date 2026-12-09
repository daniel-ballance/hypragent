"""Cozy, boring, lint-clean seed-once templates for TypeScript projects."""

from __future__ import annotations

from hypragent.config import Profile, WebFramework


def render_ts_gitignore() -> str:
    """Render a minimal `.gitignore` for standalone TypeScript projects."""
    lines = [
        "# Node & TypeScript tooling",
        "node_modules/",
        "dist/",
        ".vite/",
        "coverage/",
        "*.tsbuildinfo",
        "",
        "# OS / editor local state",
        ".DS_Store",
        "*.swp",
        "",
    ]
    return "\n".join(lines)


def render_vite_config(
    *,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
) -> str:
    """Render a unified `vite.config.ts` covering both Vite and Vitest."""
    if framework == "react":
        return (
            'import react from "@vitejs/plugin-react";\n'
            'import { defineConfig } from "vitest/config";\n\n'
            "export default defineConfig({\n"
            "  plugins: [react()],\n"
            "  test: {\n"
            '    environment: "node",\n'
            "  },\n"
            "});\n"
        )
    if framework == "svelte":
        return (
            'import { svelte } from "@sveltejs/vite-plugin-svelte";\n'
            'import { defineConfig } from "vitest/config";\n\n'
            "export default defineConfig({\n"
            "  plugins: [svelte()],\n"
            "  test: {\n"
            '    environment: "node",\n'
            "  },\n"
            "});\n"
        )

    entry_map: dict[Profile, tuple[str, str]] = {
        "lib": ("src/index.ts", "index"),
        "cli": ("src/cli.ts", "cli"),
        "api": ("src/server.ts", "server"),
    }
    entry, file_name = entry_map[profile]
    externals = (
        '[/^node:/, "hono", "@hono/node-server"]' if profile == "api" else "[/^node:/]"
    )
    output_block = (
        '\n      output: {\n        banner: "#!/usr/bin/env node",\n      },'
        if profile == "cli"
        else ""
    )
    return (
        'import { defineConfig } from "vitest/config";\n\n'
        "export default defineConfig({\n"
        "  build: {\n"
        "    lib: {\n"
        f'      entry: "{entry}",\n'
        '      formats: ["es"],\n'
        f'      fileName: "{file_name}",\n'
        "    },\n"
        "    rolldownOptions: {\n"
        f"      external: {externals},{output_block}\n"
        "    },\n"
        "  },\n"
        "  test: {\n"
        '    environment: "node",\n'
        "  },\n"
        "});\n"
    )


def render_svelte_config() -> str:
    """Render minimal `svelte.config.js` (emitted only for Svelte apps)."""
    return (
        'import { vitePreprocess } from "@sveltejs/vite-plugin-svelte";\n\n'
        "export default {\n"
        "  preprocess: vitePreprocess(),\n"
        "};\n"
    )


def render_index_html(project_name: str, framework: WebFramework) -> str:
    """Render minimal `index.html` for React or Svelte web apps."""
    entry = "/src/main.tsx" if framework == "react" else "/src/main.ts"
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "  <head>\n"
        '    <meta charset="UTF-8" />\n'
        '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
        f"    <title>{project_name}</title>\n"
        "  </head>\n"
        "  <body>\n"
        '    <div id="app"></div>\n'
        f'    <script type="module" src="{entry}"></script>\n'
        "  </body>\n"
        "</html>\n"
    )


def render_tokens_css() -> str:
    """Render minimal plain CSS design tokens and base reset."""
    return (
        ":root {\n"
        "  --color-bg: #f8fafc;\n"
        "  --color-fg: #0f172a;\n"
        "  --color-accent: #2563eb;\n"
        "  --space-sm: 0.5rem;\n"
        "  --space-md: 1rem;\n"
        "  --radius-sm: 0.375rem;\n"
        "}\n\n"
        "body {\n"
        "  margin: 0;\n"
        "  font-family: system-ui, -apple-system, sans-serif;\n"
        "  background: var(--color-bg);\n"
        "  color: var(--color-fg);\n"
        "}\n\n"
        "main {\n"
        "  max-width: 40rem;\n"
        "  margin: 0 auto;\n"
        "  padding: var(--space-md);\n"
        "}\n\n"
        "button {\n"
        "  padding: var(--space-sm) var(--space-md);\n"
        "  border: 0;\n"
        "  border-radius: var(--radius-sm);\n"
        "  background: var(--color-accent);\n"
        "  color: #ffffff;\n"
        "  cursor: pointer;\n"
        "}\n"
    )


def render_state_ts() -> str:
    """Render a pure TypeScript domain state module (zero DOM dependencies)."""
    return (
        "export interface CounterState {\n"
        "  readonly count: number;\n"
        "}\n\n"
        "export function createCounter(initial = 0): CounterState {\n"
        "  return { count: initial };\n"
        "}\n\n"
        "export function increment(state: CounterState, step = 1): CounterState {\n"
        "  return { count: state.count + step };\n"
        "}\n\n"
        "export function reset(): CounterState {\n"
        "  return { count: 0 };\n"
        "}\n"
    )


def render_state_test_ts() -> str:
    """Render behavioral + `fast-check` property tests for `src/lib/state.ts`."""
    return (
        'import fc from "fast-check";\n'
        'import { describe, expect, it } from "vitest";\n\n'
        'import { createCounter, increment, reset } from "./state";\n\n'
        'describe("counter state", () => {\n'
        '  it("increments and resets predictably", () => {\n'
        "    const initial = createCounter();\n"
        "    expect(initial.count).toBe(0);\n"
        "    expect(increment(initial).count).toBe(1);\n"
        "    expect(reset().count).toBe(0);\n"
        "  });\n\n"
        '  it("preserves additive step arithmetic across arbitrary integers", () => {\n'
        "    fc.assert(\n"
        "      fc.property(\n"
        "        fc.integer({ min: -10_000, max: 10_000 }),\n"
        "        fc.integer({ min: -10_000, max: 10_000 }),\n"
        "        fc.integer({ min: -10_000, max: 10_000 }),\n"
        "        (start, a, b) => {\n"
        "          const step1 = increment(createCounter(start), a);\n"
        "          const sequential = increment(step1, b);\n"
        "          const combined = increment(createCounter(start), a + b);\n"
        "          expect(sequential.count).toBe(combined.count);\n"
        "        },\n"
        "      ),\n"
        "    );\n"
        "  });\n"
        "});\n"
    )


def render_ts_index() -> str:
    """Render a clean pure-TypeScript library entrypoint."""
    re_export = (
        "export { createCounter, increment, reset, type CounterState } "
        'from "./lib/state";\n'
    )
    return 'export const VERSION = "0.1.0";\n' + re_export


def render_ts_cli(project_name: str) -> str:
    """Render a zero-dependency strictly typed Node CLI entrypoint."""
    return (
        'import { parseArgs } from "node:util";\n'
        'import { pathToFileURL } from "node:url";\n\n'
        'export const VERSION = "0.1.0";\n\n'
        "export interface CliOutput {\n"
        "  readonly exitCode: number;\n"
        "  readonly stdout: string;\n"
        "}\n\n"
        "export function runCli(argv: readonly string[]): CliOutput {\n"
        "  const { values, positionals } = parseArgs({\n"
        "    args: [...argv],\n"
        "    allowPositionals: true,\n"
        "    options: {\n"
        '      help: { type: "boolean", short: "h", default: false },\n'
        '      version: { type: "boolean", short: "v", default: false },\n'
        "    },\n"
        "  });\n"
        '  if (values.version || positionals[0] === "version") {\n'
        f"    return {{ exitCode: 0, stdout: `{project_name} ${{VERSION}}\\n` }};\n"
        "  }\n"
        "  if (values.help || positionals.length === 0) {\n"
        "    return {\n"
        "      exitCode: 0,\n"
        f'      stdout: "Usage: {project_name} [--version | --help]\\n",\n'
        "    };\n"
        "  }\n"
        "  return {\n"
        "    exitCode: 2,\n"
        "    stdout: `Unknown command: ${positionals[0]}\\n`,\n"
        "  };\n"
        "}\n\n"
        "const entryPath = process.argv[1];\n"
        "if (entryPath !== undefined && "
        "import.meta.url === pathToFileURL(entryPath).href) {\n"
        "  const result = runCli(process.argv.slice(2));\n"
        "  process.stdout.write(result.stdout);\n"
        "  process.exitCode = result.exitCode;\n"
        "}\n"
    )


def render_ts_cli_test(project_name: str) -> str:
    """Render behavioral + property tests for `src/cli.ts`."""
    return (
        'import fc from "fast-check";\n'
        'import { describe, expect, it } from "vitest";\n\n'
        'import { VERSION, runCli } from "./cli";\n\n'
        'describe("cli", () => {\n'
        '  it("prints package version on --version", () => {\n'
        '    const result = runCli(["--version"]);\n'
        "    expect(result.exitCode).toBe(0);\n"
        f"    expect(result.stdout).toBe(`{project_name} ${{VERSION}}\\n`);\n"
        "  });\n\n"
        '  it("returns exit code 2 for unknown positional commands", () => {\n'
        "    fc.assert(\n"
        "      fc.property(\n"
        "        fc\n"
        "          .string({ minLength: 1, maxLength: 20 })\n"
        '          .filter((cmd) => !cmd.startsWith("-") && cmd !== "version"),\n'
        "        (cmd) => {\n"
        "          const result = runCli([cmd]);\n"
        "          expect(result.exitCode).toBe(2);\n"
        "          expect(result.stdout).toContain(cmd);\n"
        "        },\n"
        "      ),\n"
        "    );\n"
        "  });\n"
        "});\n"
    )


def render_ts_api() -> str:
    """Render a minimal strictly typed Hono HTTP API module."""
    return (
        'import { Hono } from "hono";\n\n'
        "export function createApp(): Hono {\n"
        "  const app = new Hono();\n"
        '  app.get("/health", (c) => c.json({ status: "ok" }));\n'
        "  return app;\n"
        "}\n"
    )


def render_ts_server() -> str:
    """Render a thin Node server entrypoint for the Hono API."""
    return (
        'import { serve } from "@hono/node-server";\n\n'
        'import { createApp } from "./api";\n\n'
        'const port = Number(process.env["PORT"] ?? "3000");\n'
        "const app = createApp();\n\n"
        "serve({ fetch: app.fetch, port });\n"
    )


def render_ts_api_test() -> str:
    """Render behavioral + `fast-check` tests for `src/api.ts`."""
    return (
        'import fc from "fast-check";\n'
        'import { describe, expect, it } from "vitest";\n\n'
        'import { createApp } from "./api";\n\n'
        'describe("api", () => {\n'
        '  it("returns ok from GET /health", async () => {\n'
        "    const app = createApp();\n"
        '    const response = await app.request("/health");\n'
        "    expect(response.status).toBe(200);\n"
        '    expect(await response.json()).toEqual({ status: "ok" });\n'
        "  });\n\n"
        '  it("returns 404 for arbitrary unknown routes", async () => {\n'
        "    const app = createApp();\n"
        "    await fc.assert(\n"
        "      fc.asyncProperty(\n"
        "        fc.stringMatching(/^[a-z0-9-]+$/)"
        '.filter((slug) => slug !== "health"),\n'
        "        async (slug) => {\n"
        "          const response = await app.request(`/${slug}`);\n"
        "          expect(response.status).toBe(404);\n"
        "        },\n"
        "      ),\n"
        "    );\n"
        "  });\n"
        "});\n"
    )


def render_react_main() -> str:
    """Render a thin React 19 mount entrypoint."""
    return (
        'import { StrictMode } from "react";\n'
        'import { createRoot } from "react-dom/client";\n\n'
        'import "./styles/tokens.css";\n'
        'import { App } from "./App";\n\n'
        'const rootElement = document.getElementById("app");\n'
        "if (rootElement === null) {\n"
        '  throw new Error("Missing #app mount node");\n'
        "}\n\n"
        "createRoot(rootElement).render(\n"
        "  <StrictMode>\n"
        "    <App />\n"
        "  </StrictMode>,\n"
        ");\n"
    )


def render_react_app(project_name: str) -> str:
    """Render a thin React 19 view shell backed by `src/lib/state.ts`."""
    return (
        'import { useState, type ReactElement } from "react";\n\n'
        'import { createCounter, increment, reset } from "./lib/state";\n\n'
        "export function App(): ReactElement {\n"
        "  const [state, setState] = useState(() => createCounter());\n\n"
        "  return (\n"
        "    <main>\n"
        f"      <h1>{project_name}</h1>\n"
        "      <p>Count: {state.count}</p>\n"
        '      <button type="button" onClick={() => setState((s) => increment(s))}>\n'
        "        Increment\n"
        "      </button>\n"
        '      <button type="button" onClick={() => setState(reset())}>\n'
        "        Reset\n"
        "      </button>\n"
        "    </main>\n"
        "  );\n"
        "}\n"
    )


def render_svelte_main() -> str:
    """Render a thin Svelte 5 mount entrypoint."""
    return (
        'import { mount } from "svelte";\n\n'
        'import "./styles/tokens.css";\n'
        'import App from "./App.svelte";\n\n'
        'const target = document.getElementById("app");\n'
        "if (target === null) {\n"
        '  throw new Error("Missing #app mount node");\n'
        "}\n\n"
        "mount(App, { target });\n"
    )


def render_svelte_app(project_name: str) -> str:
    """Render a thin Svelte 5 runes view shell backed by `src/lib/state.ts`."""
    return (
        '<script lang="ts">\n'
        '  import { createCounter, increment, reset } from "./lib/state";\n\n'
        "  let counter = $state(createCounter());\n"
        "</script>\n\n"
        "<main>\n"
        f"  <h1>{project_name}</h1>\n"
        "  <p>Count: {counter.count}</p>\n"
        '  <button type="button" onclick={() => (counter = increment(counter))}>\n'
        "    Increment\n"
        "  </button>\n"
        '  <button type="button" onclick={() => (counter = reset())}>Reset</button>\n'
        "</main>\n"
    )


def render_ts_readme_md(
    project_name: str,
    *,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
) -> str:
    """Render a concise, `rumdl`-clean starter `README.md` for TypeScript repos."""
    if framework is not None:
        stack_label = (
            "React + TypeScript" if framework == "react" else "Svelte 5 + TypeScript"
        )
        run_hint = "pnpm run dev"
    elif profile == "cli":
        stack_label = "TypeScript CLI"
        run_hint = "pnpm run build && node dist/cli.js --version"
    elif profile == "api":
        stack_label = "TypeScript HTTP API"
        run_hint = "pnpm run build && pnpm run start"
    else:
        stack_label = "TypeScript"
        run_hint = "pnpm test"

    return (
        f"# {project_name}\n\n"
        f"Bootstrapped with `hypragent` using strict, cozy {stack_label} defaults "
        "consolidated in `package.json`, `tsconfig.json`, and `vite.config.ts`.\n\n"
        "## Quickstart\n\n"
        "```bash\n"
        "pnpm install\n"
        f"{run_hint}\n"
        "```\n\n"
        "## Verification\n\n"
        "```bash\n"
        "pnpm run fmt:check\n"
        "pnpm run lint\n"
        "pnpm run check\n"
        "pnpm run deadcode\n"
        "pnpm test\n"
        "pnpm run build\n"
        "pnpm run md:check\n"
        "```\n"
    )


def render_ts_agents_md(
    project_name: str,
    *,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
) -> str:
    """Render a lean, high-signal starter `AGENTS.md` for TypeScript repos."""
    layout_lines: list[str] = []
    if framework == "react":
        layout_lines.extend(
            [
                "- `src/main.tsx` & `src/App.tsx` — Thin React 19 UI shell.",
                "- `src/lib/state.ts` — Pure TypeScript logic core (zero DOM imports).",
                "- `src/styles/tokens.css` — Minimal design tokens and base reset.",
            ]
        )
    elif framework == "svelte":
        layout_lines.extend(
            [
                "- `src/main.ts` & `src/App.svelte` — Thin Svelte 5 runes UI shell.",
                "- `src/lib/state.ts` — Pure TypeScript logic core (zero DOM imports).",
                "- `src/styles/tokens.css` — Minimal design tokens and base reset.",
                "- `svelte.config.js` — Svelte preprocessor configuration.",
            ]
        )
    elif profile == "cli":
        layout_lines.append("- `src/cli.ts` — Strictly typed Node CLI entrypoint.")
    elif profile == "api":
        layout_lines.extend(
            [
                "- `src/api.ts` — Strictly typed Hono HTTP routes.",
                "- `src/server.ts` — Thin Node server entrypoint.",
            ]
        )
    else:
        layout_lines.extend(
            [
                "- `src/index.ts` — Public library entrypoint.",
                "- `src/lib/state.ts` — Pure TypeScript domain logic.",
            ]
        )

    layout_lines.extend(
        [
            "- `src/**/*.test.ts` — Fast behavioral and `fast-check` property tests.",
            (
                "- `package.json` — Scripts, dependencies, inline `knip` and "
                "`hypragent` config."
            ),
            "- `tsconfig.json` — Strict TypeScript compiler settings.",
            "- `vite.config.ts` — Unified Vite + Vitest configuration.",
            (
                "- `.githooks/` — Managed Conventional Commits wrappers "
                "(`hypragent hooks sync`)."
            ),
            (
                "- `Makefile` — Shortcuts (`make sync`, `make hooks`, "
                "`make fmt`, `make check`, `make check-commits`)."
            ),
            "- `.vscode/` — Workspace editor parity synced with `package.json`.",
        ]
    )
    layout_block = "\n".join(layout_lines)
    return (
        "# AGENTS.md\n\n"
        f"Engineering orientation and hard invariants for `{project_name}`.\n\n"
        "## Orientation\n\n"
        f"{layout_block}\n\n"
        "## Hard Invariants\n\n"
        "1. **Strict TypeScript:** Keep `strict`, `noUncheckedIndexedAccess`, and "
        "`verbatimModuleSyntax` enabled; avoid `any` and `@ts-ignore`.\n"
        "2. **Boring, small modules:** Favor clarity, shallow nesting, and pure "
        "logic modules over god-files.\n"
        "3. **Consolidated config:** Keep scripts, `knip`, and `hypragent` in "
        "`package.json`, Vitest in `vite.config.ts`, and `.vscode/` synced.\n"
        "4. **Conventional Commits:** Follow Conventional Commits 1.0.0 (policy "
        'configured under `"hypragent.commits"` in `package.json`), enforced via '
        "`hypragent hooks sync` and `make check-commits`.\n"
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


def render_ts_makefile(project_name: str) -> str:
    """Render a self-documenting `Makefile` for standalone TypeScript repos."""
    return (
        "SHELL := /usr/bin/env bash\n"
        ".DEFAULT_GOAL := help\n\n"
        "PNPM ?= pnpm\n"
        "HYPRAGENT ?= hypragent\n"
        "VITEST_ARGS ?=\n"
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
        "sync: ## Install TypeScript dependencies with pnpm\n"
        "\t$(PNPM) install\n\n"
        "hooks: ## Sync and activate managed git hooks (.githooks/)\n"
        "\t$(HYPRAGENT) hooks sync\n\n"
        "##@ Verify & Format\n"
        "fmt: ## Auto-format TypeScript and Markdown files\n"
        "\t$(PNPM) run fmt\n"
        "\t$(PNPM) run md:fmt\n\n"
        'test: ## Run Vitest suite (override via VITEST_ARGS="-t ...")\n'
        "\t$(PNPM) test -- $(VITEST_ARGS)\n\n"
        "check-commits: ## Validate commits since merge-base with target branch\n"
        "\t$(HYPRAGENT) commits check --range "
        '$(if $(COMMIT_BASE),--base "$(COMMIT_BASE)")\n\n'
        "check: ## Run full Stage 1 verification gate\n"
        "\t$(PNPM) run fmt:check\n"
        "\t$(PNPM) run lint\n"
        "\t$(PNPM) run check\n"
        "\t$(PNPM) run deadcode\n"
        "\t$(PNPM) test\n"
        "\t$(PNPM) run build\n"
        "\t$(PNPM) run md:check\n"
        "\tgit diff --check\n"
    )


def render_ts_ci_workflow() -> str:
    """Render a fast GitHub Actions Stage 1 workflow for standalone TypeScript repos."""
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
        "        uses: pnpm/action-setup@v4\n\n"
        "      - name: Setup Node.js\n"
        "        uses: actions/setup-node@v4\n"
        "        with:\n"
        "          node-version: '22'\n"
        "          cache: 'pnpm'\n\n"
        "      - name: Install dependencies\n"
        "        run: pnpm install --frozen-lockfile\n\n"
        "      - name: Run static checks and tests\n"
        "        run: |\n"
        "          pnpm run fmt:check\n"
        "          pnpm run lint\n"
        "          pnpm run check\n"
        "          pnpm run deadcode\n"
        "          pnpm test\n"
        "          pnpm run build\n"
        "          pnpm run md:check\n"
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
