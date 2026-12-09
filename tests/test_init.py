"""Behavioral and property-based tests for `hypragent init`."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tomllib
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import Profile, load_config
from hypragent.init_project import InitOptions, init_project, merge_pyproject_toml
from hypragent.vscode import check_vscode

runner = CliRunner()

_SAFE_COMMENT = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" _-"
    ),
    min_size=1,
    max_size=30,
)
_PROFILES = st.sampled_from(["lib", "cli", "api"])


@settings(max_examples=50, deadline=None)
@given(comment=_SAFE_COMMENT, profile=_PROFILES, with_db=st.booleans())
def test_merge_pyproject_toml_is_idempotent_and_preserves_comments(
    comment: str,
    profile: Profile,
    with_db: bool,
) -> None:
    raw = (
        f"# {comment}\n"
        "[project]\n"
        'name = "demo-app"\n'
        'version = "0.1.0"\n'
        'requires-python = ">=3.13"\n'
        'dependencies = ["pytest>=9.0.0"]\n'
    )
    once = merge_pyproject_toml(
        raw,
        project_name="demo-app",
        package_name="demo_app",
        profile=profile,
        stacks=["python"],
        web_framework=None,
        with_db=with_db,
    )
    twice = merge_pyproject_toml(
        once,
        project_name="demo-app",
        package_name="demo_app",
        profile=profile,
        stacks=["python"],
        web_framework=None,
        with_db=with_db,
    )

    assert twice == once
    assert f"# {comment}" in once
    parsed = tomllib.loads(once)
    assert parsed["tool"]["ruff"]["target-version"] == "py313"
    assert parsed["tool"]["ruff"]["line-length"] == 88
    assert "E501" not in parsed["tool"]["ruff"]["lint"].get("ignore", [])
    assert parsed["tool"]["ty"]["rules"]["all"] == "error"
    assert parsed["tool"]["rumdl"]["disable"] == ["MD013"]
    assert parsed["tool"]["hypragent"]["stacks"] == ["python"]


_SPLIT_SECTIONS: tuple[str, ...] = (
    '[project]\nname = "split-svc"\nversion = "0.1.0"\nrequires-python = ">=3.13"\n',
    '[project.scripts]\nhelper = "split_svc.helper:main"\n',
    (
        "[build-system]\n"
        'requires = ["uv_build>=0.11.0,<0.14.0"]\n'
        'build-backend = "uv_build"\n'
    ),
    '[dependency-groups]\ndev = ["pytest>=9.0.0"]\n',
    "[tool.mypy]\nstrict = true\n",
    "[tool.ruff]\nline-length = 88\n",
    '[tool.ruff.lint]\nselect = ["E", "F", "I"]\n',
    '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
)


@settings(max_examples=60, deadline=None)
@given(sections=st.permutations(_SPLIT_SECTIONS))
def test_merge_pyproject_handles_arbitrary_out_of_order_tables(
    sections: list[str],
) -> None:
    raw = "\n".join(sections)
    once = merge_pyproject_toml(
        raw,
        project_name="split-svc",
        package_name="split_svc",
        profile="lib",
        stacks=["python"],
        web_framework=None,
        with_db=False,
    )
    twice = merge_pyproject_toml(
        once,
        project_name="split-svc",
        package_name="split_svc",
        profile="lib",
        stacks=["python"],
        web_framework=None,
        with_db=False,
    )

    assert twice == once
    parsed = tomllib.loads(once)
    assert parsed["tool"]["mypy"]["strict"] is True
    assert parsed["tool"]["ruff"]["line-length"] == 88
    assert parsed["tool"]["ty"]["rules"]["all"] == "error"
    assert parsed["tool"]["rumdl"]["disable"] == ["MD013"]
    assert parsed["tool"]["hypragent"]["stacks"] == ["python"]
    assert parsed["project"]["scripts"]["helper"] == "split_svc.helper:main"


def test_brownfield_init_merges_without_clobbering_existing_files(
    tmp_path: Path,
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    original_toml = (
        "# Team-owned header comment\n"
        "[project]\n"
        'name = "existing-svc"\n'
        'version = "0.2.0"\n'
        'requires-python = ">=3.14"\n'
        'dependencies = ["pydantic>=2.10.0"]\n\n'
        "[dependency-groups]\n"
        'dev = ["pytest>=9.1.0"]\n\n'
        "[tool.ruff]\n"
        "line-length = 120\n"
    )
    pyproject.write_text(original_toml, encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Custom agents\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Custom readme\n", encoding="utf-8")

    dry = runner.invoke(
        app, ["init", str(tmp_path), "--dry-run", "--no-verify", "--json"]
    )
    assert dry.exit_code == 0
    dry_payload = json.loads(dry.stdout)
    assert dry_payload["mode"] == "brownfield"
    assert pyproject.read_text(encoding="utf-8") == original_toml
    assert not (tmp_path / ".vscode").exists()

    applied = runner.invoke(app, ["init", str(tmp_path), "--no-verify", "--json"])
    assert applied.exit_code == 0
    payload = json.loads(applied.stdout)
    assert payload["mode"] == "brownfield"

    merged_text = pyproject.read_text(encoding="utf-8")
    assert "# Team-owned header comment" in merged_text
    parsed = tomllib.loads(merged_text)
    # Keep user-specified ruff line-length and pytest floor without duplication.
    assert parsed["tool"]["ruff"]["line-length"] == 120
    dev_deps = parsed["dependency-groups"]["dev"]
    assert sum(1 for dep in dev_deps if dep.startswith("pytest")) == 1
    assert "pytest>=9.1.0" in dev_deps
    # Existing seed-once docs must never be overwritten.
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# Custom agents\n"
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "# Custom readme\n"
    # No config dotfile sprawl.
    assert not (tmp_path / ".rumdl.toml").exists()
    assert not (tmp_path / "ruff.toml").exists()
    assert check_vscode(tmp_path, load_config(tmp_path)) == []


def test_greenfield_cli_init_composes_with_uv_and_is_idempotent(tmp_path: Path) -> None:
    target = tmp_path / "cool-cli"
    result = init_project(
        InitOptions(
            target_dir=target,
            profile="cli",
            verify=False,
        )
    )
    assert result.mode == "greenfield"
    assert result.project_name == "cool-cli"
    assert result.package_name == "cool_cli"

    assert (target / "pyproject.toml").is_file()
    assert (target / ".python-version").is_file()
    assert (target / "AGENTS.md").is_file()
    agents_text = (target / "AGENTS.md").read_text(encoding="utf-8")
    assert "Conventional Commits" in agents_text
    assert "make check" in agents_text
    assert (target / "Makefile").is_file()
    hook_path = target / ".githooks" / "commit-msg"
    assert hook_path.is_file()
    assert bool(hook_path.stat().st_mode & stat.S_IXUSR)
    hooks_cfg = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=target,
        text=True,
        capture_output=True,
        check=True,
    )
    assert hooks_cfg.stdout.strip() == ".githooks"
    assert (target / "README.md").is_file()
    assert (target / ".github" / "workflows" / "ci.yml").is_file()
    assert (target / "src" / "cool_cli" / "__init__.py").is_file()
    assert (target / "src" / "cool_cli" / "cli.py").is_file()
    assert (target / "src" / "cool_cli" / "settings.py").is_file()
    assert (target / "tests" / "test_smoke.py").is_file()
    assert not (target / ".rumdl.toml").exists()

    parsed = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["project"]["scripts"]["cool-cli"] == "cool_cli.cli:app"
    assert check_vscode(target, load_config(target)) == []

    # Running init again acts as a no-op brownfield check.
    second = init_project(InitOptions(target_dir=target, profile="cli", verify=False))
    assert second.mode == "brownfield"
    assert all(a.kind in {"unchanged", "skipped_existing"} for a in second.actions)


def test_greenfield_api_with_db_seeds_api_and_sqlmodel(tmp_path: Path) -> None:
    target = tmp_path / "cozy-api"
    result = init_project(
        InitOptions(
            target_dir=target,
            profile="api",
            with_db=True,
            with_ci=False,
            verify=False,
        )
    )
    assert result.mode == "greenfield"
    assert (target / "src" / "cozy_api" / "api.py").is_file()
    assert (target / "src" / "cozy_api" / "settings.py").is_file()
    assert not (target / ".github" / "workflows" / "ci.yml").exists()

    parsed = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
    deps = parsed["project"]["dependencies"]
    assert any(d.startswith("fastapi") for d in deps)
    assert any(d.startswith("sqlmodel") for d in deps)
    assert any(d.startswith("httpx") for d in parsed["dependency-groups"]["dev"])


def test_brownfield_init_handles_non_contiguous_tool_tables(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        "[tool.mypy]\n"
        "strict = true\n\n"
        "[project]\n"
        'name = "scattered-app"\n'
        'version = "0.1.0"\n'
        'requires-python = ">=3.13"\n\n'
        "[tool.pytest.ini_options]\n"
        'testpaths = ["tests"]\n',
        encoding="utf-8",
    )

    result = runner.invoke(app, ["init", str(tmp_path), "--no-verify", "--json"])
    assert result.exit_code == 0, result.output
    parsed = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert parsed["tool"]["mypy"]["strict"] is True
    assert parsed["tool"]["ruff"]["line-length"] == 88
    assert "E501" not in parsed["tool"]["ruff"]["lint"].get("ignore", [])
    assert parsed["tool"]["ty"]["rules"]["all"] == "error"
    assert parsed["tool"]["hypragent"]["stacks"] == ["python"]
    assert check_vscode(tmp_path, load_config(tmp_path)) == []


def test_commit_msg_hook_enforces_conventional_commits(tmp_path: Path) -> None:
    target = tmp_path / "hook-demo"
    init_project(InitOptions(target_dir=target, profile="lib", verify=False))
    hook = target / ".githooks" / "commit-msg"
    msg_file = tmp_path / "COMMIT_EDITMSG"

    valid_messages = [
        "feat: add parser\n",
        "fix(toml/init): handle split tables\n\nBody text.\n",
        "refactor(cli)!: rename subcommand\n",
        "# leading comment\n\ndocs: clarify rule\n",
        "Merge branch 'main' into feature\n",
        'Revert "feat: add parser"\n',
        "fixup! feat: add parser\n",
    ]
    for msg in valid_messages:
        msg_file.write_text(msg, encoding="utf-8")
        res = subprocess.run(
            [os.fspath(hook), os.fspath(msg_file)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert res.returncode == 0, f"Expected valid for {msg!r}: {res.stderr}"

    invalid_messages = [
        "fixed a bug\n",
        "Update README.md\n",
        "feat: \n",
        "wip: temporary hack\n",
        "# only comments\n",
    ]
    for msg in invalid_messages:
        msg_file.write_text(msg, encoding="utf-8")
        res = subprocess.run(
            [os.fspath(hook), os.fspath(msg_file)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert res.returncode == 1, f"Expected rejection for {msg!r}"
