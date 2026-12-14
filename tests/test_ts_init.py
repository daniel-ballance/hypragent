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
from hypragent.init import InitOptions, init_project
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
    # 1. Greenfield (empty) populates full strict defaults + `include`.
    fresh_once = merge_tsconfig_json("", framework=framework)
    fresh_twice = merge_tsconfig_json(fresh_once, framework=framework)
    assert fresh_twice == fresh_once
    fresh_parsed = json.loads(fresh_once)
    fresh_opts = fresh_parsed["compilerOptions"]
    assert fresh_opts["strict"] is True
    assert fresh_parsed["include"] == ["src", "vite.config.ts"]
    if framework is None:
        assert fresh_opts["types"] == ["node"]
        assert "jsx" not in fresh_opts
    elif framework == "react":
        assert fresh_opts["jsx"] == "react-jsx"
        assert fresh_opts["types"] == ["vite/client"]
    else:
        assert fresh_opts["resolveJsonModule"] is True
        assert fresh_opts["types"] == ["vite/client"]

    # 2. Brownfield only merges missing strictness flags; never rewrites include/emit.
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
    assert parsed["include"] == [extra_include]
    assert "noEmit" not in opts
    assert "types" not in opts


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
    assert pkg["scripts"]["lint"] == (
        "oxlint --deny-warnings -D typescript/no-explicit-any "
        "-D typescript/ban-ts-comment src vite.config.ts"
    )
    assert pkg["files"] == ["dist"]
    assert pkg["exports"]["."]["import"] == "./dist/index.js"
    assert pkg["exports"]["."]["types"] == "./dist/index.d.ts"
    assert "private" not in pkg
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
    agents = (cli_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "SHIM(package): reason" in agents
    assert "Remove when: package >= X.Y" in agents
    cli_pkg = json.loads((cli_dir / "package.json").read_text(encoding="utf-8"))
    assert cli_pkg["bin"] == {"ts-cli": "./dist/cli.js"}
    live = cli_pkg["hypragent"]["live"]["targets"][0]
    assert live["name"] == "cli-version"
    assert live["expect_stdout_exact"] == "ts-cli 0.1.0\n"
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
    live = api_pkg["hypragent"]["live"]["targets"][0]
    assert live["name"] == "api-health"
    assert live["expect_stdout_exact"] == '{"status":"ok"}'
    assert api_pkg["hypragent"]["boundaries"]["forbid_imports"][0]["from"] == (
        "src/api.ts"
    )
    assert "\t$(HYPRAGENT) gate --full\n" in (api_dir / "Makefile").read_text(
        encoding="utf-8"
    )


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
    assert react_pkg["hypragent"]["boundaries"]["forbid_imports"] == [
        {"from": "src/lib", "forbid": ["react", "react-dom", "svelte"]}
    ]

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
    assert settings_data["[svelte]"]["editor.defaultFormatter"] == "oxc.oxc-vscode"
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


def test_brownfield_ts_preserves_cjs_handles_jsonc_and_aborts_atomically(
    tmp_path: Path,
) -> None:
    # 1. Existing CommonJS package must not get `"type": "module"` or `"private": true`.
    cjs_dir = tmp_path / "legacy-cjs"
    cjs_dir.mkdir()
    (cjs_dir / "package.json").write_text(
        json.dumps({"name": "legacy-cjs", "main": "./index.cjs"}) + "\n",
        encoding="utf-8",
    )
    (cjs_dir / "tsconfig.json").write_text(
        "{\n"
        "  // JSONC comment from tsc --init\n"
        '  "extends": "@tsconfig/node22/tsconfig.json",\n'
        '  "compilerOptions": {\n'
        '    "outDir": "dist",\n'
        "  },\n"
        "}\n",
        encoding="utf-8",
    )
    res = init_project(InitOptions(target_dir=cjs_dir, verify=False))
    assert res.mode == "brownfield"
    pkg = json.loads((cjs_dir / "package.json").read_text(encoding="utf-8"))
    assert "type" not in pkg
    assert "private" not in pkg
    tsconfig = json.loads((cjs_dir / "tsconfig.json").read_text(encoding="utf-8"))
    assert tsconfig["compilerOptions"]["strict"] is True
    # Must not inject `module` / `types` when `extends` is present.
    assert "module" not in tsconfig["compilerOptions"]

    # 2. Malformed tsconfig.json must abort BEFORE touching package.json.
    broken_dir = tmp_path / "broken-ts"
    broken_dir.mkdir()
    orig_pkg = '{"name": "broken-ts"}\n'
    (broken_dir / "package.json").write_text(orig_pkg, encoding="utf-8")
    (broken_dir / "tsconfig.json").write_text("{ invalid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        init_project(InitOptions(target_dir=broken_dir, verify=False))
    assert (broken_dir / "package.json").read_text(encoding="utf-8") == orig_pkg


def test_scoped_ts_cli_nested_git_safety_and_ci_workflow_pins(tmp_path: Path) -> None:
    # Scoped npm CLI strips `@scope/` for bin command key and avoids nested `.git`.
    parent = tmp_path / "monorepo"
    parent.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=parent, check=True, capture_output=True
    )
    sub = parent / "packages" / "cool-cli"
    res = init_project(
        InitOptions(
            target_dir=sub,
            name="@myorg/cool-cli",
            primary_stack="typescript",
            profile="cli",
            with_ci=True,
            verify=False,
        )
    )
    assert res.project_name == "@myorg/cool-cli"
    assert not (sub / ".git").exists()
    pkg = json.loads((sub / "package.json").read_text(encoding="utf-8"))
    assert pkg["bin"] == {"cool-cli": "./dist/cli.js"}
    ci_text = (sub / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "version: 12" in ci_text
    assert "astral-sh/setup-uv@v5" in ci_text
    assert "node-version: '22'" in ci_text
    assert (
        "uv tool install git+https://github.com/daniel-ballance/hypragent.git"
        in ci_text
    )
    assert "run: hypragent gate" in ci_text
    assert "git rev-parse --verify -q HEAD~1" in ci_text
    assert "uvx hypragent" not in ci_text
    # Parent git repo must not have core.hooksPath mutated by child init.
    parent_cfg = subprocess.run(
        ["git", "config", "--local", "--get", "core.hooksPath"],
        cwd=parent,
        text=True,
        capture_output=True,
        check=False,
    )
    assert parent_cfg.returncode != 0


def test_brownfield_npm_lib_preserves_implicit_tsconfig_and_warns_lockfile(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "npm-lib"
    (proj / "lib").mkdir(parents=True)
    (proj / "lib" / "main.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (proj / "package.json").write_text(
        json.dumps({"name": "npm-lib", "scripts": {"build": "tsc"}}) + "\n",
        encoding="utf-8",
    )
    (proj / "package-lock.json").write_text("{}\n", encoding="utf-8")
    (proj / "tsconfig.json").write_text(
        json.dumps({"compilerOptions": {"outDir": "dist"}}) + "\n",
        encoding="utf-8",
    )

    res = init_project(InitOptions(target_dir=proj, verify=False))
    assert res.mode == "brownfield"
    assert any("package-lock.json" in note for note in res.notes)
    assert not (proj / "vite.config.ts").exists()
    tsconfig = json.loads((proj / "tsconfig.json").read_text(encoding="utf-8"))
    assert "include" not in tsconfig
    assert "noEmit" not in tsconfig["compilerOptions"]
    assert tsconfig["compilerOptions"]["strict"] is True
    pkg = json.loads((proj / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["build"] == "tsc"
    assert pkg["scripts"]["lint"] == (
        "oxlint --deny-warnings -D typescript/no-explicit-any "
        "-D typescript/ban-ts-comment lib"
    )
    assert pkg["knip"] == {"project": ["lib/**/*.ts"]}


def test_explicit_ts_stack_ignores_tooling_only_pyproject_and_validates_config(
    tmp_path: Path,
) -> None:
    from hypragent.steps import stage1_steps

    mixed = tmp_path / "ts-with-toml"
    mixed.mkdir()
    (mixed / "pyproject.toml").write_text(
        "[tool.rumdl]\ndisable = ['MD013']\n", encoding="utf-8"
    )
    init_project(
        InitOptions(target_dir=mixed, primary_stack="typescript", verify=False)
    )
    cfg = load_config(mixed)
    assert cfg.stacks == ["typescript"]
    assert check_vscode(mixed, cfg) == []
    assert any(s.name == "pnpm check" for s in stage1_steps(cfg))
    settings_data = json.loads(
        (mixed / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert settings_data["typescript.tsdk"] == "node_modules/typescript/lib"
    assert "[python]" not in settings_data

    # Config validators reject empty stacks and path-traversal web_dir.
    bad = tmp_path / "bad-cfg"
    bad.mkdir()
    (bad / "pyproject.toml").write_text(
        '[tool.hypragent]\nstacks = ["python"]\nweb_dir = "../outside"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="relative path inside the repository"):
        load_config(bad)
