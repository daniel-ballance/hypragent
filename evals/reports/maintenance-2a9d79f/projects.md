# Two projects with reusable code outside the CLI

These are separate checks on pinned public code from Daniel Ballance's
GitHub. They use a handful of files in disposable offline workspaces.
Neither project contributes model sessions or scores to the Relay study.
The defects below were deliberately introduced in copies.

## agent-framework

The project [split subject logic from its console](https://github.com/daniel-ballance/agent-framework/commit/d0ec0589a614052f2e1fac304fdfa8ef24af16bd)
and later added [unattended automation](https://github.com/daniel-ballance/agent-framework/commit/87009009250e58b6595b7745e2d717368af1fdac)
and a [procurement workshop](https://github.com/daniel-ballance/agent-framework/commit/6f2edc8677d7c4eadb39a6e83bacbe1edec3b637).
The workshop's two domain files were unchanged at the later revision we tested.

- The [renewal logic](https://github.com/daniel-ballance/agent-framework/blob/014a086cdd901691f07f02c3a7df66371befa399/src/agent_core/domain/renewals.py)
  ran with its contract records and Pydantic, without the console or web
  application. We exercised both notice-window endpoints, adjacent dates,
  stale versions, missing owners, spending thresholds and existing approvals.
- The project's [own boundary](https://github.com/daniel-ballance/agent-framework/blob/014a086cdd901691f07f02c3a7df66371befa399/pyproject.toml)
  accepted the original and caught a FastAPI import inserted into the
  domain module. Moving the lower cutoff from inclusive to strict passed
  hygiene and tomorrow's example. It failed the deadline-today assertion.

This is the best candidate for another handoff study. Introduce a validation
error through the web API, then require an unattended job to make the same
decision without the web stack. Check the decision, deadline and reason.

## pi-packages

The [original shared host helper](https://github.com/daniel-ballance/pi-packages/blob/899a9df69dbea6e4a6be7ff25e16c233087497de/shared/host.ts)
and [later version](https://github.com/daniel-ballance/pi-packages/blob/99b5268de6485310d09af4ec49f5bc6115a131cd/shared/host.ts)
both registered duplicate direct tools as deferred on T3, preserved hidden
tools and left ordinary CLI tools alone. We passed synthetic environments
and recorded calls with a stub registrar. We also checked the later helper's
offline command discovery with and without host markers and a live bridge.

Removing the hidden-tool exception in either version preserved the ordinary
direct-tool example. Both copies failed the hidden-tool assertion.
The repository also [turned recurring errors into checks](https://github.com/daniel-ballance/pi-packages/commit/99b5268de6485310d09af4ec49f5bc6115a131cd),
including where host-specific extensions get their shared helper. That is
a good pattern for rules which must hold across packages.

## Reproduce the checks

From `evals/` after `uv run --locked heval prepare ..`, use Node with native
TypeScript support. The [script](../../experiments/project_checks.py)
downloads five files at fixed revisions on the first run and verifies the
selected file digests before execution. Omit `--fetch` to reuse local inputs.

```bash
uv run --locked python experiments/project_checks.py results/checkouts --fetch
```

Only the selected modules run. These checks cover neither complete builds
nor integration with the real hosts. No upstream files are changed.
