"""Conventional Commits 1.0.0 parser, validator, git-hook cleanup, and range check."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from hypragent.config import CommitsConfig
from hypragent.fs import atomic_write_text

_HEADER_RE = re.compile(
    r"^(?P<type>[A-Za-z][A-Za-z0-9_-]*)"
    r"(?:\((?P<scope>[^()\r\n]*)\))?"
    r"(?P<breaking>!)?"
    r":(?P<after>.*)$"
)
_AUTOSQUASH_RE = re.compile(r"^(?:fixup|squash|amend)! .+")
_SCISSORS_AUTO_RE = re.compile(r"^([^\s]+) -+ >8 -+\s*$")
_BREAKING_LIKE_RE = re.compile(
    r"^(?P<token>[Bb][Rr][Ee][Aa][Kk][Ii][Nn][Gg][- ][Cc][Hh][Aa][Nn][Gg][Ee])"
    r"(?P<sep>\s*:\s*|\s+#|\s*$)(?P<rest>.*)$"
)
_FOOTER_TOKEN_RE = re.compile(
    r"^(?P<token>[A-Za-z0-9][A-Za-z0-9-]*)(?P<sep>: | #)(?P<value>.*)$"
)
_FOOTER_EMPTY_RE = re.compile(r"^(?P<token>[A-Za-z0-9][A-Za-z0-9-]*)(?P<sep>:| #)\s*$")
_REVERT_RE = re.compile(
    r'^Revert "(?P<subject>.+)"\n\n'
    r"This reverts commit (?P<sha>[0-9a-f]{7,40})\.(?P<tail>.*)$",
    re.DOTALL,
)
_URL_RE = re.compile(r"https?://\S+")

ViolationKind = Literal["spec", "policy"]


class CommitViolation(BaseModel):
    """One deterministic spec or policy finding on a commit message."""

    rule: str
    kind: ViolationKind
    message: str


class CommitCheckResult(BaseModel):
    """Validation outcome for a single commit message."""

    ok: bool
    subject: str
    skipped_reason: str | None = None
    violations: list[CommitViolation] = Field(default_factory=list)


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
    return proc.stdout.strip()


def resolve_git_comment_prefix(repo_root: Path) -> str:
    """Resolve git's comment prefix (`core.commentString` or `core.commentChar`)."""
    comment_str = _git_stdout(repo_root, "config", "--get", "core.commentString")
    if comment_str is not None and comment_str != "":
        return comment_str
    comment_char = _git_stdout(repo_root, "config", "--get", "core.commentChar")
    if comment_char is not None and comment_char != "":
        return comment_char
    return "#"


def should_strip_comments_for_hook(repo_root: Path) -> bool:
    """Respect `commit.cleanup = verbatim` when running as a git hook."""
    cleanup = _git_stdout(repo_root, "config", "--get", "commit.cleanup")
    return cleanup != "verbatim"


def is_git_merge_in_progress(repo_root: Path) -> bool:
    """Detect real git merges via `MERGE_HEAD`, never via subject text."""
    return (
        _git_stdout(repo_root, "rev-parse", "-q", "--verify", "MERGE_HEAD") is not None
    )


def cleanup_git_message(
    raw: str,
    *,
    comment_prefix: str = "#",
    strip_comments: bool = True,
) -> str:
    """Clean a raw git commit message (scissors cut + comment stripping)."""
    lines = [line.rstrip("\r") for line in raw.split("\n")]

    effective_prefix = comment_prefix
    if strip_comments and comment_prefix == "auto":
        effective_prefix = "#"
        for line in lines:
            match = _SCISSORS_AUTO_RE.match(line)
            if match:
                effective_prefix = match.group(1)
                break

    if strip_comments:
        scissors_re = re.compile(rf"^{re.escape(effective_prefix)} -+ >8 -+\s*$")
        cut_lines: list[str] = []
        for line in lines:
            if scissors_re.match(line):
                break
            cut_lines.append(line)
        lines = [line for line in cut_lines if not line.startswith(effective_prefix)]

    lines = [line.rstrip(" \t") for line in lines]

    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()

    collapsed: list[str] = []
    prev_blank = False
    for line in lines:
        is_blank = line == ""
        if is_blank and prev_blank:
            continue
        collapsed.append(line)
        prev_blank = is_blank

    return "\n".join(collapsed)


def _split_paragraphs(lines: list[str]) -> list[list[str]]:
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line == "":
            if current:
                paragraphs.append(current)
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append(current)
    return paragraphs


def _validate_breaking_line(line: str) -> CommitViolation | None:
    match = _BREAKING_LIKE_RE.match(line)
    if not match:
        return None
    token = match.group("token")
    sep = match.group("sep")
    rest = match.group("rest")
    if token not in {"BREAKING CHANGE", "BREAKING-CHANGE"}:
        return CommitViolation(
            rule="spec:rule-12",
            kind="spec",
            message=(
                f"Breaking-change footer token `{token}` must be uppercase "
                "`BREAKING CHANGE` or `BREAKING-CHANGE`."
            ),
        )
    if "#" in sep:
        return CommitViolation(
            rule="spec:rule-12",
            kind="spec",
            message=(
                f"`{token}` footer must use `: ` followed by a description, not `#`."
            ),
        )
    if sep != ": " or not rest.strip():
        return CommitViolation(
            rule="spec:rule-12",
            kind="spec",
            message=f"`{token}:` footer must include a single space and description.",
        )
    return None


def _is_footer_start(line: str) -> bool:
    return bool(
        _BREAKING_LIKE_RE.match(line)
        or _FOOTER_TOKEN_RE.match(line)
        or _FOOTER_EMPTY_RE.match(line)
    )


def _validate_body_and_footers(
    lines: list[str],
    config: CommitsConfig,
    violations: list[CommitViolation],
) -> None:
    if len(lines) < 2:
        return

    if lines[1] != "":
        violations.append(
            CommitViolation(
                rule="spec:rule-6",
                kind="spec",
                message="Body must begin one blank line after the subject.",
            )
        )
        body_lines = lines[1:]
    else:
        body_lines = lines[2:]

    paragraphs = _split_paragraphs(body_lines)
    if not paragraphs:
        return

    # Flag breaking-change footers sitting in earlier paragraphs (not final footers).
    for paragraph in paragraphs[:-1]:
        for line in paragraph:
            if _BREAKING_LIKE_RE.match(line):
                bc_err = _validate_breaking_line(line)
                if bc_err is not None:
                    violations.append(bc_err)
                violations.append(
                    CommitViolation(
                        rule="policy:mid-body-breaking-change",
                        kind="policy",
                        message=(
                            "Place `BREAKING CHANGE:` in the final footer paragraph "
                            "so changelog tools parse it reliably."
                        ),
                    )
                )

    last_para = paragraphs[-1]
    if _is_footer_start(last_para[0]):
        _validate_footer_paragraph(last_para, violations)
    else:
        for line in last_para[1:]:
            if _BREAKING_LIKE_RE.match(line):
                bc_err = _validate_breaking_line(line)
                if bc_err is not None:
                    violations.append(bc_err)
                violations.append(
                    CommitViolation(
                        rule="spec:rule-8",
                        kind="spec",
                        message=(
                            "Footers must be separated from the body by a blank line."
                        ),
                    )
                )

    if config.max_line_length is not None:
        limit = config.max_line_length
        for line in body_lines:
            if len(line) <= limit:
                continue
            if line.startswith(("    ", "\t")) or _URL_RE.search(line):
                continue
            violations.append(
                CommitViolation(
                    rule="policy:line-length",
                    kind="policy",
                    message=(
                        f"Body/footer line exceeds {limit} chars ({len(line)} chars)."
                    ),
                )
            )
            break


def _validate_footer_paragraph(
    paragraph: list[str],
    violations: list[CommitViolation],
) -> None:
    entries: list[tuple[str, list[str]]] = []
    for line in paragraph:
        if _BREAKING_LIKE_RE.match(line):
            bc_err = _validate_breaking_line(line)
            if bc_err is not None:
                violations.append(bc_err)
                entries.append(("BREAKING CHANGE", ["<invalid>"]))
            else:
                token, _, value = line.partition(": ")
                entries.append((token, [value]))
            continue

        match = _FOOTER_TOKEN_RE.match(line)
        if match:
            entries.append((match.group("token"), [match.group("value")]))
            continue

        empty = _FOOTER_EMPTY_RE.match(line)
        if empty:
            entries.append((empty.group("token"), [""]))
            continue

        if entries:
            entries[-1][1].append(line)

    for token, value_lines in entries:
        combined = "\n".join(value_lines).strip()
        if not combined:
            violations.append(
                CommitViolation(
                    rule="spec:rule-8",
                    kind="spec",
                    message=f"Footer `{token}` must have a non-empty value.",
                )
            )


def _validate_header(
    subject: str,
    config: CommitsConfig,
    violations: list[CommitViolation],
) -> None:
    match = _HEADER_RE.match(subject)
    if not match:
        violations.append(
            CommitViolation(
                rule="spec:rule-1",
                kind="spec",
                message=(
                    "Subject must follow `<type>[optional (scope)][optional !]: "
                    "<description>`."
                ),
            )
        )
        return

    commit_type = match.group("type")
    scope = match.group("scope")
    after = match.group("after")

    if scope is not None and not scope.strip():
        violations.append(
            CommitViolation(
                rule="spec:rule-4",
                kind="spec",
                message="Scope in `()` must be non-empty.",
            )
        )

    if not after.startswith(" ") or not after[1:].strip():
        violations.append(
            CommitViolation(
                rule="spec:rule-5",
                kind="spec",
                message="Description must follow `: ` with non-empty text.",
            )
        )
        return

    description = after[1:]
    if description[0].isspace():
        violations.append(
            CommitViolation(
                rule="spec:rule-5",
                kind="spec",
                message="Use a single space between `:` and the description.",
            )
        )

    if config.require_lowercase_type and commit_type != commit_type.lower():
        violations.append(
            CommitViolation(
                rule="policy:lowercase-type",
                kind="policy",
                message=f"Commit type `{commit_type}` must be lowercase.",
            )
        )

    if config.allowed_types is not None:
        allowed_lower = {item.lower() for item in config.allowed_types}
        if commit_type.lower() not in allowed_lower:
            allowed_display = ", ".join(config.allowed_types)
            violations.append(
                CommitViolation(
                    rule="policy:allowed-types",
                    kind="policy",
                    message=(
                        f"Commit type `{commit_type}` is not allowed. "
                        f"Allowed: {allowed_display}."
                    ),
                )
            )

    if scope is not None and config.require_lowercase_scope and scope != scope.lower():
        violations.append(
            CommitViolation(
                rule="policy:lowercase-scope",
                kind="policy",
                message=f"Commit scope `({scope})` must be lowercase.",
            )
        )

    if config.forbid_trailing_period and description.rstrip().endswith("."):
        violations.append(
            CommitViolation(
                rule="policy:trailing-period",
                kind="policy",
                message="Subject description must not end with a trailing period.",
            )
        )

    if config.max_header_length is not None and len(subject) > config.max_header_length:
        violations.append(
            CommitViolation(
                rule="policy:header-length",
                kind="policy",
                message=(
                    f"Subject exceeds {config.max_header_length} chars "
                    f"({len(subject)} chars)."
                ),
            )
        )


def validate_commit_message(
    raw_message: str,
    config: CommitsConfig,
    *,
    is_hook: bool = False,
    is_merge: bool = False,
    comment_prefix: str = "#",
    strip_comments: bool = False,
) -> CommitCheckResult:
    """Validate one commit message against Conventional Commits 1.0.0 + policy."""
    cleaned = cleanup_git_message(
        raw_message,
        comment_prefix=comment_prefix,
        strip_comments=strip_comments,
    )
    if not cleaned:
        return CommitCheckResult(
            ok=False,
            subject="",
            violations=[
                CommitViolation(
                    rule="spec:rule-1",
                    kind="spec",
                    message="Commit message is empty.",
                )
            ],
        )

    lines = cleaned.split("\n")
    subject = lines[0]

    if is_merge:
        return CommitCheckResult(
            ok=True,
            subject=subject,
            skipped_reason="merge commit (MERGE_HEAD)",
        )

    if _AUTOSQUASH_RE.match(subject):
        if is_hook and config.allow_autosquash_in_hook:
            return CommitCheckResult(
                ok=True,
                subject=subject,
                skipped_reason="autosquash commit allowed in local hook",
            )
        return CommitCheckResult(
            ok=False,
            subject=subject,
            violations=[
                CommitViolation(
                    rule="policy:autosquash",
                    kind="policy",
                    message=(
                        "Autosquash commits (`fixup!`, `squash!`, `amend!`) "
                        "must be squashed before landing."
                    ),
                )
            ],
        )

    violations: list[CommitViolation] = []
    _validate_header(subject, config, violations)
    _validate_body_and_footers(lines, config, violations)
    return CommitCheckResult(ok=not violations, subject=subject, violations=violations)


def rewrite_revert_message(raw_message: str) -> str | None:
    """Rewrite git's default `Revert "..."` message into spec FAQ format."""
    normalized = raw_message.replace("\r\n", "\n")
    match = _REVERT_RE.match(normalized)
    if not match:
        return None
    raw_subject = match.group("subject").strip()
    subject = raw_subject.rstrip(".") or raw_subject
    sha = match.group("sha")
    tail = match.group("tail").lstrip("\n")
    base = f"revert: {subject}\n\nRefs: {sha}\n"
    if tail:
        return f"{base}\n{tail}"
    return base


def prepare_commit_msg_file(
    msg_file: Path,
    repo_root: Path,
    config: CommitsConfig,
) -> bool:
    """Rewrite default `git revert` messages in `prepare-commit-msg` hook."""
    if not config.rewrite_revert_hook:
        return False
    raw = msg_file.read_text(encoding="utf-8")
    normalized = raw.replace("\r\n", "\n")
    match = _REVERT_RE.match(normalized)
    if not match:
        return False
    sha = match.group("sha")
    if _git_stdout(repo_root, "cat-file", "-t", sha) != "commit":
        return False
    rewritten = rewrite_revert_message(raw)
    if rewritten is None:
        return False
    atomic_write_text(msg_file, rewritten)
    return True


def _resolve_base_ref(repo_root: Path, explicit_base: str | None) -> str:
    if explicit_base is not None and explicit_base != "":
        if _git_stdout(repo_root, "rev-parse", "--verify", "-q", explicit_base) is None:
            raise ValueError(f"Base ref `{explicit_base}` does not exist in git.")
        return explicit_base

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
    """Validate non-merge commits since merge-base with target branch (or rev_range)."""
    if rev_range is not None and rev_range != "":
        resolved_range = rev_range
    else:
        target_base = _resolve_base_ref(repo_root, base)
        merge_base = _git_stdout(repo_root, "merge-base", target_base, "HEAD")
        if merge_base is None:
            raise ValueError(
                f"Cannot compute merge-base between `{target_base}` and `HEAD`."
            )
        resolved_range = f"{merge_base}..HEAD"

    proc = subprocess.run(
        ["git", "rev-list", "--no-merges", resolved_range],
        cwd=repo_root,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ValueError(
            f"Invalid git revision range `{resolved_range}`: {proc.stderr.strip()}"
        )

    shas = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    reports: list[RangeCommitReport] = []
    for sha in shas:
        msg_proc = subprocess.run(
            ["git", "show", "-s", "--format=%B", sha],
            cwd=repo_root,
            text=True,
            capture_output=True,
            check=True,
        )
        result = validate_commit_message(
            msg_proc.stdout,
            config,
            is_hook=False,
            is_merge=False,
            strip_comments=False,
        )
        reports.append(RangeCommitReport(sha=sha, result=result))

    all_ok = all(report.result.ok for report in reports)
    return RangeCheckResult(
        ok=all_ok,
        rev_range=resolved_range,
        checked=len(reports),
        commits=reports,
    )
