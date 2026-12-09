"""Behavioral and property-based tests for standalone & companion TypeScript."""

from __future__ import annotations

import json
import stat
import subprocess
import tomllib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import Profile, WebFramework, load_config
from hypragent.hooks import check_hooks
from hypragent.init_project import InitOptions, init_project
from hypragent.ts_merge import (
    merge_package_json,
    merge_tsconfig_json,
    normalize_npm_name,
)
from hypragent.vscode import check_vscode

runner = CliRunner()

_PROFILES = st.sampled_from(["lib", "cli", "api"])
_FRAMEWORKS = st.sampled_from([None, "react", "svelte"])
_SAFE_TOKEN = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Nd"), whitelist_characters="-"),
    min_size=1,
    max_size=16,
).filter(lambda s: s.strip("-") != "")


@settings(max_examples=60, deadline=None)
@given(
    custom_script=_SAFE_TOKEN,
    custom_dep=_SAFE_TOKEN,
    profile=_PROFILES,
    framework=_FRAMEWORKS,
    standalone=st.booleans(),
)
def test_merge_package_json_is_idempotent_and_preserves_user_entries(
    custom_script: str,
    custom_dep: str,
    profile: Profile,
    framework: WebFramework | None,
    standalone: bool,
) -> None:
    user_dep_name = f"custom-{custom_dep}"
    raw = json.dumps(
        {
            "name": "demo-ts",
            "scripts": {"custom": custom_script, "test": "vitest --bail 1"},
            "dependencies": {user_dep_name: "^1.2.3"},
        },
        indent=2,
    )
    once = merge_package_json(
        raw,
        project_name="demo-ts",
        profile=profile,
        framework=framework,
        standalone=standalone,
    )
    twice = merge_package_json(
        once,
        project_name="demo-ts",
        profile=profile,
        framework=framework,
        standalone=standalone,
    )

    assert twice == once
    parsed = json.loads(once)
    assert parsed["scripts"]["custom"] == custom_script
    assert parsed["scripts"]["test"] == "vitest --bail 1"
    assert parsed["dependencies"][user_dep_name] == "^1.2.3"
    assert parsed["devDependencies"]["typescript"] == (
        "^6.0.3" if framework == "svelte" else "^7.0.2"
    )
    if standalone:
        assert parsed["hypragent"]["stacks"] == ["typescript"]
        assert "rumdl" in parsed["devDependencies"]
    else:
        assert "hypragent" not in parsed
        assert "rumdl" not in parsed["devDependencies"]
    if framework is None:
        assert "react" not in parsed["dependencies"]
        assert "svelte" not in parsed["devDependencies"]


@settings(max_examples=50, deadline=None)
@given(
    extra_include=_SAFE_TOKEN,
    framework=_FRAMEWORKS,
)
def test_merge_tsconfig_json_is_idempotent_and_preserves_overrides(
    extra_include: str,
    framework: WebFramework | None,
) -> None:
    raw = json.dumps(
        {
            "compilerOptions": {"target": "ES2024", "baseUrl": "."},
            "include": [extra_include],
        },
        indent=2,
    )
    once = merge_tsconfig_json(raw, framework=framework)
    twice = merge_tsconfig_json(once, framework=framework)

    assert twice == once
    parsed = json.loads(once)
    opts = parsed["compilerOptions"]
    assert opts["target"] == "ES2024"
    assert opts["baseUrl"] == "."
    assert opts["strict"] is True
    assert opts["noUncheckedIndexedAccess"] is True
    assert opts["verbatimModuleSyntax"] is True
    assert extra_include in parsed["include"]
    assert "src" in parsed["include"]
    assert "vite.config.ts" in parsed["include"]
    if framework is None:
        assert opts["types"] == ["node"]
        assert "jsx" not in opts
    elif framework == "react":
        assert opts["jsx"] == "react-jsx"
        assert opts["types"] == ["vite/client"]
    else:
        assert opts["resolveJsonModule"] is True
        assert opts["types"] == ["vite/client"]


def test_normalize_npm_name_supports_unscoped_and_scoped_names() -> None:
    assert normalize_npm_name("My Cool App!") == "my-cool-app"
    assert normalize_npm_name("@MyOrg/My_Lib") == "@myorg/my_lib"
    with pytest.raises(ValueError, match="valid npm package name"):
        normalize_npm_name("!!!")


def test_greenfield_pure_typescript_lib_has_zero_framework_or_python_sprawl(
    tmp_path: Path,
) -> None:
    target = tmp_path / "pure-ts-lib"
    result = runner.invoke(
        app,
        ["init", str(target), "--stack", "typescript", "--no-verify", "--json"],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["mode"] == "greenfield"
    assert payload["project_name"] == "pure-ts-lib"

    # Canonical 3-file TS config + starter sources + managed hooks/vscode.
    for rel in (
        "package.json",
        "tsconfig.json",
        "vite.config.ts",
        "src/index.ts",
        "src/lib/state.ts",
        "src/lib/state.test.ts",
        "Makefile",
        "AGENTS.md",
        "README.md",
        ".gitignore",
        ".githooks/commit-msg",
        ".githooks/prepare-commit-msg",
        ".vscode/settings.json",
        ".vscode/extensions.json",
    ):
        assert (target / rel).is_file(), f"missing {rel}"

    # Zero framework clutter and zero config dotfile / Python sprawl.
    for absent in (
        "pyproject.toml",
        ".rumdl.toml",
        "knip.json",
        "vitest.config.ts",
        "svelte.config.js",
        "index.html",
        "src/styles/tokens.css",
    ):
        assert not (target / absent).exists(), f"unexpected file {absent}"

    pkg = json.loads((target / "package.json").read_text(encoding="utf-8"))
    assert "dependencies" not in pkg
    assert "react" not in pkg["devDependencies"]
    assert "svelte" not in pkg["devDependencies"]
    assert pkg["scripts"]["check"] == "tsc --noEmit"
    assert pkg["scripts"]["fmt:check"] == "oxfmt --check src vite.config.ts"
    assert pkg["knip"] == {"project": ["src/**/*.ts"]}
    assert pkg["hypragent"]["stacks"] == ["typescript"]
    assert "web_framework" not in pkg["hypragent"]

    settings_data = json.loads(
        (target / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert settings_data["typescript.tsdk"] == "node_modules/typescript/lib"
    assert settings_data["[typescript]"]["editor.defaultFormatter"] == "oxc.oxc-vscode"
    assert "[toml]" not in settings_data
    assert "[svelte]" not in settings_data

    ext_data = json.loads(
        (target / ".vscode" / "extensions.json").read_text(encoding="utf-8")
    )
    assert ext_data["recommendations"] == ["oxc.oxc-vscode", "rvben.rumdl"]

    cfg = load_config(target)
    assert check_vscode(target, cfg) == []
    assert check_hooks(target, cfg) == []
    assert bool((target / ".githooks" / "commit-msg").stat().st_mode & stat.S_IXUSR)
    hooks_cfg = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=target,
        text=True,
        capture_output=True,
        check=True,
    )
    assert hooks_cfg.stdout.strip() == ".githooks"

    # Re-running init auto-detects brownfield TS and is a pure no-op.
    second = init_project(InitOptions(target_dir=target, verify=False))
    assert second.mode == "brownfield"
    assert all(a.kind in {"unchanged", "skipped_existing"} for a in second.actions)


def test_greenfield_pure_typescript_cli_and_api_profiles(tmp_path: Path) -> None:
    cli_dir = tmp_path / "ts-cli"
    cli_res = init_project(
        InitOptions(
            target_dir=cli_dir,
            primary_stack="typescript",
            profile="cli",
            verify=False,
        )
    )
    assert cli_res.mode == "greenfield"
    assert (cli_dir / "src" / "cli.ts").is_file()
    assert (cli_dir / "src" / "cli.test.ts").is_file()
    cli_pkg = json.loads((cli_dir / "package.json").read_text(encoding="utf-8"))
    assert cli_pkg["bin"] == {"ts-cli": "./dist/cli.js"}
    assert "#!/usr/bin/env node" in (cli_dir / "vite.config.ts").read_text(
        encoding="utf-8"
    )

    api_dir = tmp_path / "ts-api"
    api_res = init_project(
        InitOptions(
            target_dir=api_dir,
            primary_stack="typescript",
            profile="api",
            verify=False,
        )
    )
    assert api_res.mode == "greenfield"
    assert (api_dir / "src" / "api.ts").is_file()
    assert (api_dir / "src" / "server.ts").is_file()
    assert (api_dir / "src" / "api.test.ts").is_file()
    api_pkg = json.loads((api_dir / "package.json").read_text(encoding="utf-8"))
    assert "hono" in api_pkg["dependencies"]
    assert "@hono/node-server" in api_pkg["dependencies"]


def test_greenfield_optional_react_and_svelte_apps(tmp_path: Path) -> None:
    react_dir = tmp_path / "react-web"
    init_project(
        InitOptions(
            target_dir=react_dir,
            primary_stack="typescript",
            web_framework="react",
            verify=False,
        )
    )
    assert (react_dir / "index.html").is_file()
    assert (react_dir / "src" / "App.tsx").is_file()
    assert (react_dir / "src" / "main.tsx").is_file()
    assert not (react_dir / "svelte.config.js").exists()
    react_pkg = json.loads((react_dir / "package.json").read_text(encoding="utf-8"))
    assert react_pkg["scripts"]["check"] == "tsc --noEmit"
    assert react_pkg["hypragent"]["web_framework"] == "react"

    svelte_dir = tmp_path / "svelte-web"
    init_project(
        InitOptions(
            target_dir=svelte_dir,
            primary_stack="typescript",
            web_framework="svelte",
            verify=False,
        )
    )
    assert (svelte_dir / "svelte.config.js").is_file()
    assert (svelte_dir / "src" / "App.svelte").is_file()
    svelte_pkg = json.loads((svelte_dir / "package.json").read_text(encoding="utf-8"))
    assert svelte_pkg["scripts"]["check"] == "svelte-check --tsconfig ./tsconfig.json"
    assert svelte_pkg["devDependencies"]["typescript"] == "^6.0.3"
    ext_data = json.loads(
        (svelte_dir / ".vscode" / "extensions.json").read_text(encoding="utf-8")
    )
    assert "svelte.svelte-vscode" in ext_data["recommendations"]


def test_brownfield_typescript_auto_detection_dry_run_and_commits_policy(
    tmp_path: Path,
) -> None:
    pkg_path = tmp_path / "package.json"
    original_pkg = json.dumps(
        {
            "name": "legacy-svelte",
            "scripts": {"build": "vite build --mode custom"},
            "devDependencies": {"svelte": "^5.50.0"},
            "hypragent": {
                "commits": {
                    "allowed_types": ["feat", "fix"],
                }
            },
        },
        indent=2,
    )
    pkg_path.write_text(original_pkg + "\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Team agents\n", encoding="utf-8")

    # Dry run must not mutate disk.
    dry = runner.invoke(
        app, ["init", str(tmp_path), "--dry-run", "--no-verify", "--json"]
    )
    assert dry.exit_code == 0, dry.output
    assert json.loads(dry.stdout)["mode"] == "brownfield"
    assert pkg_path.read_text(encoding="utf-8") == original_pkg + "\n"
    assert not (tmp_path / ".vscode").exists()

    # Apply without passing --stack or --web-framework: auto-detects TS + Svelte.
    applied = runner.invoke(app, ["init", str(tmp_path), "--no-verify", "--json"])
    assert applied.exit_code == 0, applied.output
    merged = json.loads(pkg_path.read_text(encoding="utf-8"))
    assert merged["scripts"]["build"] == "vite build --mode custom"
    assert merged["devDependencies"]["svelte"] == "^5.50.0"
    assert merged["hypragent"]["web_framework"] == "svelte"
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == "# Team agents\n"
    assert (tmp_path / "svelte.config.js").is_file()
    assert not (tmp_path / "pyproject.toml").exists()

    # `commits check` reads custom policy from `package.json["hypragent"]["commits"]`.
    bad = runner.invoke(
        app, ["commits", "check", str(tmp_path), "--message", "docs: update readme"]
    )
    assert bad.exit_code == 1
    good = runner.invoke(
        app, ["commits", "check", str(tmp_path), "--message", "feat: add panel"]
    )
    assert good.exit_code == 0


def test_fullstack_python_api_with_typescript_svelte_companion(tmp_path: Path) -> None:
    target = tmp_path / "fullstack-app"
    result = runner.invoke(
        app,
        [
            "init",
            str(target),
            "--profile",
            "api",
            "--with",
            "typescript",
            "--web-framework",
            "svelte",
            "--no-verify",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output

    parsed = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
    assert parsed["tool"]["hypragent"]["stacks"] == ["python", "typescript"]
    assert parsed["tool"]["hypragent"]["web_framework"] == "svelte"
    assert parsed["tool"]["hypragent"]["web_dir"] == "web"

    assert (target / "src" / "fullstack_app" / "api.py").is_file()
    assert (target / "web" / "package.json").is_file()
    assert (target / "web" / "tsconfig.json").is_file()
    assert (target / "web" / "vite.config.ts").is_file()
    assert (target / "web" / "svelte.config.js").is_file()
    assert (target / "web" / "src" / "App.svelte").is_file()
    web_pkg = json.loads((target / "web" / "package.json").read_text(encoding="utf-8"))
    assert "hypragent" not in web_pkg

    settings_data = json.loads(
        (target / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert settings_data["typescript.tsdk"] == "web/node_modules/typescript/lib"
    assert settings_data["python.languageServer"] == "None"
    assert (
        settings_data["[svelte]"]["editor.defaultFormatter"] == "svelte.svelte-vscode"
    )
    assert check_vscode(target, load_config(target)) == []


def test_invalid_typescript_flag_combinations_fail_cleanly(tmp_path: Path) -> None:
    cases = [
        ["init", str(tmp_path / "a"), "--stack", "typescript", "--with", "rust-pyo3"],
        [
            "init",
            str(tmp_path / "b"),
            "--stack",
            "typescript",
            "--profile",
            "cli",
            "--web-framework",
            "react",
        ],
        ["init", str(tmp_path / "c"), "--stack", "typescript", "--with-db"],
        ["init", str(tmp_path / "d"), "--stack", "typescript", "--python", "3.14"],
        ["init", str(tmp_path / "e"), "--web-framework", "svelte", "--no-verify"],
    ]
    for argv in cases:
        res = runner.invoke(app, argv)
        assert res.exit_code == 2, f"expected exit 2 for {argv}, got {res.exit_code}"
