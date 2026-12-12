"""Exercise the shim policy through the scanner, CLI and offline gate."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import HypragentConfig, ShimsConfig
from hypragent.deps import audit_dependencies
from hypragent.gate import run_pipeline_gate
from hypragent.shims import check_shims


@pytest.mark.parametrize(
    "patch",
    [
        "import json\njson.dumps = replacement",
        "from pkg import Client as C\nC.send = replacement",
        "import pkg as p\np.Client.send = replacement",
        "import pkg as p\nalias = p.Client\nalias.send = replacement",
        "import pkg\ndel pkg.Client.send",
        "import pkg\npkg.timeout += 1",
        "import pkg\nsetattr(pkg, 'x', 1)",
        "import pkg as p\nchange = setattr\nchange(p, 'x', 1)",
        "from builtins import delattr as remove\nimport pkg\nremove(pkg, 'x')",
        "def patch():\n    import pkg\n    pkg.Client.send = replacement",
    ],
)
def test_patch_of_imported_object_requires_a_tag(tmp_path: Path, patch: str) -> None:
    (tmp_path / "patch.py").write_text(patch)
    report = check_shims(tmp_path, HypragentConfig())
    assert not report.ok
    (issue,) = report.diagnostics
    assert issue.rule == "shims:untagged-import-patch"
    assert issue.line == len(patch.splitlines())
    assert issue.hint is not None and "SHIM(package)" in issue.hint


def test_no_finding_for_local_mutations_or_tests(tmp_path: Path) -> None:
    (tmp_path / "demo.py").write_text(
        "import pkg\n"
        "from pkg import Client\n"
        "client = Client()\n"
        "client.x = 3\n"
        "setattr(client, 'timeout', 2)\n"
        "def configure(pkg, *, Client):\n"
        "    pkg.enabled = True\n"
        "    Client.send = replacement\n"
        "def local():\n"
        "    pkg = factory()\n"
        "    pkg.enabled = False\n"
        "def first():\n"
        "    import example\n"
        "def second(example):\n"
        "    example.value = 1\n"
    )
    (tmp_path / "test_examples.py").write_text("import pkg\npkg.send = fake\n")
    assert check_shims(tmp_path, HypragentConfig()).ok


def test_setter_alias_and_scope_of_escape(tmp_path: Path) -> None:
    (tmp_path / "demo.py").write_text(
        "write = object.__setattr__\n"
        "# ESCAPE(initialize frozen instance):\n"
        "write(self, 'value', 1)\n"
        "write(self, 'other', 2)\n"
    )
    result = CliRunner().invoke(app, ["shims", str(tmp_path), "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["escapes"] == [
        {"path": "demo.py", "line": 2, "reason": "initialize frozen instance"}
    ]
    assert [(d["rule"], d["line"]) for d in payload["diagnostics"]] == [
        ("shims:untagged-setattr", 4)
    ]


@pytest.mark.parametrize(
    "tag",
    [
        "ESCAPE(",
        "ESCAPE():",
        "ESCAPE(TODO):",
        "SHIM(pkg):",
        "SHIM( ): fix",
        "SHIM(pkg)",
    ],
)
def test_malformed_tags_do_not_authorize_writes(tmp_path: Path, tag: str) -> None:
    (tmp_path / "bad.py").write_text(f"import pkg\n# {tag}\npkg.send = fake\n")
    issues = check_shims(tmp_path, HypragentConfig()).diagnostics
    assert {d.rule for d in issues} == {
        "shims:invalid-tag",
        "shims:untagged-import-patch",
    }


@pytest.mark.parametrize(
    "value", ["never", "TBD.", "???", "N/A", " ", "later", "pkg >= X.Y"]
)
def test_placeholder_is_not_a_retirement_condition(tmp_path: Path, value: str) -> None:
    folder = tmp_path / "src/_shims"
    folder.mkdir(parents=True)
    (folder / "patch.py").write_text(
        f"# SHIM(pkg): correct header\n# Remove when: {value}\n"
    )
    (issue,) = check_shims(tmp_path, HypragentConfig()).diagnostics
    assert issue.rule == "shims:missing-remove-when"


def test_no_borrowed_conditions_and_custom_quarantine(tmp_path: Path) -> None:
    folder = tmp_path / "src/compat"
    folder.mkdir(parents=True)
    (folder / "patch.py").write_text(
        "# SHIM(first): restore missing header\n"
        "# SHIM(second): correct method\n"
        "# Remove when: upstream fixes issue 42\n"
    )
    cfg = HypragentConfig(shims=ShimsConfig(quarantine_dirs=["src/compat"]))
    report = check_shims(tmp_path, cfg)
    (issue,) = report.diagnostics
    assert issue.rule == "shims:missing-remove-when" and issue.line == 1
    assert report.shims[1].remove_when == "upstream fixes issue 42"
    cfg.shims.require_remove_when = False
    assert check_shims(tmp_path, cfg).ok


def test_import_checks_can_be_disabled_independently(tmp_path: Path) -> None:
    (tmp_path / "demo.py").write_text(
        "import pkg\npkg.method = replacement\nobject.__setattr__(self, 'x', 1)\n"
    )
    cfg = HypragentConfig(shims=ShimsConfig(require_tag_on_import_patch=False))
    (issue,) = check_shims(tmp_path, cfg).diagnostics
    assert issue.rule == "shims:untagged-setattr"
    cfg.shims = ShimsConfig(require_tag_on_setattr=False)
    (issue,) = check_shims(tmp_path, cfg).diagnostics
    assert issue.rule == "shims:untagged-import-patch"


@pytest.mark.parametrize(
    ("versions", "due"),
    [
        (["1.9"], False),
        (["1.10.0"], True),
        (["1.11"], True),
        (["1.10rc1"], False),
        (["1.9", "1.11"], False),
        (["2.0", "1.10"], True),
    ],
)
def test_offline_gate_checks_numeric_thresholds(
    tmp_path: Path, versions: list[str], due: bool
) -> None:
    folder = tmp_path / "src/_shims"
    folder.mkdir(parents=True)
    (folder / "patch.py").write_text(
        "import my_pkg\n"
        "# SHIM(my-pkg): correct header\n"
        "# Remove when: my-pkg >= 1.10\n"
        "my_pkg.send = fixed\n"
    )
    (tmp_path / "uv.lock").write_text(
        "".join(f'[[package]]\nname="my_pkg"\nversion="{v}"\n' for v in versions)
    )
    cfg = HypragentConfig()
    assert check_shims(tmp_path, cfg).ok
    audit = audit_dependencies(tmp_path, cfg, offline=True)
    assert audit.ok and bool(audit.warnings) == due
    assert audit.active_shims[0].review_at == "1.10"
    gate = run_pipeline_gate(tmp_path, cfg, from_stage=0, through_stage=0)
    assert gate.ok != due
    if due:
        assert "patch.py:2 SHIM(my-pkg)" in gate.steps[0].output
        assert "review threshold" in gate.steps[0].output


def test_typescript_comments_and_pnpm_review(tmp_path: Path) -> None:
    folder = tmp_path / "src/_shims"
    folder.mkdir(parents=True)
    (folder / "fix.ts").write_text(
        'const sample = "// SHIM(fake): demo";\n'
        "/* SHIM(@scope/pkg): restore missing header\n"
        " * Remove when: @scope/pkg >= 2.0.0\n"
        " */\n"
    )
    (tmp_path / "pnpm-lock.yaml").write_text(
        "packages:\n  '@scope/pkg@2.1.0':\n    resolution: {}\n"
    )
    cfg = HypragentConfig(stacks=["typescript"], web_dir=".")
    report = check_shims(tmp_path, cfg)
    assert report.ok
    assert [s.package for s in report.shims] == ["@scope/pkg"]
    audit = audit_dependencies(tmp_path, cfg, offline=True, strict=True)
    assert not audit.ok
    assert "fix.ts:2 SHIM(@scope/pkg)" in audit.warnings[0]
