"""Behavioral and property-based tests for `hypragent init`."""

from __future__ import annotations

import json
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
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" _-"),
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
    assert parsed["tool"]["ty"]["rules"]["all"] == "error"
    assert parsed["tool"]["rumdl"]["disable"] == ["MD013"]
    assert parsed["tool"]["hypragent"]["stacks"] == ["python"]


def test_brownfield_init_merges_without_clobbering_existing_files(tmp_path: Path) -> None:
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

    dry = runner.invoke(app, ["init", str(tmp_path), "--dry-run", "--no-verify", "--json"])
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
    # User-specified ruff line-length and pytest version floor must stay intact without duplication.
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
