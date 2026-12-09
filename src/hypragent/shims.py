"""Live `SHIM(<pkg>):` quarantine scanner and escape-hatch auditor."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from hypragent.config import HypragentConfig, has_typescript_stack
from hypragent.diagnostics import CheckReport, Diagnostic

_SHIM_TAG_RE = re.compile(r"(?:#|//|/\*)\s*SHIM\(([^)]+)\):\s*(.*)")
_REMOVE_WHEN_RE = re.compile(r"Remove when:\s*(.+)", re.IGNORECASE)
_SETATTR_RE = re.compile(r"\bobject\.__setattr__\(")
_ESCAPE_TAG_RE = re.compile(r"\b(?:SHIM|ESCAPE)\(")
_IGNORED_DIRS = frozenset(
    {".git", ".venv", "node_modules", "dist", "build", "target", "__pycache__"}
)


class ShimEntry(BaseModel):
    """One indexed `SHIM(<pkg>):` annotation found in source code."""

    package: str
    path: str
    line: int
    summary: str
    remove_when: str | None = None
    quarantined: bool = False


def _source_roots(project_root: Path, config: HypragentConfig) -> list[Path]:
    roots: list[Path] = []
    if "python" in config.stacks:
        roots.append(project_root / "src")
    if has_typescript_stack(config.stacks):
        ts_base = (
            project_root if config.web_dir == "." else project_root / config.web_dir
        )
        ts_src = ts_base / "src"
        if ts_src not in roots:
            roots.append(ts_src)
    return roots


def _iter_source_files(roots: list[Path]) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for base in roots:
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if any(part in _IGNORED_DIRS for part in path.parts):
                continue
            if (
                path.is_file()
                and path.suffix in {".py", ".ts", ".tsx", ".svelte"}
                and path not in seen
            ):
                seen.add(path)
                files.append(path)
    return files


def _is_quarantined(rel_path: str, quarantine_dirs: list[str]) -> bool:
    parts = Path(rel_path).parts
    for qdir in quarantine_dirs:
        cleaned = qdir.strip("/")
        if not cleaned:
            continue
        if cleaned in parts or rel_path.startswith(f"{cleaned}/"):
            return True
    return False


def index_shims(project_root: Path, config: HypragentConfig) -> list[ShimEntry]:
    """Scan source roots and return all indexed `SHIM(<pkg>):` entries."""
    root = project_root.resolve()
    entries: list[ShimEntry] = []
    for path in _iter_source_files(_source_roots(root, config)):
        rel_path = path.relative_to(root).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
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
    root = project_root.resolve()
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
        for path in _iter_source_files(_source_roots(root, config)):
            if path.suffix != ".py":
                continue
            rel_path = path.relative_to(root).as_posix()
            lines = path.read_text(encoding="utf-8").splitlines()
            for idx, line in enumerate(lines, start=1):
                if not _SETATTR_RE.search(line):
                    continue
                context = "\n".join(lines[max(0, idx - 5) : idx])
                if not _ESCAPE_TAG_RE.search(context):
                    diagnostics.append(
                        Diagnostic(
                            rule="shims:untagged-setattr",
                            path=rel_path,
                            line=idx,
                            message=(
                                "`object.__setattr__` in `src/` requires a nearby "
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
