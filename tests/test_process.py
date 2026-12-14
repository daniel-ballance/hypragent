"""Exercise real process and artifact lifetimes under unattended execution."""

import json
import os
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from hypragent.config import (
    GateConfig,
    HypragentConfig,
    LiveConfig,
    LiveSmokeTarget,
    PerfBenchmark,
    PerfConfig,
)
from hypragent.gate import run_pipeline_gate
from hypragent.live import run_live_validation
from hypragent.perf import check_perf

_HANG = "import threading; threading.Event().wait(20)"


@pytest.mark.skipif(os.name != "posix", reason="POSIX session cleanup")
@pytest.mark.parametrize("wait_for_child", [True, False])
def test_descendant_cannot_hold_pipe_or_socket_after_gate(
    tmp_path: Path, wait_for_child: bool
) -> None:
    child = (
        "import socket; s=socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(); "
        "print(s.getsockname()[1], flush=True); " + _HANG
    )
    code = (
        "import subprocess,sys; "
        f"p=subprocess.Popen([sys.executable,'-c',{child!r}], stdout=subprocess.PIPE); "
        "print(p.stdout.readline().decode(),flush=True); "
    )
    if wait_for_child:
        code += "p.wait()"
    cfg = HypragentConfig(
        gate=GateConfig(
            timeout_seconds=1, commands={"hang": [sys.executable, "-c", code]}
        )
    )
    result = run_pipeline_gate(tmp_path, cfg)
    step = result.steps[0]
    assert result.ok is not wait_for_child
    if wait_for_child:
        assert step.diagnostics[0].rule == "gate:timeout"
    port = int(step.output.splitlines()[0])
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), 1):
        pass


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_verbose_step_fails_closed_and_collect_all_continues(
    tmp_path: Path, stream: str
) -> None:
    code = f"import sys; sys.{stream}.write('a'*2_000_000)"
    config = HypragentConfig(
        gate=GateConfig(
            max_output_bytes=8192,
            commands={
                "flood": [sys.executable, "-c", code],
                "next": [sys.executable, "-V"],
            },
        )
    )
    result = run_pipeline_gate(tmp_path, config, fail_fast=False)
    failed, success = result.steps
    assert not result.ok and not failed.ok and success.ok
    assert failed.diagnostics[0].rule == "gate:output-limit"
    assert failed.output.startswith("a" * 8192)
    assert len(failed.output) < 8500


def test_perf_deadline_fails_without_waiting_for_repetitions(tmp_path: Path) -> None:
    bench = PerfBenchmark(
        name="hang", command=[sys.executable, "-c", _HANG], timeout_seconds=1
    )
    report = check_perf(tmp_path, HypragentConfig(perf=PerfConfig(benchmarks=[bench])))
    assert not report.ok and "timed out after 1s" in report.diagnostics[0].message


def test_oversize_live_output_cannot_pass_a_prefix_check(tmp_path: Path) -> None:
    target = LiveSmokeTarget(
        name="huge",
        command=[sys.executable, "-c", "print('ok'+'x'*5_000_000)"],
        expect_stdout="ok",
    )
    config = HypragentConfig(live=LiveConfig(targets=[target]))
    report = run_live_validation(tmp_path, config)
    assert not report.ok and "exceeded" in report.targets[0].detail
    assert (tmp_path / report.artifacts[0]).stat().st_size < 4_200_000


def test_concurrent_saved_reports_reference_their_own_logs(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.hypragent.live.targets]]\nname="probe"\n'
        "command="
        + json.dumps([sys.executable, "-c", "import os; print(os.environ['TRIAL'])"])
        + "\n"
    )

    def run(marker: str) -> Path:
        path = tmp_path / f"{marker}.json"
        subprocess.run(
            [
                "hypragent",
                "gate",
                str(tmp_path),
                "--from-stage",
                "3",
                "--through",
                "3",
                "--report",
                str(path),
                "--compact",
            ],
            env={**os.environ, "TRIAL": marker},
            check=True,
            capture_output=True,
            timeout=10,
        )
        return path

    markers = ["first", "second"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(run, markers))
    dirs = set()
    for path in reports:
        evidence = json.loads(path.read_text())["steps"][0]["evidence"]
        log, report = (tmp_path / name for name in evidence["artifacts"])
        assert log.parent == report.parent
        assert json.loads(report.read_text())["targets"] == evidence["targets"]
        assert f"\n{path.stem}\n" in log.read_text()
        dirs.add(log.parent)
    assert len(dirs) == 2
    latest = json.loads((tmp_path / ".hypragent/live/report.json").read_text())
    assert (tmp_path / latest["artifacts"][0]).parent in dirs
