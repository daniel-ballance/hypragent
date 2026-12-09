# Dependencies & Shims

## Goal

Stay on the latest compatible general-availability (GA) version of every dependency, and treat every workaround for an upstream library rough edge as a managed, disposable **shim** rather than permanent codebase rot.

## The Agentic Failure Mode

When a good library has a rough edge—a missing hook, a subtle bug, an ordering quirk—the fast move is to patch around it right where it hurts: monkeypatch an attribute, copy-paste a private import, or add defensive glue across four files.

Months later, upstream fixes the bug (or changes the private API you patched):

- Nobody remembers where the workarounds live or why they existed.
- Dependency upgrades stall because upgrading breaks mysterious scattered patches.
- Stale pins accumulate security vulnerabilities and diverge further from upstream until upgrading becomes a multi-week nightmare.

## What Good Looks Like

### Shim curation: the three non-negotiable properties

When you adopt a library and hit a rough edge, writing a shim to keep moving is a **good** pattern—provided every shim satisfies three invariants:

1. **Isolated:** One upstream gap, one quarantined module (e.g., under `_shims/<upstream>/`), rather than leaking workaround logic across core business code. Where a tiny co-located workaround is unavoidable (such as an unavoidable `object.__setattr__` or monkeypatch), it stays tightly bounded and explicitly marked.
2. **Easily findable:** Every shim carries a consistent, machine-scannable tag naming the upstream package and an explicit retirement condition (for example, `SHIM(<upstream-pkg>): <what is broken>` paired with `Remove when: <concrete upstream condition>`). Generating a complete live index of every active shim should take one trivial scan.
3. **Easily changed or removed:** Core code talks to a clean adapter interface or narrow wrapper so that when upstream fixes the gap, retiring the shim is ideally a single file deletion (`git rm`) plus switching back to the upstream call—and updating the shim when upstream changes internals touches one place.

### Always running the latest compatible versions

- **Fresh by default, not frozen by fear:** Regularly audit direct and key transitive dependencies against latest GA (non-prerelease) releases and known security advisories.
- **Audit read-only first, roll in stages:** Separate *discovery* (inventory, changelogs, vulnerability scan, resolver dry-runs, shim impact analysis) from *execution*. Group upgrades into:
  - **Ready now:** safe patch/minor/security/coordinated-major upgrades with clear verification.
  - **Blocked upstream:** held back only by concrete, named upstream blockers (transitive upper caps, peer-dependency ceilings, unfixed regressions)—not vague hesitation.
- **Coupled shim-and-dependency reviews:** Every dependency audit automatically checks active shims targeting upgraded packages for two questions:
  1. *Does this upgrade break a shim's private assumption?*
  2. *Does this upgrade fix the upstream gap so we can delete the shim?*
- **Verify against regressions, not just passing builds:** Upgrades are verified against behavior, startup/import hygiene, and performance/bundle budgets—and must never silently downgrade or drop optional extras during resolution.

## Anti-Patterns to Reject

- Untagged monkeypatches, private-API reach-ins, or undocumented workarounds.
- Shims without a concrete `Remove when:` exit criterion.
- Pinning old dependency versions indefinitely without a tracked upstream blocker.
- Running blind `upgrade --all` commands that silently drop extras, downgrade siblings, or skip changelog/shim review.
- Keeping a shim alive after upstream has already shipped the fix.
