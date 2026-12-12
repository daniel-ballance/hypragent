"""Executable repository invariants replacing prose rules."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import load_config

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCATTERED_CONFIGS = (
    "ruff.toml",
    ".ruff.toml",
    "pytest.ini",
    ".pytest.ini",
    "setup.cfg",
    ".flake8",
    "mypy.ini",
    ".mypy.ini",
    ".rumdl.toml",
    "rumdl.toml",
    "tox.ini",
    ".pre-commit-config.yaml",
)
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        ".pytest_cache",
        ".ruff_cache",
        ".rumdl_cache",
        ".agents",
        ".hypragent",
        "node_modules",
    }
)
runner = CliRunner()


def test_no_scattered_root_tool_configs() -> None:
    """Keep all Python/Markdown tooling consolidated inside `pyproject.toml`."""
    present = [name for name in _SCATTERED_CONFIGS if (_REPO_ROOT / name).exists()]
    assert present == [], f"Scattered root tool configs found: {present}"


def test_pyproject_config_and_boundaries_validate() -> None:
    """Verify repo config validates strictly and declares layer boundaries."""
    config = load_config(_REPO_ROOT)
    assert config.stacks == ["python"]
    assert config.boundaries.forbid_imports, "Expected explicit import boundaries"


def test_makefile_check_delegates_to_hypragent_gate() -> None:
    """Keep Stage 1 verification steps single-sourced in `hypragent gate`."""
    makefile = (_REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(r"^check:[^\n]*\n((?:\t[^\n]*\n?)+)", makefile, re.M)
    assert match is not None, "Missing `check:` target in Makefile"
    recipe_lines = [
        line.strip() for line in match.group(1).splitlines() if line.strip()
    ]
    assert len(recipe_lines) == 1
    assert "hypragent gate" in recipe_lines[0]


def _markdown_files() -> list[Path]:
    files: list[Path] = []
    for folder, directories, names in _REPO_ROOT.walk():
        ignored = _SKIP_DIRS
        if folder == _REPO_ROOT / "evals":
            # Trial workspaces and the sandbox cache contain third-party files.
            ignored = ignored | {"results", ".local"}
        directories[:] = [name for name in directories if name not in ignored]
        files.extend(folder / name for name in names if name.endswith(".md"))
    return sorted(files)


def test_markdown_relative_links_resolve() -> None:
    """Reject broken relative file links in repository Markdown files."""
    broken: list[str] = []
    for md_path in _markdown_files():
        text = md_path.read_text(encoding="utf-8")
        # Ignore fenced code blocks when scanning links.
        stripped = re.sub(r"```[\s\S]*?```", "", text)
        for match in _MD_LINK_RE.finditer(stripped):
            raw_target = match.group(1).strip().split()[0]
            if raw_target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target_path = raw_target.split("#", 1)[0]
            if not target_path:
                continue
            resolved = (md_path.parent / target_path).resolve()
            if not resolved.exists():
                rel_md = md_path.relative_to(_REPO_ROOT).as_posix()
                broken.append(f"{rel_md}: broken link `{raw_target}`")
    assert broken == [], "\n".join(broken)


@pytest.mark.parametrize(
    "argv",
    [
        ["hygiene"],
        ["shims"],
        ["tests"],
        ["deps", "--offline"],
        ["vscode", "check"],
        ["hooks", "check"],
        ["verify"],
    ],
)
def test_cli_check_commands_json_and_exit_code_contract(
    argv: list[str],
    tmp_path: Path,
) -> None:
    """Check commands emit valid JSON (`ok=True`, exit 0; missing path -> exit 2)."""
    ok_res = runner.invoke(app, [*argv, str(_REPO_ROOT), "--json"])
    assert ok_res.exit_code == 0, ok_res.output
    ok_payload = json.loads(ok_res.stdout)
    assert ok_payload["ok"] is True

    missing = tmp_path / "does-not-exist"
    err_res = runner.invoke(app, [*argv, str(missing), "--json"])
    assert err_res.exit_code == 2, err_res.output
    err_payload = json.loads(err_res.stdout)
    assert err_payload["ok"] is False


@pytest.mark.parametrize(
    "argv",
    [
        ["hygiene"],
        ["shims"],
        ["tests"],
        ["deps", "--offline"],
        ["verify"],
        ["live"],
        ["perf"],
    ],
)
def test_cli_check_commands_escape_rich_markup_in_error_paths(
    argv: list[str],
    tmp_path: Path,
) -> None:
    """Error messages with `[markup]` brackets render literally without crashing."""
    bracketed = tmp_path / "[red]missing[/red]"
    res = runner.invoke(app, [*argv, str(bracketed)])
    assert res.exit_code == 2, res.output
    assert "[red]missing[/red]" in res.output
