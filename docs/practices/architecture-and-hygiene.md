# Architecture and hygiene

A change to token accounting should be possible without loading a user
interface. Try removing the display adapter in a temporary copy. Can a
worker still import the accounting function, call it and get the right
answer? The [history benchmark](../../evals/tests/test_history.py) checks
this directly, including cases that work perfectly until the adapter is gone.

## Put the rule where it belongs

- **An invariant** is a promise other code relies on. Keep the calculation
  behind a public function with ordinary data as input and output. Make the
  UI call it. If two consumers need the same private helper, find the module
  that owns the rule and expose that operation deliberately.
- **A heuristic** prompts investigation. A long function might mix input
  validation, state changes and rendering. Extract a responsibility you can
  name and exercise independently. Moving half the lines to a generic helper
  just to meet a cap makes the reader follow two files.
- **A default** saves repeated decisions. A starter can choose a formatter
  and sync editor settings. An existing project can keep its own tools
  through [custom Stage 1 commands](../../README.md#adopt-it-in-an-existing-project).

[Hypragent's own boundaries](../../pyproject.toml) allow Typer and Rich in
the CLI and keep them out of the engines. A direct import rule gives a
useful line number. An [import budget](performance.md) catches transitive
costs. Exercising the core without its adapter tests a third property,
whether the core still works independently.

## Improve existing code incrementally

Run `hypragent hygiene` before choosing a baseline. If a few old files are
oversized, record the exceptions once with `--baseline` and review the
ratchet diff. After extracting a responsibility, run `--update-ratchet`
and review which ceilings fell. Raising a global cap for one old file gives
every new file room to grow. Review a changed baseline like a changed test.

Function length and nesting checks apply to Python. For a Rust extension,
keep the Python-facing API small and test conversions and errors across
the boundary. For a web application, put state transitions in plain
TypeScript so they can run without mounting the view.

## Enforce TypeScript boundaries

For example, set `forbid_imports = [{ from = "packages/core", forbid = ["react"] }]`
under `[tool.hypragent.boundaries]`. The rule covers `react` and `react/...`
subpaths. Packages such as `react-dom` and `react.tools` remain independent.
Hypragent parses TypeScript, TSX and Svelte script blocks with Tree-sitter.
It checks imports, type imports, re-exports, literal `import()` and direct
`require()` calls. Use `source_dirs` for custom workspace layouts.

These checks use the written module name. They do not resolve tsconfig
aliases, computed paths, escaped names or indirect loaders. Direct local
bindings of `require` are recognized in common cases. Use the TypeScript
compiler for full syntax and symbol checking.
