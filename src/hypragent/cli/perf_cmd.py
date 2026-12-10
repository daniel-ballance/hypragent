"""Lazy command registration for Stage 1 test signal and Stage 4 performance."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.markup import escape

from hypragent.cli.common import (
    console,
    emit_check_report,
    emit_json,
    err_console,
    fail,
    require_existing_dir,
)


def tests_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    durations: Annotated[
        bool, typer.Option("--durations", help="Measure configured pytest durations.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Audit tests for sleep-based synchronization and source scraping."""
    from hypragent.config import load_config
    from hypragent.tests_audit import check_tests

    root = require_existing_dir(path, as_json=as_json)
    try:
        report = check_tests(root, load_config(root), check_durations=durations)
    except (OSError, ValueError) as exc:
        fail(str(exc), as_json=as_json)
    emit_check_report(report, as_json=as_json)


def perf_cmd(
    path: Annotated[Path, typer.Argument(help="Target project directory.")] = Path("."),
    record_baseline: Annotated[
        bool, typer.Option("--record-baseline", help="Record benchmark medians.")
    ] = False,
    profile_imports: Annotated[
        str | None,
        typer.Option(
            "--profile-imports", metavar="MODULE", help="Profile a cold import."
        ),
    ] = None,
    top: Annotated[
        int, typer.Option("--top", min=1, help="Number of import timings to show.")
    ] = 15,
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Check import, bundle and benchmark budgets or profile a module's imports."""
    from hypragent.config import load_config
    from hypragent.perf import check_perf, profile_python_imports

    root = require_existing_dir(path, as_json=as_json)
    try:
        if profile_imports is not None:
            if record_baseline:
                fail("Choose --profile-imports or --record-baseline.", as_json=as_json)
            entries = profile_python_imports(root, profile_imports, top_n=top)
            if as_json:
                emit_json(
                    {
                        "module": profile_imports,
                        "top_imports": [e.model_dump() for e in entries],
                    }
                )
            else:
                console.print("Cumulative ms   Self ms   Module")
                for entry in entries:
                    console.print(
                        f"{entry.cumulative_ms:13.3f} {entry.self_ms:9.3f}   "
                        f"{escape(entry.module)}"
                    )
            return
        report = check_perf(root, load_config(root), record_baseline=record_baseline)
    except (OSError, ValueError) as exc:
        fail(str(exc), as_json=as_json)

    if not as_json:
        output = console if report.ok else err_console
        if report.bundle is not None:
            b = report.bundle
            output.print(
                f"{escape(b.dist_dir)} ({b.file_count} assets): "
                f"{b.raw_kb:g} KB raw, {b.gzip_kb:g} KB gzip"
            )
        for bench in report.benchmarks:
            delta = f" ({bench.delta_ms:+g} ms)" if bench.delta_ms is not None else ""
            output.print(f"{escape(bench.name)}: {bench.median_ms:g} ms median{delta}")
    emit_check_report(report, as_json=as_json)


def register_perf_and_tests_commands(app: typer.Typer) -> None:
    """Attach the tests and perf commands to a Typer app."""
    app.command("tests")(tests_cmd)
    app.command("perf")(perf_cmd)
