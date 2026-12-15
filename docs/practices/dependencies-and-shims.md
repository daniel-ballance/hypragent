# Dependencies and shims

Before adding a library, find out how the repository already handles the
same problem. A second HTTP client means a second set of timeout, retry
and error semantics. A missing capability can justify that cost. Record
which behavior requires it so the next person can revisit the choice.

## Separate upgrade decisions from repeatable builds

A dependency can appear in a lockfile even after the manifest demands an
incompatible version. The [workflow audit](../../evals/reports/workflow-audit/README.md)
demonstrated this by raising the minimum FastAPI version beyond the locked
one. Choose the check that answers your question.

- `hypragent deps` looks up available releases. Review compatibility and
  the affected shims before selecting an upgrade.
- `hypragent deps --offline --strict` checks lock coverage and flags shims
  due for review. A passing name check leaves version compatibility open.
- Frozen checks ask the package manager whether the existing resolution
  still works. Review the lock diff separately when upgrading intentionally.

## Check lockfiles before setup

Run `hypragent gate --frozen --full` to validate the selected stacks offline
before a check or `--sync` can update the environment. Set `frozen = true`
under `[tool.hypragent.gate]` for every gate starting at Stage 0 or 1.
When launching via uv, use `uv run --locked hypragent gate --full --frozen`
so the outer launcher also respects the lock.

The default Stage 0 audit checks dependency names. Frozen mode also asks uv,
pnpm and Cargo to validate resolution. It checks pnpm workspaces on temporary
copies of manifests, locks and package manager configuration, with scripts
and pnpmfile hooks disabled. Missing locks, unavailable offline dependencies
or failed validation stop the run even with `--no-fail-fast`. Built-in sync
and test commands use locked installs. Project scripts and custom commands
remain under your control and can still edit files.

## Dependency workarounds

A shim is temporary code that compensates for a dependency bug or missing
behavior. Prefer the dependency's public API. If a workaround is necessary,
isolate it under `_shims/` and add a regression test that shows why it exists.
Use the locked distribution name, which can differ from its import name.

```python
# src/app/_shims/example.py
import example

# SHIM(example): Preserve duplicate headers dropped by the upstream parser.
# Remove when: example >= 2.10
example.parse_headers = preserve_duplicates
```

- `hypragent shims --json` lists workarounds and justified exceptions.
  Use a real comment, with `Remove when:` on the same line or within the next
  three lines. Empty reasons and placeholders such as `never` and `TBD` fail.
- Stage 1 checks Python attribute writes and deletes on imported objects,
  including simple aliases and `setattr` calls. It also checks direct
  `object.__setattr__` and `object.__delattr__` calls on local objects.
  Put the shim tag on the write or within four lines above it. For deliberate
  non-shim mutations, explain why with a comment such as
  `# ESCAPE(initialize frozen instance):` on the same or preceding line.
- `hypragent deps --offline --strict` and the full gate require review when
  the lock reaches a numeric `package >= version` threshold. Reproduce the
  original failure without the patch. Remove it if the test passes, or
  document what still fails and update the condition. Review uses the selected
  pnpm package's resolution where available. Otherwise all locked versions
  must qualify.
  Prose conditions and prereleases need manual review.
- TypeScript uses `//` or `/* */` tags. Mutation detection is Python-only and
  cannot infer every runtime patch or the truth of a justification. Tests
  are excluded. Configure `quarantine_dirs`, `require_remove_when`,
  `require_tag_on_import_patch` and `require_tag_on_setattr` under
  `[tool.hypragent.shims]` or the equivalent `package.json` section.

For the header example, exercise two values with the same header name
through the application's public API. When the locked version reaches
the threshold, disable the shim in a temporary checkout and rerun that
case. A successful upgrade should let you delete the workaround while
keeping the regression. An import succeeding alone says nothing about
whether both values survived.
