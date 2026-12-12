"""Live `SHIM(<pkg>):` quarantine scanner and escape-hatch auditor."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

from pydantic import BaseModel

from hypragent.config import (
    HypragentConfig,
    discover_source_files,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic

_SHIM_TAG_RE = re.compile(r"(?:#|//|/\*)\s*SHIM\(([^)]+)\):\s*(.*)")
_REMOVE_WHEN_RE = re.compile(r"Remove when:\s*(.+)", re.IGNORECASE)
_ESCAPE_TAG_RE = re.compile(r"\b(?:SHIM|ESCAPE)\(")


class ShimEntry(BaseModel):
    """One indexed `SHIM(<pkg>):` annotation found in source code."""

    package: str
    path: str
    line: int
    summary: str
    remove_when: str | None = None
    quarantined: bool = False


def _is_quarantined(rel_path: str, quarantine_dirs: list[str]) -> bool:
    parts = Path(rel_path).parts
    for qdir in quarantine_dirs:
        cleaned = qdir.strip("/")
        if not cleaned:
            continue
        if cleaned in parts or rel_path.startswith(f"{cleaned}/"):
            return True
    return False


def _find_object_setattr_lines(text: str) -> list[int]:
    """Return 1-based lines of actual `object.__setattr__(...)` calls in Python AST."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "__setattr__"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "object"
    ]
    return sorted(set(lines))


def _comment_lines(path: Path, text: str) -> list[str]:
    lines = text.splitlines()
    if path.suffix != ".py":
        return lines
    comments = [""] * len(lines)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                comments[token.start[0] - 1] = token.string
    except (tokenize.TokenError, SyntaxError):
        # Hygiene reports invalid source separately.
        return comments
    return comments


def index_shims(project_root: Path, config: HypragentConfig) -> list[ShimEntry]:
    """Scan source roots and return all indexed `SHIM(<pkg>):` entries."""
    root = resolve_project_root(project_root)
    entries: list[ShimEntry] = []
    for path in discover_source_files(root, config, include_tests=False):
        rel_path = path.relative_to(root).as_posix()
        lines = _comment_lines(path, path.read_text(encoding="utf-8"))
        for idx, line in enumerate(lines, start=1):
            match = _SHIM_TAG_RE.search(line)
            if not match:
                continue
            pkg = match.group(1).strip()
            summary = match.group(2).strip()
            window = "\n".join(lines[idx - 1 : min(len(lines), idx + 3)])
            rm_match = _REMOVE_WHEN_RE.search(window)
            remove_when = rm_match.group(1).strip() if rm_match else None
            entries.append(
                ShimEntry(
                    package=pkg,
                    path=rel_path,
                    line=idx,
                    summary=summary,
                    remove_when=remove_when,
                    quarantined=_is_quarantined(rel_path, config.shims.quarantine_dirs),
                )
            )
    return entries


def check_shims(project_root: Path, config: HypragentConfig) -> CheckReport:
    """Validate `SHIM(<pkg>):` tags, quarantine dirs, and `object.__setattr__`."""
    root = resolve_project_root(project_root)
    diagnostics: list[Diagnostic] = []
    entries = index_shims(root, config)

    for entry in entries:
        if config.shims.require_remove_when and (
            entry.remove_when is None or entry.remove_when == ""
        ):
            diagnostics.append(
                Diagnostic(
                    rule="shims:missing-remove-when",
                    path=entry.path,
                    line=entry.line,
                    message=(
                        f"`SHIM({entry.package})` is missing a `Remove when:` "
                        "retirement condition."
                    ),
                )
            )
        if not entry.quarantined:
            diagnostics.append(
                Diagnostic(
                    rule="shims:unquarantined",
                    path=entry.path,
                    line=entry.line,
                    message=(
                        f"`SHIM({entry.package})` should be isolated under "
                        f"{', '.join(config.shims.quarantine_dirs)}/."
                    ),
                )
            )

    if config.shims.require_tag_on_setattr:
        for path in discover_source_files(root, config, include_tests=False):
            if path.suffix != ".py":
                continue
            rel_path = path.relative_to(root).as_posix()
            text = path.read_text(encoding="utf-8")
            lines = _comment_lines(path, text)
            for idx in _find_object_setattr_lines(text):
                context = "\n".join(lines[max(0, idx - 5) : idx])
                if not _ESCAPE_TAG_RE.search(context):
                    diagnostics.append(
                        Diagnostic(
                            rule="shims:untagged-setattr",
                            path=rel_path,
                            line=idx,
                            message=(
                                "`object.__setattr__` requires a nearby "
                                "`SHIM(<pkg>):` or `ESCAPE(<reason>):` comment."
                            ),
                        )
                    )

    return CheckReport(
        check="shims",
        stage=1,
        ok=not diagnostics,
        diagnostics=diagnostics,
        summary=f"Indexed {len(entries)} shim(s).",
    )
