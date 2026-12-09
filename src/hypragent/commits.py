"""Pure Conventional Commits 1.0.0 parser, validator, and cleanup helpers."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from hypragent.config import CommitsConfig

_HEADER_RE = re.compile(
    r"^(?P<type>[A-Za-z][A-Za-z0-9_-]*)"
    r"(?:\((?P<scope>[^()\r\n]*)\))?"
    r"(?P<breaking>!)?"
    r":(?P<after>.*)$"
)
_AUTOSQUASH_RE = re.compile(r"^(?:fixup|squash|amend)! .+")
_SCISSORS_AUTO_RE = re.compile(r"^([^\s]+) -+ >8 -+\s*$")
_TEMPLATE_AUTO_RE = re.compile(
    r"^([#;@!$%^&|:]) Please enter the commit message for your changes\."
)
_BREAKING_LIKE_RE = re.compile(
    r"^(?P<token>[Bb][Rr][Ee][Aa][Kk][Ii][Nn][Gg][- ][Cc][Hh][Aa][Nn][Gg][Ee])"
    r"(?P<sep>\s*:\s*|\s+#)(?P<rest>.*)$"
)
_UPPER_BREAKING_RE = re.compile(
    r"^(?P<token>BREAKING CHANGE|BREAKING-CHANGE)(?P<sep>\s*:\s*|\s+#)(?P<rest>.*)$"
)
_BARE_BREAKING_RE = re.compile(r"^(?:BREAKING CHANGE|BREAKING-CHANGE)\s*$")
_FOOTER_TOKEN_RE = re.compile(
    r"^(?P<token>[A-Za-z0-9][A-Za-z0-9-]*)(?P<sep>: | #)(?P<value>.*)$"
)
_FOOTER_EMPTY_RE = re.compile(r"^(?P<token>[A-Za-z0-9][A-Za-z0-9-]*)(?P<sep>:| #)\s*$")
_REVERT_STD_RE = re.compile(
    r'^Revert "(?P<subject>[^\n]+)"\n\n'
    r"This reverts commit (?P<sha>[0-9a-f]{7,64})"
    r"(?:, reversing\nchanges made to [0-9a-f]{7,64})?\.(?P<tail>[\s\S]*)$"
)
_REAPPLY_STD_RE = re.compile(
    r'^Reapply "(?P<subject>[^\n]+)"\n\n'
    r"This reverts commit (?P<sha>[0-9a-f]{7,64})"
    r"(?:, reversing\nchanges made to [0-9a-f]{7,64})?\.(?P<tail>[\s\S]*)$"
)
_REVERT_REF_RE = re.compile(
    r"^[^\n]+ \*\*\* SAY WHY WE ARE REVERTING ON THE TITLE LINE \*\*\*\n\n"
    r"This reverts commit (?P<sha>[0-9a-f]{7,64}) "
    r"\((?P<subject>[^\n]+), \d{4}-\d{2}-\d{2}\)"
    r"(?:, reversing\nchanges made to [0-9a-f]{7,64} \([^)]+\))?\.(?P<tail>[\s\S]*)$"
)
_URL_RE = re.compile(r"https?://\S+")

ViolationKind = Literal["spec", "policy"]
CleanupMode = Literal["strip", "scissors", "whitespace", "verbatim"]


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


def _detect_auto_comment_prefix(lines: list[str]) -> str:
    for pattern in (_SCISSORS_AUTO_RE, _TEMPLATE_AUTO_RE):
        for line in lines:
            match = pattern.match(line)
            if match:
                prefix = match.group(1)
                if isinstance(prefix, str):
                    return prefix
    return "#"


def cleanup_git_message(
    raw: str,
    *,
    comment_prefix: str = "#",
    strip_comments: bool = True,
    cleanup_mode: CleanupMode | None = None,
) -> str:
    """Clean a raw git commit message respecting git's cleanup modes."""
    mode: CleanupMode = (
        cleanup_mode
        if cleanup_mode is not None
        else ("strip" if strip_comments else "whitespace")
    )
    if mode == "verbatim":
        return raw.replace("\r\n", "\n")

    lines = [line.rstrip("\r") for line in raw.split("\n")]
    effective_prefix = (
        _detect_auto_comment_prefix(lines)
        if comment_prefix == "auto"
        else comment_prefix
    )

    if mode in {"strip", "scissors"}:
        scissors_re = re.compile(rf"^{re.escape(effective_prefix)} -+ >8 -+\s*$")
        cut_lines: list[str] = []
        for line in lines:
            if scissors_re.match(line):
                break
            cut_lines.append(line)
        lines = cut_lines

    if mode == "strip":
        lines = [line for line in lines if not line.startswith(effective_prefix)]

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


def _split_body_and_footer_paragraphs(
    paragraphs: list[list[str]],
) -> tuple[list[list[str]], list[list[str]]]:
    """Split paragraphs into body paragraphs and trailing footer paragraphs."""
    split_idx = len(paragraphs)
    while split_idx > 0 and _is_footer_start(paragraphs[split_idx - 1][0]):
        split_idx -= 1
    return paragraphs[:split_idx], paragraphs[split_idx:]


def _check_bare_breaking_lines(
    body_lines: list[str],
    config: CommitsConfig,
    violations: list[CommitViolation],
) -> None:
    if not config.forbid_bare_breaking_change:
        return
    violations.extend(
        CommitViolation(
            rule="policy:bare-breaking-change",
            kind="policy",
            message=(
                f"Bare uppercase `{line.strip()}` line is missing "
                "`: <description>`; release tooling will not detect it "
                "as a breaking change."
            ),
        )
        for line in body_lines
        if _BARE_BREAKING_RE.match(line)
    )


def _check_mid_body_breaking_lines(
    body_paragraphs: list[list[str]],
    config: CommitsConfig,
    violations: list[CommitViolation],
) -> None:
    for paragraph in body_paragraphs:
        for idx, line in enumerate(paragraph):
            if not _UPPER_BREAKING_RE.match(line):
                continue
            bc_err = _validate_breaking_line(line)
            if bc_err is not None:
                violations.append(bc_err)
            if idx > 0:
                violations.append(
                    CommitViolation(
                        rule="spec:rule-8",
                        kind="spec",
                        message=(
                            "Footers must be separated from the body by a blank line."
                        ),
                    )
                )
            elif config.forbid_mid_body_breaking_change:
                violations.append(
                    CommitViolation(
                        rule="policy:mid-body-breaking-change",
                        kind="policy",
                        message=(
                            "Place `BREAKING CHANGE:` in the final footer "
                            "paragraph so changelog tools parse it reliably."
                        ),
                    )
                )


def _check_body_line_lengths(
    body_lines: list[str],
    limit: int | None,
    violations: list[CommitViolation],
) -> None:
    if limit is None:
        return
    for line in body_lines:
        if len(line) <= limit:
            continue
        if line.startswith(("    ", "\t")) or _URL_RE.search(line):
            continue
        violations.append(
            CommitViolation(
                rule="policy:line-length",
                kind="policy",
                message=f"Body/footer line exceeds {limit} chars ({len(line)} chars).",
            )
        )
        return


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

    _check_bare_breaking_lines(body_lines, config, violations)
    body_paragraphs, footer_paragraphs = _split_body_and_footer_paragraphs(paragraphs)
    _check_mid_body_breaking_lines(body_paragraphs, config, violations)

    for footer_para in footer_paragraphs:
        _validate_footer_paragraph(footer_para, violations)

    _check_body_line_lengths(body_lines, config.max_line_length, violations)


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
    cleanup_mode: CleanupMode | None = None,
) -> CommitCheckResult:
    """Validate one commit message against Conventional Commits 1.0.0 + policy."""
    cleaned = cleanup_git_message(
        raw_message,
        comment_prefix=comment_prefix,
        strip_comments=strip_comments,
        cleanup_mode=cleanup_mode,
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


def extract_revert_parts(raw_message: str) -> tuple[str, str, str, bool] | None:
    """Extract `(subject, sha, tail, is_reapply)` from git revert/reapply messages."""
    normalized = raw_message.replace("\r\n", "\n")
    is_reapply = False
    match = _REVERT_STD_RE.match(normalized)
    if match is None:
        match = _REAPPLY_STD_RE.match(normalized)
        is_reapply = match is not None
    if match is None:
        match = _REVERT_REF_RE.match(normalized)
    if match is None:
        return None
    subject, sha, tail = match.group("subject"), match.group("sha"), match.group("tail")
    if not (
        isinstance(subject, str) and isinstance(sha, str) and isinstance(tail, str)
    ):
        return None
    return (subject.strip(), sha, tail.lstrip("\n"), is_reapply)


def _format_revert_description(raw_subject: str, *, is_reapply: bool = False) -> str:
    cleaned = raw_subject.strip().rstrip(". ")
    if not cleaned:
        return "reapply commit" if is_reapply else "reverted commit"
    lower = cleaned.lower()
    if is_reapply:
        if lower.startswith("reapply "):
            return cleaned
        return f"reapply {cleaned}"
    if lower.startswith("revert: "):
        inner = cleaned[len("revert: ") :].strip().rstrip(". ")
        if not inner:
            return "reapply commit"
        if inner.lower().startswith("reapply "):
            rest = inner[len("reapply ") :].strip().rstrip(". ")
            return rest or "reverted commit"
        return f"reapply {inner}"
    return cleaned


def rewrite_revert_message(
    raw_message: str,
    *,
    max_header_length: int | None = None,
    resolved_sha: str | None = None,
) -> str | None:
    """Rewrite git's default, reapply, or `revert.reference` message into spec FAQ."""
    parts = extract_revert_parts(raw_message)
    if parts is None:
        return None
    raw_subject, sha, tail, is_reapply = parts
    ref_sha = resolved_sha if resolved_sha is not None and resolved_sha != "" else sha
    desc = _format_revert_description(raw_subject, is_reapply=is_reapply)
    header = f"revert: {desc}"
    if max_header_length is not None and len(header) > max_header_length:
        header = header[:max_header_length].rstrip(" .")
        if len(header) <= len("revert:"):
            header = "revert: change"
    base = f"{header}\n\nRefs: {ref_sha}\n"
    if tail:
        return f"{base}\n{tail}"
    return base
