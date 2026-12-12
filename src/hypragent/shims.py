"""Index dependency workarounds and audit imported-object mutations."""

from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

from pydantic import BaseModel, Field, computed_field

from hypragent.config import (
    HypragentConfig,
    ShimsConfig,
    discover_source_files,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.patches import find_patches

_TAG = re.compile(r"(SHIM|ESCAPE)\(([^)]+)\):\s*(.*)")
_PACKAGE = re.compile(r"(?:@[\w.-]+/)?[\w][\w.-]*")
_REMOVE = re.compile(r"Remove when:\s*(.*)", re.IGNORECASE)
_PLACEHOLDER = re.compile(
    r"(?:never|todo|tbd|later|eventually|someday|unknown|n/?a|none|fixme|permanent)"
    r"[\s.!?]*|.*>=\s*(?:x(?:\.y)?|tbd|todo|\?+)",
    re.IGNORECASE,
)
# Skip JS strings before matching comments. Preserve the original line numbers.
_JS_TOKENS = re.compile(
    r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|"""
    r"`(?:\\.|[^`\\])*`|(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
)


class ShimEntry(BaseModel):
    """One dependency workaround and its retirement condition."""

    package: str
    path: str
    line: int
    summary: str
    remove_when: str | None = None
    quarantined: bool = False

    @computed_field
    @property
    def review_at(self) -> str | None:
        """A numeric review threshold is distinct from free-form retirement prose."""
        if self.remove_when is None:
            return None
        match = re.fullmatch(
            rf"{re.escape(self.package)}\s*>=\s*([0-9]+(?:\.[0-9]+)*)(?:\s+.*)?",
            self.remove_when,
            re.IGNORECASE,
        )
        return self.remove_when[match.start(1) : match.end(1)] if match else None


class EscapeEntry(BaseModel):
    """An explicitly justified exception, visible in gate evidence."""

    path: str
    line: int
    reason: str


class ShimReport(CheckReport):
    shims: list[ShimEntry] = Field(default_factory=list)
    escapes: list[EscapeEntry] = Field(default_factory=list)


def _is_quarantined(rel_path: str, quarantine_dirs: list[str]) -> bool:
    parts = Path(rel_path).parent.parts
    return any(
        directory in parts or rel_path.startswith(f"{directory}/")
        for raw in quarantine_dirs
        if (directory := raw.strip("/"))
    )


def _comment_lines(path: Path, text: str) -> list[str]:
    comments = [""] * len(text.splitlines())
    if path.suffix == ".py":
        try:
            for token in tokenize.generate_tokens(io.StringIO(text).readline):
                if token.type == tokenize.COMMENT:
                    comments[token.start[0] - 1] = token.string[1:].strip()
        except (tokenize.TokenError, SyntaxError):
            pass  # Hygiene reports invalid source separately.
        return comments

    offset = line = 0
    for match in _JS_TOKENS.finditer(text):
        if match["comment"] is None:
            continue
        line += text.count("\n", offset, match.start())
        offset = match.start()
        block = match["comment"][2:].removesuffix("*/")
        for index, part in enumerate(block.splitlines(), line):
            comments[index] = part.strip().lstrip("*").strip()
    return comments


def _meaningful(text: str) -> bool:
    return any(c.isalnum() for c in text) and not _PLACEHOLDER.fullmatch(text.strip())


def _retirement(comments: list[str], line: int, summary: str) -> tuple[str, str | None]:
    if match := _REMOVE.search(summary):
        return summary[: match.start()].strip(), summary[match.start(1) :].strip()
    for comment in comments[line : line + 3]:
        if comment.startswith(("SHIM(", "ESCAPE(")):
            break
        if match := _REMOVE.match(comment):
            return summary, comment[match.start(1) :].strip()
    return summary, None


def _index_file(
    path: str, text: str, settings: ShimsConfig, report: ShimReport
) -> set[int]:
    comments = _comment_lines(Path(path), text)
    source = text.splitlines()
    covered: set[int] = set()
    for line, comment in enumerate(comments, 1):
        if not comment.startswith(("SHIM(", "ESCAPE(")):
            continue
        match = _TAG.fullmatch(comment)
        if match is not None:
            kind, subject, summary = (part.strip() for part in match.groups())
            if kind == "ESCAPE" and _meaningful(subject):
                reason = f"{subject}: {summary}" if summary else subject
                report.escapes.append(EscapeEntry(path=path, line=line, reason=reason))
                covered.add(line)
                if source[line - 1].lstrip().startswith("#"):
                    covered.add(line + 1)
                continue
            summary, condition = _retirement(comments, line, summary)
            if kind == "SHIM" and _PACKAGE.fullmatch(subject) and _meaningful(summary):
                report.shims.append(
                    ShimEntry(
                        package=subject,
                        path=path,
                        line=line,
                        summary=summary,
                        remove_when=condition,
                        quarantined=_is_quarantined(path, settings.quarantine_dirs),
                    )
                )
                covered.update(range(line, line + 5))
                continue
        report.diagnostics.append(
            Diagnostic(
                rule="shims:invalid-tag",
                path=path,
                line=line,
                message="Incomplete shim or escape annotation.",
                hint="Use SHIM(package): reason or ESCAPE(reason): with a real reason.",
            )
        )
    return covered


def _check_writes(
    path: str, text: str, covered: set[int], settings: ShimsConfig
) -> list[Diagnostic]:
    diagnostics = []
    for patch in find_patches(text):
        if patch.imported and settings.require_tag_on_import_patch:
            rule = "shims:untagged-import-patch"
            message = f"`{patch.operation}` mutates an imported object."
        else:
            if not settings.require_tag_on_setattr or not patch.operation.startswith(
                "object.__"
            ):
                continue
            rule = "shims:untagged-setattr"
            message = f"`{patch.operation}` bypasses normal attribute access."
        if patch.line not in covered:
            diagnostics.append(
                Diagnostic(
                    rule=rule,
                    path=path,
                    line=patch.line,
                    message=message,
                    hint=(
                        "Prefer a public API. Isolate a dependency patch with "
                        "SHIM(package): reason and Remove when:. For intentional "
                        "non-shim writes, use ESCAPE(reason): here or one line above."
                    ),
                )
            )
    return diagnostics


def _scan(root: Path, config: HypragentConfig, *, check_writes: bool) -> ShimReport:
    report = ShimReport(check="shims", ok=True)
    settings = config.shims
    for path in discover_source_files(root, config, include_tests=False):
        relative = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        covered = _index_file(relative, text, settings, report)
        if check_writes and path.suffix == ".py":
            report.diagnostics.extend(_check_writes(relative, text, covered, settings))
    return report


def index_shims(project_root: Path, config: HypragentConfig) -> list[ShimEntry]:
    """Return the same shim inventory used by the gate, without parsing Python ASTs."""
    return _scan(resolve_project_root(project_root), config, check_writes=False).shims


def check_shims(project_root: Path, config: HypragentConfig) -> ShimReport:
    """Check source mutations, quarantine and retirement conditions."""
    report = _scan(resolve_project_root(project_root), config, check_writes=True)
    for entry in report.shims:
        if config.shims.require_remove_when and not _meaningful(
            entry.remove_when or ""
        ):
            report.diagnostics.append(
                Diagnostic(
                    rule="shims:missing-remove-when",
                    path=entry.path,
                    line=entry.line,
                    message=f"SHIM({entry.package}) needs a removal condition.",
                    hint=(
                        "Within three lines add a verifiable condition, e.g. "
                        f"Remove when: {entry.package} >= X.Y"
                    ),
                )
            )
        if not entry.quarantined:
            report.diagnostics.append(
                Diagnostic(
                    rule="shims:unquarantined",
                    path=entry.path,
                    line=entry.line,
                    message=(
                        f"Isolate SHIM({entry.package}) under "
                        f"{', '.join(config.shims.quarantine_dirs)}/."
                    ),
                )
            )
    report.ok = not report.diagnostics
    report.summary = (
        f"Indexed {len(report.shims)} shim(s) and {len(report.escapes)} escape(s)."
    )
    return report
