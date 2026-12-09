"""Git subprocess integration for commit hooks, reverts, and merge-base range checks."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.commits import (
    CleanupMode,
    CommitCheckResult,
    extract_revert_parts,
    rewrite_revert_message,
    validate_commit_message,
)
from hypragent.config import CommitsConfig
from hypragent.fs import atomic_write_text


class RangeCommitReport(BaseModel):
    """Validation outcome for one commit in a git revision range."""

    sha: str
    result: CommitCheckResult


class RangeCheckResult(BaseModel):
    """Validation outcome for a git revision range."""

    ok: bool
    rev_range: str
    checked: int
    commits: list[RangeCommitReport] = Field(default_factory=list)


def _git_stdout(repo_root: Path, *args: str) -> str | None:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.rstrip("\r\n")


def resolve_git_comment_prefix(repo_root: Path) -> str:
    """Resolve git's comment prefix (`core.commentString` or `core.commentChar`)."""
    comment_str = _git_stdout(repo_root, "config", "--get", "core.commentString")
    if comment_str is not None and comment_str != "":
        return comment_str
    comment_char = _git_stdout(repo_root, "config", "--get", "core.commentChar")
    if comment_char is not None and comment_char != "":
        return comment_char
    return "#"


def resolve_git_cleanup_mode(repo_root: Path) -> CleanupMode:
    """Resolve git's active `commit.cleanup` mode for hook message cleaning."""
    cleanup = _git_stdout(repo_root, "config", "--get", "commit.cleanup")
    if cleanup == "verbatim":
        return "verbatim"
    if cleanup == "whitespace":
        return "whitespace"
    if cleanup == "scissors":
        return "scissors"
    if cleanup == "strip":
        return "strip"
    # Git sets GIT_EDITOR=: when no editor runs (`-m`, `-F`, `--no-edit`), where
    # default cleanup is `whitespace` (keeping `#` lines) rather than `strip`.
    if os.environ.get("GIT_EDITOR") == ":":
        return "whitespace"
    return "strip"


def is_git_merge_in_progress(repo_root: Path) -> bool:
    """Detect real git merges via `MERGE_HEAD`, never via subject text."""
    return (
        _git_stdout(repo_root, "rev-parse", "-q", "--verify", "MERGE_HEAD") is not None
    )


def prepare_commit_msg_file(
    msg_file: Path,
    repo_root: Path,
    config: CommitsConfig,
    *,
    source: str = "",
) -> bool:
    """Rewrite default `git revert` messages in `prepare-commit-msg` hook."""
    if not config.rewrite_revert_hook:
        return False
    if source in {"merge", "squash", "commit"}:
        return False
    raw = msg_file.read_text(encoding="utf-8")
    parts = extract_revert_parts(raw)
    if parts is None:
        return False
    _, sha, _, _ = parts
    full_sha = _git_stdout(
        repo_root, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}"
    )
    if full_sha is None:
        return False
    rewritten = rewrite_revert_message(
        raw,
        max_header_length=config.max_header_length,
        resolved_sha=full_sha,
    )
    if rewritten is None:
        return False
    atomic_write_text(msg_file, rewritten)
    return True


def _validate_git_ref_token(value: str, flag_name: str) -> str:
    if value.startswith("-"):
        raise ValueError(f"Invalid {flag_name} `{value}`: must not start with `-`.")
    return value


def _resolve_base_ref(repo_root: Path, explicit_base: str | None) -> str:
    if explicit_base is not None and explicit_base != "":
        safe_base = _validate_git_ref_token(explicit_base, "`--base`")
        if (
            _git_stdout(
                repo_root,
                "rev-parse",
                "--verify",
                "-q",
                "--end-of-options",
                safe_base,
            )
            is None
        ):
            raise ValueError(f"Base ref `{safe_base}` does not exist in git.")
        return safe_base

    origin_head = _git_stdout(
        repo_root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"
    )
    candidates = [
        *([] if origin_head is None else [origin_head]),
        "origin/main",
        "origin/master",
        "main",
        "master",
    ]
    for candidate in candidates:
        if _git_stdout(repo_root, "rev-parse", "--verify", "-q", candidate) is not None:
            return candidate
    raise ValueError(
        "Could not determine a target base branch. Pass `--base <ref>` or "
        "`--rev-range <range>` explicitly."
    )


def check_git_range(
    repo_root: Path,
    config: CommitsConfig,
    *,
    base: str | None = None,
    rev_range: str | None = None,
) -> RangeCheckResult:
    """Validate non-merge commits since merge-base with target branch."""
    if rev_range is not None and rev_range != "":
        resolved_range = _validate_git_ref_token(rev_range, "`--rev-range`")
    else:
        target_base = _resolve_base_ref(repo_root, base)
        merge_base = _git_stdout(
            repo_root, "merge-base", "--end-of-options", target_base, "HEAD"
        )
        if merge_base is None:
            raise ValueError(
                f"Cannot compute merge-base between `{target_base}` and `HEAD`."
            )
        resolved_range = f"{merge_base}..HEAD"

    proc = subprocess.run(
        [
            "git",
            "log",
            "--no-merges",
            "-z",
            "--format=%H%x1f%B",
            "--end-of-options",
            resolved_range,
            "--",
        ],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ValueError(
            f"Invalid git revision range `{resolved_range}`: {proc.stderr.strip()}"
        )

    reports: list[RangeCommitReport] = []
    for record in proc.stdout.split("\x00"):
        if not record:
            continue
        sha, sep, message = record.partition("\x1f")
        if not sep:
            continue
        result = validate_commit_message(
            message,
            config,
            is_hook=False,
            is_merge=False,
            strip_comments=False,
        )
        reports.append(RangeCommitReport(sha=sha.strip(), result=result))

    all_ok = all(report.result.ok for report in reports)
    return RangeCheckResult(
        ok=all_ok,
        rev_range=resolved_range,
        checked=len(reports),
        commits=reports,
    )
