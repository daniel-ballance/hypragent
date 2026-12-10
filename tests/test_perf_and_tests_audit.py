"""Behavioral contracts for the Stage 1 test audit and Stage 4 budgets."""

from __future__ import annotations

import gzip
import json
import shlex
import sys
import time
from pathlib import Path
from textwrap import dedent

import pytest
import typer
from typer.testing import CliRunner

from hypragent.cli.perf_cmd import register_perf_and_tests_commands
from hypragent.config import (
    HypragentConfig,
    ImportBudgetRule,
    PerfBenchmark,
    PerfConfig,
    TestsConfig,
)
from hypragent.perf import check_perf, profile_python_imports
from hypragent.tests_audit import check_tests, parse_pytest_durations


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def test_python_audit_filters_files_and_resolves_project_root(tmp_path: Path) -> None:
    _write(tmp_path / "pyproject.toml", "")
    _write(tmp_path / "src/production.py", "import time\ntime.sleep(1)")
    _write(tmp_path / "src/test_embedded.py", "import time as clock\nclock.sleep(1)")
    _write(
        tmp_path / "tests/helpers.py",
        """
        from asyncio import sleep as pause
        from time import sleep
        import anyio, asyncio
        sleep(1)
        asyncio.sleep(1)
        pause(1)  # ALLOW_SLEEP: measuring elapsed time
        # ALLOW_SLEEP: cancellation test
        anyio.sleep(1)
        anyio.sleep(1)
        label = "# ALLOW_SLEEP: just a string"
        pause(1)
        def test_fixture(sleep):
            sleep(1)
        def test_other():
            from another_module import pause
            pause(1)
        """,
    )
    _write(tmp_path / "tests/unrelated.py", "from elsewhere import sleep\nsleep(1)")
    report = check_tests(tmp_path / "tests", HypragentConfig())
    assert (report.check, report.stage, report.ok) == ("tests", 1, False)
    assert {d.rule for d in report.diagnostics} == {"tests:sleep-sync"}
    assert [(d.path, d.line) for d in report.diagnostics] == [
        ("src/test_embedded.py", 2),
        ("tests/helpers.py", 4),
        ("tests/helpers.py", 5),
        ("tests/helpers.py", 9),
        ("tests/helpers.py", 11),
    ]
    assert check_tests(
        tmp_path, HypragentConfig(tests=TestsConfig(forbid_sleep=False))
    ).ok


def test_python_audit_distinguishes_source_paths_from_fixture_reads(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path / "tests/test_reader.py",
        """
        import inspect
        from pathlib import Path
        inspect.getsource(example)
        inspect.getsourcelines(example)
        (root / "src" / "mod.py").read_text()
        Path("src/pkg/mod.py").read_bytes()
        open("src")
        open(file=Path(root, "src", "mod.py"))
        (root / "fixtures" / "sources.py").read_text()
        open("notsrc/pkg/mod.py")
        Path("src/unused.py").exists()
        open("fixture.txt", encoding="src")
        "inspect.getsource(example)"
        """,
    )
    report = check_tests(tmp_path, HypragentConfig())
    assert {(d.rule, d.line) for d in report.diagnostics} == {
        ("tests:source-scraping", i) for i in range(3, 9)
    }
    assert check_tests(
        tmp_path, HypragentConfig(tests=TestsConfig(forbid_source_scraping=False))
    ).ok


def test_typescript_audit_in_nested_web_project(tmp_path: Path) -> None:
    config = HypragentConfig(stacks=["typescript-web"], web_dir="client")
    _write(tmp_path / "client/src/timer.ts", "setTimeout(done, 50)")
    source = """
        setTimeout(done, 50);
        // ALLOW_SLEEP: testing a timer
        setTimeout(done, 50);
        setTimeout(done, 50); // ALLOW_SLEEP: measuring a timer
        import text from './Component.tsx?raw';
        const files = import.meta.glob('./*.ts', { as: 'raw' });
        readFileSync(
            '../src/App.tsx'
        );
        readFileSync('./fixtures/App.tsx');
        // setTimeout(done, 50)
        const example = "setTimeout(done, 50)";
        readFileSync(/* previous file: src/App.tsx */ 'fixtures/App.tsx');
        readFileSync('./notsrc/App.tsx');
    """
    paths = [
        "src/component.spec.tsx",
        "src/timer.test.ts",
        "tests/helpers.ts",
        "src/view.test.tsx",
        "src/app.spec.ts",
    ]
    for path in paths:
        _write(tmp_path / "client" / path, source)
    report = check_tests(tmp_path, config)
    assert {(d.path, d.line, d.rule) for d in report.diagnostics} == {
        (f"client/{path}", i, rule)
        for path in paths
        for i, rule in [
            (1, "tests:sleep-sync"),
            (5, "tests:source-scraping"),
            (6, "tests:source-scraping"),
            (7, "tests:source-scraping"),
        ]
    }
    config.tests.forbid_sleep = False
    assert {d.rule for d in check_tests(tmp_path, config).diagnostics} == {
        "tests:source-scraping"
    }
    config.tests.forbid_source_scraping = False
    assert check_tests(tmp_path, config).ok


_DURATIONS = """\
===== slowest durations =====
2.00s setup tests/test_x.py::test_boundary
1.23s call     tests/test_x.py::test_big[with spaces]
0.50s call     tests/test_x.py::test_other
0.20s call     tests/test_x.py::test_boundary
4.01s teardown tests/test_x.py::test_boundary
3 passed in 8.22s
"""


def test_duration_parser_reports_call_milliseconds() -> None:
    assert parse_pytest_durations(_DURATIONS) == [
        ("tests/test_x.py::test_big[with spaces]", 1230.0),
        ("tests/test_x.py::test_other", 500.0),
        ("tests/test_x.py::test_boundary", 200.0),
    ]
    assert parse_pytest_durations("..s call malformed\n3 passed in 1.02s") == []
    assert parse_pytest_durations("4.03s call test_equal.py::test_limit") == [
        ("test_equal.py::test_limit", 4030.0)
    ]


@pytest.mark.parametrize("local", [False, True])
def test_duration_command_is_opt_in_and_honors_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, local: bool
) -> None:
    cmd = tmp_path / (".venv/bin/pytest" if local else "bin/uv")
    argv_prefix = [] if local else ["run", "pytest"]
    _write(
        cmd,
        f"""\
        #!{sys.executable}
        import os, sys
        assert "VIRTUAL_ENV" not in os.environ and "UV_PROJECT" not in os.environ
        assert sys.argv[1:{1 + len(argv_prefix)}] == {argv_prefix!r}
        assert "--durations=0" in sys.argv and "-q" in sys.argv
        print({_DURATIONS!r})
        """,
    ).chmod(0o755)
    monkeypatch.setenv("PATH", str(cmd.parent))
    monkeypatch.setenv("VIRTUAL_ENV", "outer")
    monkeypatch.setenv("UV_PROJECT", "outer")
    config = HypragentConfig(tests=TestsConfig(max_test_duration_ms=200))
    assert check_tests(tmp_path, config).ok
    report = check_tests(tmp_path, config, check_durations=True)
    assert [(d.rule, d.path) for d in report.diagnostics] == [
        ("tests:slow-test", "tests/test_x.py"),
        ("tests:slow-test", "tests/test_x.py"),
    ]
    assert "test_big[with spaces]" in report.diagnostics[0].message
    assert "test_other" in report.diagnostics[1].message
    config.stacks = ["typescript"]
    assert check_tests(tmp_path, config, check_durations=True).ok
    assert check_tests(tmp_path, HypragentConfig(), check_durations=True).ok


def test_import_budgets_exercise_cli_and_import_in_fresh_processes(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "src/dependency.py", "import email.parser")
    _write(
        tmp_path / "src/entry.py",
        """
        import sys
        import typer
        app = typer.Typer()
        @app.command()
        def main(load: bool = False):
            if load:
                import dependency
                sys.modules["extras.child"] = dependency
            print("user output")
            raise SystemExit(0)
        """,
    )
    rules = [
        ImportBudgetRule(
            name="callback",
            cli_callable="entry:app",
            cli_args=["--load"],
            forbid=["extras", "dependency"],
        ),
        ImportBudgetRule(name="help", cli_callable="entry:app", forbid=["dependency"]),
        ImportBudgetRule(
            name="leaf", import_module="dependency", forbid=["email.parser"]
        ),
        ImportBudgetRule(
            name="prefix", import_module="dependency", forbid=["email.parse"]
        ),
    ]
    report = check_perf(
        tmp_path, HypragentConfig(perf=PerfConfig(import_budgets=rules))
    )
    assert (report.check, report.stage, report.ok) == ("perf", 4, False)
    callback, help_budget, leaf, prefix = report.import_budgets
    assert [b.ok for b in report.import_budgets] == [False, True, False, True]
    assert callback.eager_modules == ["dependency", "extras.child"]
    assert help_budget.eager_modules == prefix.eager_modules == []
    assert leaf.eager_modules == ["email.parser"]
    assert len(report.diagnostics) == 2
    for diag, budget in zip(report.diagnostics, (callback, leaf), strict=True):
        assert diag.rule == "perf:eager-import"
        assert diag.hint is not None and budget.top_imports[0].module in diag.hint


def test_profile_uses_project_python_src_and_clean_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "pyproject.toml", "")
    _write(tmp_path / "external/support.py", "")
    _write(
        tmp_path / "src/profile_me.py",
        "import support\nimport os\nassert os.getenv('PROBE')",
    )
    wrapper = _write(
        tmp_path / ".venv/bin/python",
        f"""\
        #!/bin/sh
        test -z "$VIRTUAL_ENV" && test -z "$UV_PROJECT" || exit 1
        export PROBE=1
        exec {shlex.quote(sys.executable)} "$@"
        """,
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "external"))
    monkeypatch.setenv("VIRTUAL_ENV", "outer")
    monkeypatch.setenv("UV_PROJECT", "outer")
    entries = profile_python_imports(tmp_path / "src", "profile_me", top_n=3)
    assert len(entries) == 3
    assert entries == sorted(entries, key=lambda e: e.cumulative_ms, reverse=True)
    assert all(e.cumulative_ms >= e.self_ms >= 0 for e in entries)
    assert "support" in {
        e.module for e in profile_python_imports(tmp_path, "profile_me", top_n=500)
    }
    with pytest.raises(ValueError, match="missing_sample_module"):
        profile_python_imports(tmp_path, "missing_sample_module")


def test_registered_root_help_keeps_audit_and_perf_imports_lazy(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path / "registered.py",
        """
        import typer
        from hypragent.cli.perf_cmd import register_perf_and_tests_commands

        app = typer.Typer(add_completion=False)
        register_perf_and_tests_commands(app)
        """,
    )
    rule = ImportBudgetRule(
        name="root help",
        cli_callable="registered:app",
        cli_args=["--help"],
        forbid=[
            "hypragent.config",
            "hypragent.tests_audit",
            "hypragent.perf",
            "pydantic",
        ],
    )
    report = check_perf(
        tmp_path, HypragentConfig(perf=PerfConfig(import_budgets=[rule]))
    )
    assert report.ok, report.diagnostics


def test_bundle_budget_measures_individual_compressed_assets(tmp_path: Path) -> None:
    config = HypragentConfig(
        stacks=["python", "typescript"],
        web_dir="web",
        perf=PerfConfig(max_bundle_kb=1, max_bundle_gzip_kb=1),
    )
    dist = tmp_path / "web/dist"
    _write(dist / "assets/ignore.js.map", "map" * 2000)
    _write(tmp_path / "dist/wrong.js", "wrong" * 2000)
    assert [d.rule for d in check_perf(tmp_path, config).diagnostics] == [
        "perf:bundle-missing"
    ]
    assets = {f"main.{ext}": ext.encode() * 1500 for ext in ("js", "mjs", "cjs", "css")}
    for name, content in assets.items():
        (dist / "assets" / name).write_bytes(content)
    raw = sum(map(len, assets.values())) / 1024
    compressed = sum(len(gzip.compress(b, mtime=0)) for b in assets.values()) / 1024
    config.perf.max_bundle_kb = raw
    config.perf.max_bundle_gzip_kb = compressed
    report = check_perf(tmp_path, config)
    assert report.ok and report.bundle is not None
    assert report.bundle.model_dump() == {
        "dist_dir": "web/dist",
        "file_count": 4,
        "raw_kb": raw,
        "gzip_kb": compressed,
    }
    config.perf.max_bundle_kb = raw / 2
    assert [d.rule for d in check_perf(tmp_path, config).diagnostics] == [
        "perf:bundle-size"
    ]
    config.perf.max_bundle_gzip_kb = compressed / 2
    assert {d.rule for d in check_perf(tmp_path, config).diagnostics} == {
        "perf:bundle-size",
        "perf:bundle-gzip-size",
    }
    config.stacks = ["python"]
    assert check_perf(tmp_path, config).bundle is None


def test_benchmark_recording_uses_median_after_warmup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = _write(
        tmp_path / "work/run.py",
        """
        from pathlib import Path
        with Path("calls").open("a") as output:
            output.write("ran\\n")
    """,
    )
    bench = PerfBenchmark(
        name="work",
        cwd="work",
        command=[sys.executable, command.name],
        warmup=1,
        runs=3,
        max_ms=250,
    )
    config = HypragentConfig(
        perf=PerfConfig(benchmarks=[bench], baseline_file="metrics/run.json")
    )
    ticks = iter([0, 4, 4, 4.125, 5, 5.875, 6, 6.25])
    monkeypatch.setattr(time, "perf_counter", lambda: next(ticks))
    report = check_perf(tmp_path, config, record_baseline=True)
    assert report.ok and report.benchmarks[0].median_ms == 250
    assert (tmp_path / "work/calls").read_text().splitlines() == ["ran"] * 4
    assert json.loads((tmp_path / "metrics/run.json").read_text()) == {
        "benchmarks": {"work": 250}
    }


@pytest.mark.parametrize(
    ("previous", "measured", "failed"),
    [
        (100, 110, False),
        (100, 130, False),
        (1000, 1100, False),
        (100, 170, True),
        (250, 300, True),  # Exactly 20% and 50 ms.
    ],
)
def test_regression_requires_both_thresholds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    previous: int,
    measured: int,
    *,
    failed: bool,
) -> None:
    bench = PerfBenchmark(
        name="b", command=[sys.executable, "-c", "pass"], runs=1, warmup=0
    )
    config = HypragentConfig(perf=PerfConfig(benchmarks=[bench]))
    _write(
        tmp_path / config.perf.baseline_file,
        json.dumps({"benchmarks": {"b": previous}}),
    )
    ticks = iter([0.0, measured / 1000])
    monkeypatch.setattr(time, "perf_counter", lambda: next(ticks))
    report = check_perf(tmp_path, config)
    (outcome,) = report.benchmarks
    assert report.ok == outcome.ok == (not failed)
    assert outcome.baseline_ms == previous
    assert outcome.delta_ms == pytest.approx(measured - previous)
    assert outcome.delta_pct == pytest.approx(100 * (measured - previous) / previous)
    assert [d.rule for d in report.diagnostics] == (
        ["perf:benchmark-regression"] if failed else []
    )


def test_failed_benchmarks_preserve_existing_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benches = [
        PerfBenchmark(
            name="slow",
            command=[sys.executable, "-c", "pass"],
            max_ms=1,
            runs=1,
            warmup=0,
        ),
        PerfBenchmark(
            name="exit", command=[sys.executable, "-c", "raise SystemExit(3)"]
        ),
        PerfBenchmark(name="missing", command=["./missing-command"]),
    ]
    config = HypragentConfig(perf=PerfConfig(benchmarks=benches))
    original = '{"benchmarks": {"prior": 42}}\n'
    path = _write(tmp_path / config.perf.baseline_file, original)
    ticks = iter([0, 1, 2, 3, 4])
    monkeypatch.setattr(time, "perf_counter", lambda: next(ticks))
    report = check_perf(tmp_path, config, record_baseline=True)
    assert not report.ok and not report.benchmarks[0].ok
    assert [d.rule for d in report.diagnostics] == [
        "perf:benchmark-cap",
        "perf:benchmark-command",
        "perf:benchmark-command",
    ]
    assert path.read_text() == original


@pytest.fixture
def app() -> typer.Typer:
    local_app = typer.Typer()
    register_perf_and_tests_commands(local_app)
    return local_app


def test_cli_audit_and_profile_commands(tmp_path: Path, app: typer.Typer) -> None:
    runner = CliRunner()
    test = _write(tmp_path / "tests/test_example.py", "import time\ntime.sleep(1)")
    res = runner.invoke(app, ["tests", str(tmp_path), "--durations", "--json"])
    assert (
        res.exit_code == 1
        and json.loads(res.stdout)["diagnostics"][0]["rule"] == "tests:sleep-sync"
    )
    test.unlink()
    assert runner.invoke(app, ["tests", str(tmp_path)]).exit_code == 0
    res = runner.invoke(app, ["perf", str(tmp_path), "--json"])
    assert res.exit_code == 0 and json.loads(res.stdout)["summary"] == (
        "No performance budgets configured under [tool.hypragent.perf]."
    )
    res = runner.invoke(
        app,
        ["perf", str(tmp_path), "--profile-imports", "json", "--top", "2", "--json"],
    )
    assert res.exit_code == 0 and len(json.loads(res.stdout)["top_imports"]) == 2
    res = runner.invoke(
        app,
        ["perf", str(tmp_path), "--profile-imports", "missing_sample_module", "--json"],
    )
    assert (
        res.exit_code == 2
        and "missing_sample_module" in json.loads(res.stdout)["error"]
    )


def test_cli_records_baseline_and_renders_failure(
    tmp_path: Path, app: typer.Typer
) -> None:
    pkg = tmp_path / "package.json"
    options = {
        "name": "fast",
        "command": [sys.executable, "-c", "pass"],
        "runs": 1,
        "warmup": 0,
    }
    package = {"hypragent": {"perf": {"benchmarks": [options]}}}
    _write(pkg, json.dumps(package))
    result = CliRunner().invoke(
        app, ["perf", str(tmp_path), "--record-baseline", "--json"]
    )
    data = json.loads(result.stdout)
    assert result.exit_code == 0 and data["ok"]
    baseline = json.loads((tmp_path / ".hypragent/perf-baseline.json").read_text())
    assert baseline["benchmarks"]["fast"] == data["benchmarks"][0]["median_ms"]
    options["command"] = [sys.executable, "-c", "raise SystemExit(7)"]
    _write(pkg, json.dumps(package))
    result = CliRunner().invoke(app, ["perf", str(tmp_path)])
    assert result.exit_code == 1 and "perf:benchmark-command" in result.stderr
    result = CliRunner().invoke(app, ["tests", str(tmp_path / "missing"), "--json"])
    assert result.exit_code == 2 and not json.loads(result.stdout)["ok"]
