"""Equivalent code layouts should receive the same architectural decisions."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.config import (
    CapsConfig,
    HypragentConfig,
    load_config,
    resolve_project_root,
)
from hypragent.hygiene import check_hygiene
from hypragent.shims import check_shims
from hypragent.tests_audit import check_tests


@pytest.mark.parametrize(
    "statement",
    [
        "import demo.cli",
        "from demo.cli import main",
        "from demo import cli as command",
        "from .. import cli",
        "from ..cli import main",
    ],
)
def test_python_boundary_covers_equivalent_imports(
    tmp_path: Path, statement: str
) -> None:
    src = tmp_path / "src/demo/core"
    src.mkdir(parents=True)
    (src / "util.py").write_text(statement)
    (src.parent / "cli.py").write_text("def main(): pass")
    cfg = HypragentConfig.model_validate(
        {
            "boundaries": {
                "forbid_imports": [
                    {"from": "src/demo/core", "forbid": ["demo.cli"]},
                ]
            }
        }
    )
    report = check_hygiene(tmp_path, cfg)
    assert [(d.rule, d.line) for d in report.diagnostics] == [
        ("hygiene:forbid-import", 1)
    ]


def test_companion_and_root_apply_same_boundary(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.hypragent]\nstacks=["python","typescript"]\nweb_dir="web"\n'
        "[tool.hypragent.boundaries]\n"
        'forbid_imports=[{from="web/src/lib",forbid=["react"]}]\n'
    )
    web = tmp_path / "web"
    src = web / "src"
    (src / "lib").mkdir(parents=True)
    (src / "library").mkdir()
    (web / "package.json").write_text("{}")
    (src / "lib/a.ts").write_text(
        '// import "react";\nconst s = \'import "react"\';\n'
        'import {\n  useState,\n} from "react";\n'
    )
    (src / "library/b.ts").write_text('import React from "react";')
    for folder in (tmp_path, web, src):
        cfg = load_config(folder)
        assert resolve_project_root(folder) == tmp_path
        report = check_hygiene(folder, cfg)
        assert [(d.path, d.line) for d in report.diagnostics] == [
            ("web/src/lib/a.ts", 3)
        ]
    (web / "package.json").write_text('{"hypragent": {}}')
    assert resolve_project_root(web) == web


def test_flat_source_still_checked_after_adding_tests(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("from lib import _private")
    cfg = HypragentConfig()
    before = check_hygiene(tmp_path, cfg)
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_smoke.py").touch()
    assert before.diagnostics[0].rule == "hygiene:private-imports"
    assert check_hygiene(tmp_path, cfg).diagnostics == before.diagnostics


def test_only_test_audit_owns_source_read_exceptions(tmp_path: Path) -> None:
    src = tmp_path / "lib"
    src.mkdir()
    file = src / "read.test.ts"
    file.write_text('// ALLOW_SOURCE_READ: compiler input\nimport s from "./a.ts?raw";')
    cfg = HypragentConfig(stacks=["typescript"])
    assert check_tests(tmp_path, cfg).ok
    assert check_hygiene(tmp_path, cfg).ok
    file.write_text('readFileSync("../lib/a.ts");')
    assert check_tests(tmp_path, cfg).diagnostics[0].rule == "tests:source-scraping"
    cfg.tests.forbid_source_scraping = False
    assert check_tests(tmp_path, cfg).ok


def test_methods_do_not_share_debt_and_elif_is_flat(tmp_path: Path) -> None:
    code = tmp_path / "example.py"
    method = "    def build(self):\n        x = 1\n        return x\n"
    code.write_text("class Legacy:\n" + method)
    cfg = HypragentConfig(caps=CapsConfig(function_loc=2))
    assert check_hygiene(tmp_path, cfg, baseline=True).ok
    assert check_hygiene(tmp_path, cfg).ok
    code.write_text("class Legacy:\n" + method + "class New:\n" + method)
    assert "New.build" in check_hygiene(tmp_path, cfg).diagnostics[0].message
    code.write_text(
        "def choose(i):\n    if i == 0: return 0\n"
        + "".join(f"    elif i == {i}: return {i}\n" for i in range(1, 9))
    )
    assert check_hygiene(tmp_path, HypragentConfig()).ok


def test_baseline_reports_write_even_on_error(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.hypragent.caps]\nfile_loc=1")
    (tmp_path / "app.py").write_text("x = 1\ny = 2\n")
    (tmp_path / "ruff.toml").touch()
    result = CliRunner().invoke(app, ["hygiene", str(tmp_path), "--baseline"])
    assert result.exit_code == 1
    assert "ratchet.json" in result.output
    ratchet = tmp_path / ".hypragent/ratchet.json"
    assert json.loads(ratchet.read_text())["file_loc"] == {"app.py": 2}


def test_python_shim_tags_must_be_comments(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        'example = "# SHIM(foo): demo"\nobject.__setattr__(x, "name", "value")\n'
    )
    report = check_shims(tmp_path, HypragentConfig())
    assert [d.rule for d in report.diagnostics] == ["shims:untagged-setattr"]


def test_literal_imports_across_packages_and_scripts(tmp_path: Path) -> None:
    cfg = HypragentConfig.model_validate(
        {
            "stacks": ["typescript"],
            "boundaries": {"forbid_imports": [{"from": ".", "forbid": ["react"]}]},
        }
    )
    fixtures = {
        "packages/core/src/widget.ts": (
            'import type { Node as N } from "react";\n'
            'export {\n thing as other\n} from "react/client";\n'
            'import React = require("react");\n'
            'const mod = await import(\n /* comment */ "react"\n);\n'
            "const {a: b} = require(\x60react/foo\x60);\n"
            'type Foo = import("react").Node;\n'
        ),
        "apps/a/src/view.tsx": (
            'const view = <h1>require("react")</h1>;\n'
            'const lazy = () => import("react");'
        ),
        "src/c.svelte": (
            '<!-- <script>require("react")</script> -->\n'
            '<p>import "react"</p>\n<script lang="ts">\n'
            'import React from "react";\n</script>'
        ),
        "packages/adapter/index.cts": 'require("react")',
        "tools.mts": 'import "react"',
    }
    for name, code in fixtures.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(code)
    report = check_hygiene(tmp_path, cfg)
    assert sorted((str(d.path), d.line or 0) for d in report.diagnostics) == [
        ("apps/a/src/view.tsx", 2),
        ("packages/adapter/index.cts", 1),
        *(("packages/core/src/widget.ts", i) for i in [1, 2, 5, 6, 9, 10]),
        ("src/c.svelte", 4),
        ("tools.mts", 1),
    ]


@pytest.mark.parametrize(
    "source",
    [
        '/* require("react") */ // import("react")',
        'const sample = \'require("react")\'; const re = /import("react")/;',
        'const note = `example: import("react")`;',
        'import("react-dom"); require("react.testkit");',
        'obj.require("react"); require.resolve("react"); obj.import("react");',
        'import(`react/${name}`); require("react" + name);',
        'function fn(require: Loader) { require("react"); }',
        'const fn = require => require("react");',
        'function require(name: string) {} require("react");',
        'import { load as require } from "local"; require("react");',
        'const require = custom; require("react");',
    ],
)
def test_import_lookalikes_are_allowed(tmp_path: Path, source: str) -> None:
    (tmp_path / "mod.ts").write_text(source)
    config = HypragentConfig.model_validate(
        {
            "stacks": ["typescript"],
            "boundaries": {"forbid_imports": [{"from": ".", "forbid": ["react"]}]},
        }
    )
    assert check_hygiene(tmp_path, config).ok


def test_require_shadowing_is_local_and_cross_test_matches_suffixes(
    tmp_path: Path,
) -> None:
    (tmp_path / "example.test.ts").write_text(
        'function local(require: Loader) { require("./one.spec.ts"); }\n'
        'require("./two.test.js");\n'
        'import("./other.spec");\n'
        'import("./helper.testing");\n'
        'import("./format.specification");\n'
    )
    report = check_hygiene(tmp_path, HypragentConfig(stacks=["typescript"]))
    assert [(d.rule, d.line) for d in report.diagnostics] == [
        ("hygiene:cross-test-import", 2),
        ("hygiene:cross-test-import", 3),
    ]
