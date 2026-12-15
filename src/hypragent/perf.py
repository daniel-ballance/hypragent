"""Stage 4 cold-import, distribution bundle and offline benchmark budgets."""

from __future__ import annotations

import gzip
import os
import re
import shlex
import statistics
import subprocess
import sys
import time
from operator import attrgetter
from pathlib import Path

from pydantic import BaseModel, Field

from hypragent.config import (
    HypragentConfig,
    ImportBudgetRule,
    PerfBenchmark,
    PerfConfig,
    has_typescript_stack,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import (
    atomic_write_text,
    clean_subprocess_env,
    format_json,
    read_json_object,
)
from hypragent.process import run_bytes, run_text

NO_BUDGETS_SUMMARY = "No performance budgets configured under [tool.hypragent.perf]."


class ImportTimingEntry(BaseModel):
    module: str
    self_ms: float
    cumulative_ms: float


class ImportBudgetOutcome(BaseModel):
    name: str
    ok: bool
    target: str
    eager_modules: list[str]
    top_imports: list[ImportTimingEntry] = Field(default_factory=list)


class BundleMetric(BaseModel):
    dist_dir: str
    file_count: int
    raw_kb: float
    gzip_kb: float


class BenchmarkOutcome(BaseModel):
    name: str
    command: str
    median_ms: float
    baseline_ms: float | None = None
    delta_ms: float | None = None
    delta_pct: float | None = None
    ok: bool = True


class PerfBaseline(BaseModel):
    benchmarks: dict[str, float] = Field(default_factory=dict)


class PerfReport(CheckReport):
    check: str = "perf"
    stage: int = 4
    import_budgets: list[ImportBudgetOutcome] = Field(default_factory=list)
    bundle: BundleMetric | None = None
    benchmarks: list[BenchmarkOutcome] = Field(default_factory=list)


_IMPORT_TIME = re.compile(r"^import time:\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\S+)$", re.M)
_MODULE_MARKER = "\n---hypragent sys.modules---\n"
_IMPORT = "import importlib, sys\nimportlib.import_module(sys.argv[1])"
_CLI = """\
import importlib, sys
module, attr = sys.argv[1].split(":", 1)
command = getattr(importlib.import_module(module), attr)
try:
    result = command(sys.argv[2:], standalone_mode=False)
except SystemExit as exc:
    if exc.code:
        raise
else:
    if isinstance(result, int) and result:
        raise SystemExit(result)
"""


def _import_probe(
    root: Path, script: str, args: list[str], timeout: int = 30
) -> subprocess.CompletedProcess[str]:
    local = root / ".venv" / "bin" / "python"
    python = (
        str(local) if local.is_file() and os.access(local, os.X_OK) else sys.executable
    )
    env = clean_subprocess_env()
    src = root / "src"
    if src.is_dir():
        paths = [str(src)]
        if env.get("PYTHONPATH", ""):
            paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(paths)
    return run_text(
        [python, "-X", "importtime", "-c", script, *args],
        cwd=root,
        env=env,
        timeout=timeout,
    )


def _top_imports(stderr: str, top_n: int) -> list[ImportTimingEntry]:
    entries = [
        ImportTimingEntry(
            module=m[3], self_ms=int(m[1]) / 1000, cumulative_ms=int(m[2]) / 1000
        )
        for m in _IMPORT_TIME.finditer(stderr)
    ]
    return sorted(entries, key=attrgetter("cumulative_ms"), reverse=True)[:top_n]


def _probe_error(run: subprocess.CompletedProcess[str]) -> str:
    error = "\n".join(
        line for line in run.stderr.splitlines() if not line.startswith("import time:")
    )
    return error.strip() or f"Import probe exited with code {run.returncode}."


def profile_python_imports(
    project_root: Path, module_name: str, *, top_n: int = 15
) -> list[ImportTimingEntry]:
    """Measure cold imports in the target interpreter, sorted by cumulative time."""
    if top_n < 1:
        raise ValueError("top_n must be at least 1.")
    run = _import_probe(resolve_project_root(project_root), _IMPORT, [module_name])
    if run.returncode:
        raise ValueError(_probe_error(run))
    return _top_imports(run.stderr, top_n)


def _check_import(root: Path, rule: ImportBudgetRule, report: PerfReport) -> None:
    if rule.cli_callable is not None and rule.cli_callable.strip():
        target, script, args = rule.cli_callable.strip(), _CLI, rule.cli_args
    else:
        target, script, args = (rule.import_module or "").strip(), _IMPORT, []
    # Snapshot from the process being profiled, without importing a reporting library.
    script += f"\nprint({_MODULE_MARKER!r} + '\\n'.join(sys.modules))"
    outcome = ImportBudgetOutcome(
        name=rule.name, target=target, ok=True, eager_modules=[]
    )
    report.import_budgets.append(outcome)
    try:
        run = _import_probe(root, script, [target, *args], rule.timeout_seconds)
    except (OSError, ValueError) as exc:
        error = str(exc)
    else:
        _, marker, modules = run.stdout.rpartition(_MODULE_MARKER)
        if run.returncode:
            error = _probe_error(run)
        elif not marker:
            error = "Import probe exited before reporting loaded modules."
        else:
            prefixes = tuple(f"{mod}." for mod in rule.forbid)
            outcome.eager_modules = sorted(
                m
                for m in modules.splitlines()
                if m in rule.forbid or m.startswith(prefixes)
            )
            if not outcome.eager_modules:
                return
            error = f"Eagerly loaded {', '.join(outcome.eager_modules)}."
        outcome.top_imports = _top_imports(run.stderr, 15)

    outcome.ok = False
    timings = ", ".join(
        f"{t.module} ({t.cumulative_ms:g} ms)" for t in outcome.top_imports
    )
    report.diagnostics.append(
        Diagnostic(
            rule="perf:eager-import",
            message=f"Import budget {rule.name!r} for {target!r}: {error}",
            hint=f"Top cumulative imports: {timings}" if timings else None,
        )
    )


def _check_bundle(root: Path, config: HypragentConfig, report: PerfReport) -> None:
    dist = Path(config.web_dir) / "dist"
    count = raw = compressed = 0
    for path in (root / dist).rglob("*"):
        if path.suffix in {".js", ".mjs", ".cjs", ".css"} and path.is_file():
            content = path.read_bytes()
            count += 1
            raw += len(content)
            compressed += len(gzip.compress(content, mtime=0))
    metric = BundleMetric(
        dist_dir=dist.as_posix(),
        file_count=count,
        raw_kb=raw / 1024,
        gzip_kb=compressed / 1024,
    )
    report.bundle = metric
    if count == 0:
        report.diagnostics.append(
            Diagnostic(
                rule="perf:bundle-missing",
                path=metric.dist_dir,
                message="Build the distribution to measure its JS and CSS assets.",
            )
        )
        return
    for rule, size, ceiling in (
        ("perf:bundle-size", metric.raw_kb, config.perf.max_bundle_kb),
        ("perf:bundle-gzip-size", metric.gzip_kb, config.perf.max_bundle_gzip_kb),
    ):
        if ceiling is not None and size > ceiling:
            report.diagnostics.append(
                Diagnostic(
                    rule=rule,
                    path=metric.dist_dir,
                    message=f"Bundle measures {size:g} KB (limit {ceiling:g} KB).",
                )
            )


def _measure(root: Path, bench: PerfBenchmark) -> float:
    samples: list[float] = []
    env = clean_subprocess_env()
    for i in range(bench.warmup + bench.runs):
        start = time.perf_counter()
        run = run_bytes(
            bench.command,
            cwd=root / bench.cwd,
            env=env,
            timeout=bench.timeout_seconds,
        )
        elapsed_ms = (time.perf_counter() - start) * 1000
        if run.returncode:
            output = (run.stderr or run.stdout).decode(errors="replace").strip()
            raise ValueError(f"Exited with code {run.returncode}. {output}".rstrip())
        if i >= bench.warmup:
            samples.append(elapsed_ms)
    return statistics.median(samples)


def _check_benchmark(
    root: Path,
    bench: PerfBenchmark,
    config: PerfConfig,
    baseline: PerfBaseline,
    report: PerfReport,
) -> None:
    command = shlex.join(bench.command)
    try:
        median = _measure(root, bench)
    except (OSError, ValueError) as exc:
        report.diagnostics.append(
            Diagnostic(
                rule="perf:benchmark-command",
                message=f"Benchmark {bench.name!r} ({command}): {exc}",
            )
        )
        return
    previous = baseline.benchmarks.get(bench.name)
    outcome = BenchmarkOutcome(
        name=bench.name,
        command=command,
        median_ms=median,
        baseline_ms=previous,
    )
    report.benchmarks.append(outcome)
    if bench.max_ms is not None and median > bench.max_ms:
        outcome.ok = False
        report.diagnostics.append(
            Diagnostic(
                rule="perf:benchmark-cap",
                message=f"{bench.name} took {median:g} ms (limit {bench.max_ms:g} ms).",
            )
        )
    if previous is None:
        return
    delta = median - previous
    pct = delta * 100 / previous if previous > 0 else None
    outcome.delta_ms = delta
    outcome.delta_pct = pct
    if (
        pct is not None
        and pct >= config.max_regression_pct
        and delta >= config.min_regression_ms
    ):
        outcome.ok = False
        report.diagnostics.append(
            Diagnostic(
                rule="perf:benchmark-regression",
                message=(
                    f"{bench.name} slowed by {delta:g} ms ({pct:g}%) "
                    f"from {previous:g} ms."
                ),
            )
        )


def has_bundle_budget(config: HypragentConfig) -> bool:
    """Check whether the selected stack has a JS/CSS budget to measure."""
    return has_typescript_stack(config.stacks) and (
        config.perf.max_bundle_kb is not None
        or config.perf.max_bundle_gzip_kb is not None
    )


def check_perf(
    project_root: Path, config: HypragentConfig, *, record_baseline: bool = False
) -> PerfReport:
    """Check configured performance budgets and optionally save benchmark medians."""
    root = resolve_project_root(project_root)
    perf = config.perf
    bundle = has_bundle_budget(config)
    report = PerfReport(ok=True)
    if not (perf.import_budgets or perf.benchmarks or bundle):
        report.skipped = True
        report.summary = NO_BUDGETS_SUMMARY
        return report

    for rule in perf.import_budgets:
        _check_import(root, rule, report)
    if bundle:
        _check_bundle(root, config, report)

    path = root / perf.baseline_file
    baseline = PerfBaseline()
    if perf.benchmarks and not record_baseline and path.exists():
        baseline = PerfBaseline.model_validate(read_json_object(path))
    for bench in perf.benchmarks:
        _check_benchmark(root, bench, perf, baseline, report)
    report.summary = (
        f"Checked {len(perf.import_budgets)} import budget(s), "
        f"{int(bundle)} bundle(s) and {len(perf.benchmarks)} benchmark(s)."
    )
    if (
        record_baseline
        and perf.benchmarks
        and len(report.benchmarks) == len(perf.benchmarks)
        and all(b.ok for b in report.benchmarks)
    ):
        measured = PerfBaseline(
            benchmarks={b.name: b.median_ms for b in report.benchmarks}
        )
        atomic_write_text(path, format_json(measured.model_dump()))
        report.summary += f" Recorded {perf.baseline_file}."
    report.ok = not report.diagnostics
    return report
