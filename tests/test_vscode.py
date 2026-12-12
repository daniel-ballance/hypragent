"""Behavioral and property-based tests for `.vscode/` parity."""

from __future__ import annotations

import json
import os
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import HypragentConfig, Stack, VSCodeConfig, WebFramework
from hypragent.fs import read_json_object
from hypragent.vscode import (
    check_vscode,
    desired_extensions,
    desired_settings,
    merge_extensions,
    merge_settings,
    sync_vscode,
)

runner = CliRunner()

_USER_KEYS = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters="._-"
    ),
    min_size=1,
    max_size=24,
).map(lambda suffix: f"userCustom.{suffix}")

_JSON_SCALARS = st.one_of(st.booleans(), st.integers(-1000, 1000), st.text(max_size=20))
_STACK_SUBSETS = st.lists(
    st.sampled_from(["python", "rust-pyo3", "typescript", "typescript-web"]),
    min_size=1,
    unique=True,
)
_FRAMEWORKS = st.sampled_from([None, "react", "svelte"])


@settings(max_examples=80, deadline=None)
@given(
    user_settings=st.dictionaries(_USER_KEYS, _JSON_SCALARS, max_size=8),
    stacks=_STACK_SUBSETS,
    framework=_FRAMEWORKS,
)
def test_merge_settings_is_idempotent_and_preserves_user_keys(
    user_settings: dict[str, object],
    stacks: list[Stack],
    framework: WebFramework | None,
) -> None:
    config = HypragentConfig(stacks=stacks, web_framework=framework)
    managed = desired_settings(config)

    once = merge_settings(user_settings, managed)
    twice = merge_settings(once, managed)

    assert twice == once
    for key, value in user_settings.items():
        assert once[key] == value


@settings(max_examples=80, deadline=None)
@given(
    existing_recs=st.lists(
        st.text(
            alphabet=st.characters(
                whitelist_categories=("Ll", "Nd"), whitelist_characters=".-"
            ),
            min_size=3,
            max_size=20,
        ),
        max_size=10,
    ),
    stacks=_STACK_SUBSETS,
    framework=_FRAMEWORKS,
)
def test_merge_extensions_is_idempotent_and_deduplicated(
    existing_recs: list[str],
    stacks: list[Stack],
    framework: WebFramework | None,
) -> None:
    config = HypragentConfig(stacks=stacks, web_framework=framework)
    required = desired_extensions(config)
    existing: dict[str, object] = {
        "recommendations": existing_recs,
        "unwantedRecommendations": ["ms-python.vscode-pylance"],
    }

    once = merge_extensions(existing, required)
    twice = merge_extensions(once, required)

    assert twice == once
    recs = once["recommendations"]
    assert isinstance(recs, list)
    assert len(recs) == len(set(recs))
    assert set(required).issubset(set(recs))
    assert set(existing_recs).issubset(set(recs))
    assert once["unwantedRecommendations"] == ["ms-python.vscode-pylance"]


def test_vscode_sync_and_check_roundtrip_preserves_unrelated_settings(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.hypragent]\n"
        'stacks = ["python", "rust-pyo3", "typescript-web"]\n'
        'web_framework = "svelte"\n',
        encoding="utf-8",
    )
    vscode_dir = tmp_path / ".vscode"
    vscode_dir.mkdir()
    # JSONC input with comments, trailing commas, and UTF-8 non-ASCII value.
    (vscode_dir / "settings.json").write_text(
        "{\n"
        "  // Team comment\n"
        '  "editor.fontSize": 15,\n'
        '  "user.author": "José",\n'
        '  /* Legacy LS */ "python.languageServer": "Pylance",\n'
        "}\n",
        encoding="utf-8",
    )

    drift_before = runner.invoke(app, ["vscode", "check", str(tmp_path), "--json"])
    assert drift_before.exit_code == 1
    drift_payload = json.loads(drift_before.stdout)
    assert drift_payload["ok"] is False
    assert any("python.languageServer" in issue for issue in drift_payload["issues"])

    dry = runner.invoke(app, ["vscode", "sync", str(tmp_path), "--dry-run"])
    assert dry.exit_code == 0
    assert not (vscode_dir / "extensions.json").exists()

    synced = runner.invoke(app, ["vscode", "sync", str(tmp_path)])
    assert synced.exit_code == 0

    settings_raw = (vscode_dir / "settings.json").read_text(encoding="utf-8")
    assert "José" in settings_raw
    if os.name == "posix":
        assert ((vscode_dir / "extensions.json").stat().st_mode & 0o777) == 0o644

    assert "// Team comment" in settings_raw
    assert "/* Legacy LS */" in settings_raw
    settings_data = read_json_object(vscode_dir / "settings.json")
    assert settings_data["editor.fontSize"] == 15
    assert settings_data["python.defaultInterpreterPath"] == "${workspaceFolder}/.venv"
    assert settings_data["python.languageServer"] == "None"
    assert settings_data["rust-analyzer.check.command"] == "clippy"
    assert settings_data["oxc.typeAware"] is True
    svelte = settings_data["[svelte]"]
    typescript = settings_data["[typescript]"]
    assert isinstance(svelte, dict) and isinstance(typescript, dict)
    assert svelte["editor.defaultFormatter"] == "oxc.oxc-vscode"
    assert typescript["editor.codeActionsOnSave"]["source.fixAll.oxc"] == "explicit"

    ext_data = json.loads((vscode_dir / "extensions.json").read_text(encoding="utf-8"))
    assert {
        "ms-python.python",
        "charliermarsh.ruff",
        "astral-sh.ty",
        "rust-lang.rust-analyzer",
        "oxc.oxc-vscode",
        "svelte.svelte-vscode",
        "rvben.rumdl",
        "tamasfe.even-better-toml",
    }.issubset(set(ext_data["recommendations"]))

    check_after = runner.invoke(app, ["vscode", "check", str(tmp_path)])
    assert check_after.exit_code == 0

    second = sync_vscode(
        tmp_path,
        HypragentConfig(
            stacks=["python", "rust-pyo3", "typescript-web"], web_framework="svelte"
        ),
    )
    assert all(plan.status == "unchanged" for plan in second)
    assert (
        check_vscode(
            tmp_path,
            HypragentConfig(
                stacks=["python", "rust-pyo3", "typescript-web"], web_framework="svelte"
            ),
        )
        == []
    )


def test_vscode_check_rejects_invalid_config_and_bool_int_mismatch(
    tmp_path: Path,
) -> None:
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    (bad_dir / "pyproject.toml").write_text(
        "[tool.hypragent]\nunknown_option = true\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["vscode", "check", str(bad_dir)])
    assert result.exit_code == 2
    # Escaped Rich output must preserve `[tool.hypragent]`.
    assert "[tool.hypragent]" in result.output

    json_err = runner.invoke(app, ["vscode", "check", str(bad_dir), "--json"])
    assert json_err.exit_code == 2
    assert json.loads(json_err.stdout)["ok"] is False

    # Numeric 1 must not satisfy boolean True for `editor.formatOnSave`.
    type_dir = tmp_path / "type-mismatch"
    type_dir.mkdir()
    sync_vscode(type_dir, HypragentConfig())
    settings_path = type_dir / ".vscode" / "settings.json"
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["editor.formatOnSave"] = 1
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    issues = check_vscode(type_dir, HypragentConfig())
    assert any("editor.formatOnSave" in issue for issue in issues)


def test_vscode_sync_honors_disabled_switch_and_extras(tmp_path: Path) -> None:
    disabled_dir = tmp_path / "disabled"
    disabled_dir.mkdir()
    (disabled_dir / "pyproject.toml").write_text(
        "[tool.hypragent.vscode]\nsync = false\n",
        encoding="utf-8",
    )
    res_sync = runner.invoke(app, ["vscode", "sync", str(disabled_dir)])
    assert res_sync.exit_code == 0
    assert not (disabled_dir / ".vscode").exists()
    res_check = runner.invoke(app, ["vscode", "check", str(disabled_dir)])
    assert res_check.exit_code == 0

    extras_dir = tmp_path / "extras"
    extras_dir.mkdir()
    cfg = HypragentConfig(
        vscode=VSCodeConfig(
            extra_recommendations=["ms-vscode.makefile-tools"],
            extra_settings={"editor.tabSize": 2},
        )
    )
    sync_vscode(extras_dir, cfg)
    assert check_vscode(extras_dir, cfg) == []
    settings_data = json.loads(
        (extras_dir / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert settings_data["editor.tabSize"] == 2
    ext_data = json.loads(
        (extras_dir / ".vscode" / "extensions.json").read_text(encoding="utf-8")
    )
    assert "ms-vscode.makefile-tools" in ext_data["recommendations"]


def test_vscode_sync_supports_standalone_package_json_and_web_dir(
    tmp_path: Path,
) -> None:
    ts_only = tmp_path / "ts-only"
    ts_only.mkdir()
    (ts_only / "package.json").write_text(
        json.dumps({"name": "ts-only", "hypragent": {"stacks": ["typescript"]}}),
        encoding="utf-8",
    )
    res = runner.invoke(app, ["vscode", "sync", str(ts_only)])
    assert res.exit_code == 0, res.output
    ts_settings = json.loads(
        (ts_only / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert ts_settings["typescript.tsdk"] == "node_modules/typescript/lib"
    assert "[toml]" not in ts_settings
    ts_exts = json.loads(
        (ts_only / ".vscode" / "extensions.json").read_text(encoding="utf-8")
    )
    assert "tamasfe.even-better-toml" not in ts_exts["recommendations"]

    fullstack = tmp_path / "fullstack"
    fullstack.mkdir()
    (fullstack / "pyproject.toml").write_text(
        '[tool.hypragent]\nstacks = ["python", "typescript"]\nweb_dir = "./web"\n',
        encoding="utf-8",
    )
    res_full = runner.invoke(app, ["vscode", "sync", str(fullstack)])
    assert res_full.exit_code == 0, res_full.output
    full_settings = json.loads(
        (fullstack / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert full_settings["typescript.tsdk"] == "web/node_modules/typescript/lib"
    assert "[toml]" in full_settings


def test_vscode_check_flags_hardcoded_machine_paths_and_allows_workspace_vars(
    tmp_path: Path,
) -> None:
    cfg = HypragentConfig()
    sync_vscode(tmp_path, cfg)
    assert check_vscode(tmp_path, cfg) == []

    settings_path = tmp_path / ".vscode" / "settings.json"
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["custom.linuxPath"] = "/home/alice/.venv/bin/python"
    data["custom.macPath"] = "/Users/alice/dev/tool"
    data["custom.winPath"] = r"C:\Users\alice\tool.exe"
    data["custom.homePath"] = "~/bin/tool"
    data["custom.nested"] = {"paths": ["/opt/homebrew/bin/rg"]}
    data["custom.goodWorkspacePath"] = "${workspaceFolder}/scripts/check.sh"
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    issues = check_vscode(tmp_path, cfg)
    assert len(issues) == 5
    for key in (
        "custom.linuxPath",
        "custom.macPath",
        "custom.winPath",
        "custom.homePath",
        "custom.nested.paths[0]",
    ):
        assert any(key in issue for issue in issues)
    assert not any("custom.goodWorkspacePath" in issue for issue in issues)
