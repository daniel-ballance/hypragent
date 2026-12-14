"""Behavioral and property-based tests for `hypragent init`."""

from __future__ import annotations

import json
import stat
import subprocess
import tomllib
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import PackageIndexConfig, Profile, load_config
from hypragent.init import InitOptions, init_project
from hypragent.pyproject_merge import infer_python_minor, merge_pyproject_toml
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
            with_ci=True,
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
    assert "SHIM(package): reason" in agents_text
    assert "Remove when: package >= X.Y" in agents_text
    assert "make check" in agents_text
    assert (target / "Makefile").is_file()
    for hook_name in ("commit-msg", "prepare-commit-msg"):
        hook_path = target / ".githooks" / hook_name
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
    assert any("core.hooksPath=.githooks" in note for note in result.notes)
    assert (target / "README.md").is_file()
    assert (target / ".github" / "workflows" / "ci.yml").is_file()
    assert (target / "src" / "cool_cli" / "__init__.py").is_file()
    assert (target / "src" / "cool_cli" / "cli.py").is_file()
    assert (target / "src" / "cool_cli" / "settings.py").is_file()
    assert (target / "tests" / "test_smoke.py").is_file()
    assert (target / "tests" / "test_startup.py").is_file()
    assert not (target / ".rumdl.toml").exists()

    parsed = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["project"]["scripts"]["cool-cli"] == "cool_cli.cli:app"
    assert parsed["tool"]["deptry"]["known_first_party"] == ["cool_cli"]
    assert parsed["tool"]["vulture"]["min_confidence"] == 60
    assert {"PIE", "PT012", "PTH1", "S602", "SLF", "T20"} <= set(
        parsed["tool"]["ruff"]["lint"]["select"]
    )
    banned = parsed["tool"]["ruff"]["lint"]["flake8-tidy-imports"]["banned-api"]
    assert "unittest.mock" in banned
    assert "yaml.load" in banned
    assert parsed["tool"]["hypragent"]["tests"]["max_test_duration_ms"] == 5000
    assert parsed["tool"]["hypragent"]["boundaries"]["forbid_imports"][0]["from"] == (
        "src/cool_cli"
    )
    live = parsed["tool"]["hypragent"]["live"]["targets"][0]
    assert live["name"] == "cli-version"
    assert live["expect_stdout_exact"] == "cool-cli 0.1.0\n"
    assert live["env"] == {"COLUMNS": "9", "FORCE_COLOR": "1"}
    assert parsed["tool"]["hypragent"]["perf"]["import_budgets"][0]["name"] == (
        "leaf-import"
    )
    assert "\t$(HYPRAGENT) gate --full\n" in (target / "Makefile").read_text(
        encoding="utf-8"
    )
    assert check_vscode(target, load_config(target)) == []

    # Running init again acts as a no-op brownfield check.
    second = init_project(
        InitOptions(target_dir=target, profile="cli", with_ci=True, verify=False)
    )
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
    from hypragent.templates.python import render_api_module

    deps = parsed["project"]["dependencies"]
    assert any(d.startswith("fastapi") for d in deps)
    assert any(d.startswith("pydantic>=") for d in deps)
    assert any(d.startswith("sqlmodel") for d in deps)
    assert any(d.startswith("httpx2") for d in parsed["dependency-groups"]["dev"])
    rendered_api = render_api_module("cozy-api")
    assert "from pydantic import BaseModel" in rendered_api
    assert "class HealthResponse(BaseModel):" in rendered_api
    live = parsed["tool"]["hypragent"]["live"]["targets"][0]
    assert live["name"] == "api-health"
    assert live["expect_stdout_exact"] == '{"status":"ok"}'
    assert parsed["tool"]["hypragent"]["perf"]["import_budgets"][0]["forbid"] == [
        "fastapi",
        "uvicorn",
        "pydantic_settings",
    ]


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


def test_init_skips_shared_hooks_path_when_multiple_worktrees_exist(
    tmp_path: Path,
) -> None:
    main_repo = tmp_path / "main-wt"
    sibling_wt = tmp_path / "feature-wt"
    main_repo.mkdir()
    assert subprocess.run(
        ["git", "init", "-b", "main"], cwd=main_repo, check=True, capture_output=True
    )
    assert subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=main_repo,
        check=True,
        capture_output=True,
    )
    assert subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=main_repo,
        check=True,
        capture_output=True,
    )
    (main_repo / "pyproject.toml").write_text(
        '[project]\nname = "wt-app"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "chore: initial"],
        cwd=main_repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "worktree", "add", "-b", "adopt", str(sibling_wt)],
        cwd=main_repo,
        check=True,
        capture_output=True,
    )

    result = init_project(InitOptions(target_dir=sibling_wt, verify=False))
    assert any("git worktrees" in note for note in result.notes)
    # Shared core.hooksPath must NOT have been silently set!
    cfg = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=sibling_wt,
        text=True,
        capture_output=True,
        check=False,
    )
    assert cfg.returncode != 0
    assert (sibling_wt / ".githooks" / "commit-msg").is_file()


def test_generic_package_index_option_and_auto_ci_skip(tmp_path: Path) -> None:
    target = tmp_path / "private-pkg"
    idx = PackageIndexConfig(
        name="internal",
        url="https://packages.example.com/simple/",
        default=True,
    )
    result = init_project(
        InitOptions(
            target_dir=target,
            profile="lib",
            index=idx,
            verify=False,
        )
    )
    assert not (target / ".github" / "workflows" / "ci.yml").exists()
    assert any("ci.yml" in note for note in result.notes)

    parsed = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
    uv_indexes = parsed["tool"]["uv"]["index"]
    assert len(uv_indexes) == 1
    assert uv_indexes[0] == {
        "name": "internal",
        "url": "https://packages.example.com/simple/",
        "default": True,
    }
    assert parsed["tool"]["hypragent"]["index"]["url"] == idx.url

    # Re-running init does not duplicate [[tool.uv.index]].
    second = init_project(InitOptions(target_dir=target, profile="lib", verify=False))
    assert second.mode == "brownfield"
    parsed_again = tomllib.loads(
        (target / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert len(parsed_again["tool"]["uv"]["index"]) == 1


def test_python_314_templates_omit_future_annotations(tmp_path: Path) -> None:
    py314 = tmp_path / "modern-cli"
    init_project(
        InitOptions(
            target_dir=py314,
            profile="cli",
            python_version="3.14",
            verify=False,
        )
    )
    for rel in (
        "src/modern_cli/__init__.py",
        "src/modern_cli/cli.py",
        "src/modern_cli/settings.py",
        "tests/test_smoke.py",
        "tests/test_startup.py",
    ):
        text = (py314 / rel).read_text(encoding="utf-8")
        assert "from __future__ import annotations" not in text

    py312 = tmp_path / "compat-cli"
    init_project(
        InitOptions(
            target_dir=py312,
            profile="cli",
            python_version="3.12",
            verify=False,
        )
    )
    # ALLOW_SOURCE_READ: inspects scaffolded project output in tmp_path.
    assert "from __future__ import annotations" in (
        py312 / "src/compat_cli/cli.py"
    ).read_text(encoding="utf-8")


def test_init_preserves_preexisting_files_and_unmanaged_hooks_without_manifest(
    tmp_path: Path,
) -> None:
    legacy = tmp_path / "legacy-pkg"
    pkg_dir = legacy / "src" / "legacy_pkg"
    pkg_dir.mkdir(parents=True)
    orig_gitignore = b"# Custom user gitignore\nsecret.key\n"
    orig_init = b'"""Hand-written init."""\nVALUE = 42\n'
    orig_hook = b"#!/usr/bin/env sh\necho custom-hook\n"
    (legacy / ".gitignore").write_bytes(orig_gitignore)
    (pkg_dir / "__init__.py").write_bytes(orig_init)
    hooks_dir = legacy / ".githooks"
    hooks_dir.mkdir()
    (hooks_dir / "commit-msg").write_bytes(orig_hook)
    (hooks_dir / "commit-msg").chmod(0o755)

    res = init_project(InitOptions(target_dir=legacy, profile="lib", verify=False))
    assert (legacy / ".gitignore").read_bytes() == orig_gitignore
    assert (pkg_dir / "__init__.py").read_bytes() == orig_init
    assert (hooks_dir / "commit-msg").read_bytes() == orig_hook
    assert any("Preserved existing unmanaged hook" in note for note in res.notes)


def test_tooling_only_pyproject_and_inline_index_and_python_minor() -> None:
    tooling_only = "[tool.ruff]\nline-length = 100\n"
    merged = merge_pyproject_toml(
        tooling_only,
        project_name="tooling-only",
        package_name="tooling_only",
        profile="lib",
        stacks=["python"],
        web_framework=None,
        with_db=False,
    )
    parsed = tomllib.loads(merged)
    assert "project" not in parsed
    assert parsed["tool"]["ruff"]["line-length"] == 100

    assert infer_python_minor('[project]\nrequires-python = "<3.14,>=3.12"\n') == 12
    inline_idx = (
        '[project]\nname = "idx"\nversion = "0.1.0"\n'
        '[tool.uv]\nindex = [{name = "a", url = "https://a.example/simple"}]\n'
    )
    merged_idx = merge_pyproject_toml(
        inline_idx,
        project_name="idx",
        package_name="idx",
        profile="lib",
        stacks=["python"],
        web_framework=None,
        with_db=False,
        index=PackageIndexConfig(name="b", url="https://b.example/simple"),
    )
    parsed_idx = tomllib.loads(merged_idx)
    assert len(parsed_idx["tool"]["uv"]["index"]) == 2


def test_brownfield_fullstack_upgrade_unions_stacks_and_syncs_vscode(
    tmp_path: Path,
) -> None:
    target = tmp_path / "evolving-app"
    init_project(InitOptions(target_dir=target, profile="api", verify=False))
    assert load_config(target).stacks == ["python"]

    upgraded = init_project(
        InitOptions(
            target_dir=target,
            profile="api",
            stacks=["python", "typescript"],
            web_framework="svelte",
            verify=False,
        )
    )
    cfg = load_config(target)
    assert cfg.stacks == ["python", "typescript"]
    assert cfg.web_framework == "svelte"
    assert cfg.web_dir == "web"
    assert (target / "web" / "package.json").is_file()
    settings_data = json.loads(
        (target / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert settings_data["typescript.tsdk"] == "web/node_modules/typescript/lib"
    assert check_vscode(target, cfg) == []
    assert any("kept your existing `Makefile`" in note for note in upgraded.notes)


def test_long_python_project_names_pass_ruff_format_and_lint_offline(
    tmp_path: Path,
) -> None:
    long_name = "extremely-long-enterprise-service-project-name-fortyfive"
    for profile in ("lib", "cli", "api"):
        target = tmp_path / f"{profile}-{long_name}"
        init_project(
            InitOptions(
                target_dir=target,
                name=f"{profile}-{long_name}",
                profile=profile,
                verify=False,
            )
        )
        fmt = subprocess.run(
            ["uv", "run", "ruff", "format", "--check", str(target)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert fmt.returncode == 0, fmt.stdout + fmt.stderr
        lint = subprocess.run(
            ["uv", "run", "ruff", "check", str(target)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert lint.returncode == 0, lint.stdout + lint.stderr


def test_nested_init_and_existing_git_hooks_stay_non_destructive(
    tmp_path: Path,
) -> None:
    parent = tmp_path / "monorepo"
    parent.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=parent, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=parent,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=parent,
        check=True,
        capture_output=True,
    )
    pre_commit = parent / ".git" / "hooks" / "pre-commit"
    pre_commit.write_text(
        "#!/usr/bin/env sh\necho BLOCKED >&2\nexit 1\n", encoding="utf-8"
    )
    pre_commit.chmod(0o755)

    # 1. Nested init must NEVER mutate parent's core.hooksPath.
    child = parent / "packages" / "child-py"
    child_res = init_project(InitOptions(target_dir=child, verify=False))
    assert any("parent git repository" in note for note in child_res.notes)
    cfg = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=parent,
        text=True,
        capture_output=True,
        check=False,
    )
    assert cfg.returncode != 0
    # Parent's existing pre-commit hook still blocks commits.
    (parent / "hello.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "hello.txt"], cwd=parent, check=True)
    commit = subprocess.run(
        ["git", "commit", "-m", "feat: test"],
        cwd=parent,
        text=True,
        capture_output=True,
        check=False,
    )
    assert commit.returncode != 0
    assert "BLOCKED" in commit.stderr
    # Child `hooks check` warns that hooks live inside a subdirectory.
    hc = runner.invoke(app, ["hooks", "check", str(child), "--json"])
    assert hc.exit_code == 0, hc.output
    assert "parent git repo" in (json.loads(hc.stdout)["warning"] or "")

    # 2. Same-root adoption with existing `.git/hooks/pre-commit` skips activation
    #    unless `--force` is passed.
    (parent / "pyproject.toml").write_text(
        '[project]\nname = "mono"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    dry = runner.invoke(app, ["init", str(parent), "--dry-run", "--no-verify"])
    assert dry.exit_code == 0, dry.output
    assert "Diff preview (pyproject.toml):" in dry.stdout
    assert ".git/hooks/" in dry.stdout

    root_res = init_project(InitOptions(target_dir=parent, verify=False))
    assert any(".git/hooks/" in note for note in root_res.notes)
    cfg2 = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=parent,
        text=True,
        capture_output=True,
        check=False,
    )
    assert cfg2.returncode != 0


def test_brownfield_flat_layout_cli_and_lib_template_hygiene(tmp_path: Path) -> None:
    from hypragent.steps import stage1_steps

    # Brownfield flat-layout repo with `--profile cli` and no cli.py.
    flat = tmp_path / "flat-lib"
    (flat / "flat_lib").mkdir(parents=True)
    (flat / "flat_lib" / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (flat / "tests").mkdir()
    (flat / "tests" / "test_flat.py").write_text(
        "from flat_lib import VALUE\ndef test_v() -> None:\n    assert VALUE == 1\n",
        encoding="utf-8",
    )
    (flat / "pyproject.toml").write_text(
        '[project]\nname = "flat-lib"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    res = init_project(InitOptions(target_dir=flat, profile="cli", verify=False))
    assert any("[project.scripts]" in note for note in res.notes)
    parsed = tomllib.loads((flat / "pyproject.toml").read_text(encoding="utf-8"))
    assert "scripts" not in parsed["project"]
    assert parsed["tool"]["ruff"]["src"] == ["flat_lib", "tests"]
    assert parsed["tool"]["vulture"]["paths"] == ["flat_lib", "tests"]
    deptry_step = next(
        s
        for s in stage1_steps(load_config(flat), project_root=flat)
        if s.name == "deptry"
    )
    assert deptry_step.argv == ("uv", "run", "deptry", ".")

    # Greenfield lib removes tautological Hypothesis test & delegates Makefile check.
    fresh = tmp_path / "fresh-lib"
    init_project(InitOptions(target_dir=fresh, profile="lib", verify=False))
    smoke = (fresh / "tests" / "test_smoke.py").read_text(encoding="utf-8")
    assert "importlib.metadata.version" in smoke
    assert "test_version_tag_preserves_prefix" not in smoke
    makefile = (fresh / "Makefile").read_text(encoding="utf-8")
    assert "\t$(HYPRAGENT) gate\n" in makefile

    # Invalid config prints concise error without raw Pydantic doc URLs.
    bad = tmp_path / "bad-cfg"
    bad.mkdir()
    (bad / "pyproject.toml").write_text(
        "[tool.hypragent]\nunknown_key = 123\n", encoding="utf-8"
    )
    err = runner.invoke(app, ["hygiene", str(bad)])
    assert err.exit_code == 2
    assert "unknown_key" in err.output
    assert "errors.pydantic.dev" not in err.output
