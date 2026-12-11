"""Stage 2 formal verification: sync drift, checker dispatch, and bite tests."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.config import (
    IGNORED_SCAN_DIRS,
    HypragentConfig,
    VerifyTarget,
    resolve_project_root,
    validate_repo_relative_path,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import atomic_write_text, clean_subprocess_env

_SPEC_SUFFIXES = (".tla", ".qnt", ".bend", ".lean")
_HEADER_SCAN_LINES = 60
_MAX_OUTPUT_CHARS = 4000
_COVERS_RE = re.compile(r"Covers:\s*(.+)", re.IGNORECASE)
_SYNCED_RE = re.compile(
    r"(?:Synced-To:\s*([0-9a-fA-F]{7,40})\b"
    r"|Synced\s+to\s+commit\s*:?\s*([0-9a-fA-F]{7,40})\b)",
    re.IGNORECASE,
)
_TS_FUNC_RE = re.compile(
    r"^(\s*(?:export\s+)?(?:async\s+)?function\s+\w+[^{]*\{)", re.MULTILINE
)


class VerifyTargetOutcome(BaseModel):
    """Execution and sync-drift result for one Stage 2 verification target."""

    name: str
    spec: str
    covers: list[str] = Field(default_factory=list)
    synced_to: str | None = None
    drifted_files: list[str] = Field(default_factory=list)
    checker_ran: bool = False
    checker_ok: bool | None = None
    bite_checked: bool = False
    bite_caught: bool | None = None
    duration_ms: int = 0
    output: str = ""


class VerifyReport(CheckReport):
    """Structured Stage 2 formal verification report."""

    check: str = "verify"
    stage: int = 2
    targets: list[VerifyTargetOutcome] = Field(default_factory=list)


def _strip_comment_tail(raw: str) -> str:
    cleaned = raw.strip()
    for suffix in ("*/", "*)"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned


def parse_spec_headers(spec_text: str) -> tuple[list[str], str | None]:
    """Parse `Covers:` paths and `Synced-To:` SHA from verification spec headers."""
    covers: list[str] = []
    synced_to: str | None = None
    for line in spec_text.splitlines()[:_HEADER_SCAN_LINES]:
        covers_match = _COVERS_RE.search(line)
        if covers_match:
            tail = _strip_comment_tail(covers_match.group(1))
            for token in re.split(r"[\s,]+", tail):
                stripped = token.strip().strip("`")
                if not stripped:
                    continue
                norm = validate_repo_relative_path(stripped, "Covers")
                if norm not in covers:
                    covers.append(norm)
        sync_match = _SYNCED_RE.search(line)
        if sync_match:
            raw_sha = sync_match.group(1) or sync_match.group(2)
            if isinstance(raw_sha, str) and raw_sha:
                synced_to = raw_sha.lower()
    return covers, synced_to


def _comment_prefix_for_spec(spec_path: Path) -> str:
    suffix = spec_path.suffix.lower()
    if suffix == ".tla":
        return r"\* "
    if suffix == ".lean":
        return "-- "
    if suffix in {".qnt", ".ts", ".tsx", ".js", ".rs"}:
        return "// "
    return "# "


def _git_run(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def _git_head_sha(root: Path) -> str | None:
    proc = _git_run(root, ["rev-parse", "--verify", "-q", "HEAD"])
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha if sha else None


def _git_commit_exists(root: Path, sha: str) -> bool:
    proc = _git_run(root, ["rev-parse", "--verify", "-q", f"{sha}^{{commit}}"])
    return proc.returncode == 0


def _git_drifted_files(
    root: Path,
    synced_to: str,
    covers: list[str],
    *,
    include_uncommitted: bool,
) -> list[str]:
    drifted: set[str] = set()
    committed = _git_run(
        root, ["diff", "--name-only", f"{synced_to}..HEAD", "--", *covers]
    )
    if committed.returncode == 0:
        drifted.update(
            line.strip() for line in committed.stdout.splitlines() if line.strip()
        )
    if include_uncommitted:
        dirty = _git_run(root, ["status", "--porcelain", "--", *covers])
        if dirty.returncode == 0:
            for line in dirty.stdout.splitlines():
                if len(line) >= 4:
                    raw_path = line[3:].strip()
                    if " -> " in raw_path:
                        raw_path = raw_path.split(" -> ", 1)[1].strip()
                    if raw_path:
                        drifted.add(raw_path)
    return sorted(drifted)


def discover_verify_targets(
    root: Path,
    config: HypragentConfig,
) -> list[VerifyTarget]:
    """Combine explicit `[tool.hypragent.verify.targets]` with scanned spec files."""
    targets = list(config.verify.targets)
    seen_specs = {t.spec for t in targets}
    for rel_dir in config.verify.scan_dirs:
        scan_dir = root / rel_dir
        if not scan_dir.is_dir():
            continue
        for path in sorted(scan_dir.rglob("*")):
            rel_parts = path.relative_to(root).parts
            if any(part in IGNORED_SCAN_DIRS for part in rel_parts):
                continue
            if path.is_file() and path.suffix.lower() in _SPEC_SUFFIXES:
                rel_spec = path.relative_to(root).as_posix()
                if rel_spec not in seen_specs:
                    seen_specs.add(rel_spec)
                    targets.append(VerifyTarget(name=rel_spec, spec=rel_spec))
    return targets


def _truncate_output(raw: str) -> str:
    stripped = raw.strip()
    if len(stripped) <= _MAX_OUTPUT_CHARS:
        return stripped
    return stripped[:_MAX_OUTPUT_CHARS] + "\n... (output truncated)"


def _run_checker_command(
    cwd: Path,
    command: list[str],
    *,
    timeout_seconds: int,
    extra_env: dict[str, str] | None = None,
) -> tuple[bool, str]:
    env = clean_subprocess_env()
    if extra_env is not None:
        env.update(extra_env)
    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Checker timed out after {timeout_seconds}s."
    except OSError as exc:
        return False, f"Failed to execute checker `{command[0]}`: {exc}"
    parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
    return proc.returncode == 0, _truncate_output("\n".join(parts))


def _mutate_python_source(text: str) -> str | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.splitlines(keepends=True)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first_stmt = node.body[0]
            insert_idx = first_stmt.lineno - 1
            if (
                isinstance(first_stmt, ast.Expr)
                and isinstance(first_stmt.value, ast.Constant)
                and isinstance(first_stmt.value.value, str)
                and len(node.body) > 1
            ):
                insert_idx = node.body[1].lineno - 1
            target_line = lines[insert_idx]
            indent = target_line[: len(target_line) - len(target_line.lstrip(" \t"))]
            lines.insert(
                insert_idx,
                f'{indent}raise RuntimeError("hypragent-bite-mutation")\n',
            )
            return "".join(lines)
    return None


def _mutate_ts_source(text: str) -> str | None:
    match = _TS_FUNC_RE.search(text)
    if not match:
        return None
    pos = match.end()
    return text[:pos] + '\n  throw new Error("hypragent-bite-mutation");\n' + text[pos:]


def _find_mutable_covered_file(root: Path, covers: list[str]) -> tuple[str, str] | None:
    for rel in covers:
        candidate = root / rel
        if not candidate.is_file():
            continue
        if candidate.suffix == ".py":
            mutated = _mutate_python_source(candidate.read_text(encoding="utf-8"))
            if mutated is not None:
                return rel, mutated
        elif candidate.suffix in {".ts", ".tsx"}:
            mutated = _mutate_ts_source(candidate.read_text(encoding="utf-8"))
            if mutated is not None:
                return rel, mutated
    return None


def _run_mutation_bite_check(
    root: Path,
    target: VerifyTarget,
    covers: list[str],
) -> tuple[bool, bool | None, str]:
    """Verify checker fails when a covered file is mutated in an isolated copy."""
    candidate = _find_mutable_covered_file(root, covers)
    if candidate is None:
        return False, None, ""
    rel_file, mutated_text = candidate

    with tempfile.TemporaryDirectory(prefix="hypragent-bite-") as tmp:
        copy_root = Path(tmp) / "repo"
        skip_copy = {".git", ".venv", "venv", "node_modules", "__pycache__"}

        def _ignore(_src: str, names: list[str]) -> set[str]:
            return {n for n in names if n in skip_copy}

        shutil.copytree(root, copy_root, ignore=_ignore, symlinks=True)
        for shared_env in (".venv", "node_modules"):
            orig_env = root / shared_env
            if orig_env.exists():
                os.symlink(orig_env, copy_root / shared_env)

        (copy_root / rel_file).write_text(mutated_text, encoding="utf-8")
        py_paths = [str(copy_root / "src")] if (copy_root / "src").is_dir() else []
        py_paths.append(str(copy_root))
        existing_py_path = os.environ.get("PYTHONPATH")
        if existing_py_path is not None and existing_py_path != "":
            py_paths.append(existing_py_path)
        bite_env = {
            "UV_NO_SYNC": "1",
            "UV_OFFLINE": "1",
            "PYTHONPATH": os.pathsep.join(py_paths),
        }
        passed_when_mutated, detail = _run_checker_command(
            copy_root,
            target.command,
            timeout_seconds=target.timeout_seconds,
            extra_env=bite_env,
        )
        return True, not passed_when_mutated, detail


def _check_target_drift(
    root: Path,
    target: VerifyTarget,
    covers: list[str],
    synced_to: str | None,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
) -> list[str]:
    missing_covers = [c for c in covers if not (root / c).exists()]
    diagnostics.extend(
        Diagnostic(
            rule="verify:missing-covered-path",
            path=target.spec,
            message=f"Covered path `{missing}` does not exist.",
        )
        for missing in missing_covers
    )
    if not covers:
        diagnostics.append(
            Diagnostic(
                rule="verify:missing-covers",
                path=target.spec,
                message=(
                    f"Target `{target.name}` declares no covered source files "
                    "(`Covers:` header or `covers` config)."
                ),
                hint=(
                    "Add a `Covers: <path>` header to the spec or set `covers` "
                    "under `[tool.hypragent.verify.targets]`."
                ),
            )
        )
        return []
    if missing_covers:
        return []

    if synced_to is None:
        diagnostics.append(
            Diagnostic(
                rule="verify:missing-sync-header",
                path=target.spec,
                message=(
                    f"Target `{target.name}` covers {len(covers)} file(s) but "
                    "has no `Synced-To: <sha>` header."
                ),
                hint=(
                    "Add `Synced-To: <git-sha>` or run "
                    "`hypragent verify --mark-synced`."
                ),
            )
        )
        return []

    if _git_head_sha(root) is None:
        return []
    if not _git_commit_exists(root, synced_to):
        diagnostics.append(
            Diagnostic(
                rule="verify:invalid-sync-sha",
                path=target.spec,
                message=f"`Synced-To: {synced_to}` is not a valid commit in this repo.",
                hint="Re-verify and run `hypragent verify --mark-synced`.",
            )
        )
        return []

    drifted = _git_drifted_files(
        root,
        synced_to,
        covers,
        include_uncommitted=config.verify.fail_on_uncommitted_drift,
    )
    if drifted:
        diagnostics.append(
            Diagnostic(
                rule="verify:sync-drift",
                path=target.spec,
                message=(
                    f"Covered file(s) changed since `{synced_to[:10]}`: "
                    f"{', '.join(drifted)}."
                ),
                hint=(
                    "Audit the diff against the spec, reconcile from code, "
                    "re-verify, and run `hypragent verify --mark-synced`."
                ),
            )
        )
    return drifted


def _evaluate_target(
    root: Path,
    target: VerifyTarget,
    config: HypragentConfig,
    diagnostics: list[Diagnostic],
    *,
    drift_only: bool,
    check_bite: bool,
) -> VerifyTargetOutcome:
    start = time.perf_counter()
    spec_path = root / target.spec
    if not spec_path.is_file():
        diagnostics.append(
            Diagnostic(
                rule="verify:missing-spec",
                path=target.spec,
                message=f"Verification spec `{target.spec}` does not exist.",
            )
        )
        return VerifyTargetOutcome(name=target.name, spec=target.spec)

    header_covers, synced_to = parse_spec_headers(spec_path.read_text(encoding="utf-8"))
    covers = list(dict.fromkeys([*target.covers, *header_covers]))
    drifted = _check_target_drift(root, target, covers, synced_to, config, diagnostics)

    checker_ran = False
    checker_ok: bool | None = None
    output = ""
    if not drift_only and target.command:
        checker_ran = True
        checker_ok, output = _run_checker_command(
            root, target.command, timeout_seconds=target.timeout_seconds
        )
        if not checker_ok:
            detail = output or "non-zero exit"
            diagnostics.append(
                Diagnostic(
                    rule="verify:checker-failed",
                    path=target.spec,
                    message=f"Checker for `{target.name}` failed: {detail}",
                )
            )

    bite_checked = False
    bite_caught: bool | None = None
    if check_bite and checker_ok is True and target.command and covers:
        bite_checked, bite_caught, _ = _run_mutation_bite_check(root, target, covers)
        if bite_checked and bite_caught is False:
            diagnostics.append(
                Diagnostic(
                    rule="verify:no-bite",
                    path=target.spec,
                    message=(
                        f"Checker for `{target.name}` still passed after mutating "
                        "a covered source file (check does not bite)."
                    ),
                )
            )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return VerifyTargetOutcome(
        name=target.name,
        spec=target.spec,
        covers=covers,
        synced_to=synced_to,
        drifted_files=drifted,
        checker_ran=checker_ran,
        checker_ok=checker_ok,
        bite_checked=bite_checked,
        bite_caught=bite_caught,
        duration_ms=elapsed_ms,
        output=output,
    )


def _select_targets(
    root: Path,
    config: HypragentConfig,
    target_filter: str | None,
) -> list[VerifyTarget]:
    targets = discover_verify_targets(root, config)
    if target_filter is None:
        return targets
    filtered = [
        t for t in targets if t.name == target_filter or t.spec == target_filter
    ]
    if not filtered:
        raise ValueError(f"Unknown verify target: {target_filter!r}.")
    return filtered


def check_verify(
    project_root: Path,
    config: HypragentConfig,
    *,
    target_filter: str | None = None,
    drift_only: bool = False,
    check_bite: bool = False,
) -> VerifyReport:
    """Run Stage 2 sync-drift checks, configured checkers, and optional bite tests."""
    root = resolve_project_root(project_root)
    targets = _select_targets(root, config, target_filter)
    if not targets:
        return VerifyReport(
            ok=True,
            targets=[],
            diagnostics=[],
            summary="No formal verification targets configured or discovered.",
        )

    diagnostics: list[Diagnostic] = []
    outcomes = [
        _evaluate_target(
            root,
            target,
            config,
            diagnostics,
            drift_only=drift_only,
            check_bite=check_bite,
        )
        for target in targets
    ]
    return VerifyReport(
        ok=not diagnostics,
        targets=outcomes,
        diagnostics=diagnostics,
        summary=f"Verified {len(outcomes)} formal target(s).",
    )


def _stamp_sync_header(spec_path: Path, head_sha: str) -> str:
    text = spec_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    for idx, line in enumerate(lines[:_HEADER_SCAN_LINES]):
        match = _SYNCED_RE.search(line)
        if match:
            old_sha = match.group(1) or match.group(2)
            if isinstance(old_sha, str) and old_sha:
                lines[idx] = line.replace(old_sha, head_sha, 1)
                return "".join(lines)

    prefix = _comment_prefix_for_spec(spec_path)
    header_line = f"{prefix}Synced-To: {head_sha}\n"
    for idx, line in enumerate(lines[:_HEADER_SCAN_LINES]):
        if _COVERS_RE.search(line):
            lines.insert(idx + 1, header_line)
            return "".join(lines)
    lines.insert(0, header_line)
    return "".join(lines)


def mark_verify_synced(
    project_root: Path,
    config: HypragentConfig,
    *,
    target_filter: str | None = None,
) -> list[str]:
    """Stamp `Synced-To: <HEAD>` onto verified specs after confirming clean covers."""
    root = resolve_project_root(project_root)
    head_sha = _git_head_sha(root)
    if head_sha is None:
        raise ValueError(
            "Cannot run `--mark-synced` outside a git repository with commits."
        )
    targets = _select_targets(root, config, target_filter)
    if not targets:
        raise ValueError("No formal verification targets configured or discovered.")

    updated: list[str] = []
    for target in targets:
        spec_path = root / target.spec
        if not spec_path.is_file():
            raise ValueError(f"Verification spec `{target.spec}` does not exist.")
        header_covers, _ = parse_spec_headers(spec_path.read_text(encoding="utf-8"))
        covers = list(dict.fromkeys([*target.covers, *header_covers]))
        if covers:
            dirty = _git_run(root, ["status", "--porcelain", "--", *covers])
            if dirty.returncode == 0 and dirty.stdout.strip():
                raise ValueError(
                    f"Refusing to stamp `{target.spec}` while covered files have "
                    "uncommitted edits; commit changes first."
                )
        stamped = _stamp_sync_header(spec_path, head_sha)
        atomic_write_text(spec_path, stamped)
        updated.append(target.spec)
    return updated
