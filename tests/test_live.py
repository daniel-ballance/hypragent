"""Behavioral tests for Stage 3 live validation (`hypragent live`)."""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import tomlkit
import typer
from typer.testing import CliRunner

from hypragent.cli.live_cmd import register_live_command
from hypragent.config import HypragentConfig, LiveConfig, LiveSmokeTarget
from hypragent.live import (
    DEFAULT_TIER2_GAP,
    NO_TARGETS_SUMMARY,
    LiveReport,
    run_live_validation,
)

runner = CliRunner()
local_app = typer.Typer(add_completion=False)


@local_app.callback()
def _root() -> None:
    pass


register_live_command(local_app)

_SERVER = """\
import http.server, os, pathlib, sys

pathlib.Path(sys.argv[2], "server.pid").write_text(str(os.getpid()))


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = os.environ.get("LIVE_PREFIX", "live-ok ").encode() + self.path.encode()
        if self.path == "/huge":
            body = b"a" * 1_000_000 + b"forbidden"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        import json as _json

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        payload = _json.loads(raw.decode("utf-8"))
        if "entries" in payload:
            status, resp = 200, {"count": len(payload["entries"])}
        else:
            status, resp = 422, {"error": "missing entries"}
        body = _json.dumps(resp).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


print("server starting", flush=True)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""
_HANG = "import threading; threading.Event().wait()"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text("[tool.hypragent]\n", encoding="utf-8")
    return tmp_path


def _py(code: str, *args: str) -> list[str]:
    return [sys.executable, "-c", code, *args]


def _live_config(*targets: LiveSmokeTarget) -> HypragentConfig:
    return HypragentConfig(live=LiveConfig(targets=list(targets)))


def _api_target(**overrides: object) -> LiveSmokeTarget:
    fields: dict[str, object] = {
        "name": "api",
        "kind": "api",
        "command": _py(_SERVER, "{port}", "{artifacts_dir}"),
        "ready_url": "http://127.0.0.1:{port}/health?probe=1",
        "timeout_seconds": 20,
    }
    return LiveSmokeTarget.model_validate({**fields, **overrides})


def _run_dir(project: Path, report: LiveReport) -> Path:
    directory = (project / report.artifacts[-1]).parent
    assert directory.name.startswith("run-")
    return directory


def _assert_server_stopped(project: Path, report: LiveReport) -> None:
    """The run-owned server process is reaped and its ephemeral port is closed."""
    pid = int((_run_dir(project, report) / "server.pid").read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    port = int(shlex.split(report.targets[0].command)[-2])
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), 1):
        pass


def _write_config(project: Path, section: dict[str, object]) -> None:
    (project / "pyproject.toml").write_text(
        tomlkit.dumps({"tool": {"hypragent": section}}), encoding="utf-8"
    )


def test_zero_targets_is_an_honest_ok_skip_without_artifacts(project: Path) -> None:
    report = run_live_validation(project, HypragentConfig())
    assert report.ok
    assert (report.check, report.stage) == ("live", 3)
    assert report.summary == NO_TARGETS_SUMMARY
    assert report.targets == []
    assert report.artifacts == []
    assert not (project / ".hypragent").exists()


def test_cli_target_passes_and_writes_log_and_report_artifacts(project: Path) -> None:
    code = (
        "import pathlib, sys; "
        "pathlib.Path(sys.argv[1], 'evidence.txt').write_text('seen'); "
        "print('hello live'); print('warned', file=sys.stderr)"
    )
    target = LiveSmokeTarget(
        name="hello",
        kind="cli",
        command=_py(code, "{artifacts_dir}"),
        expect_stdout="hello live",
        tier="tier1",
    )
    report = run_live_validation(project, _live_config(target))

    assert report.ok
    assert report.diagnostics == []
    outcome = report.targets[0]
    assert (outcome.name, outcome.kind, outcome.tier) == ("hello", "cli", "tier1")
    assert outcome.ok
    assert outcome.duration_ms >= 0
    assert outcome.status_code is None
    assert outcome.detail == ""
    assert "{artifacts_dir}" not in outcome.command
    assert outcome.uncovered_layers == []
    assert report.uncovered_layers == []

    artifacts = _run_dir(project, report)
    assert (artifacts / "evidence.txt").read_text(encoding="utf-8") == "seen"
    assert artifacts.parent == project / ".hypragent/live"
    assert (
        outcome.artifact_path
        == (artifacts.relative_to(project) / "hello.log").as_posix()
    )
    log = (artifacts / "hello.log").read_text(encoding="utf-8")
    assert "hello live" in log
    assert "warned" in log
    assert "exit code: 0" in log
    assert [project / path for path in report.artifacts] == [
        artifacts / "hello.log",
        artifacts / "report.json",
    ]
    on_disk = json.loads((artifacts / "report.json").read_text(encoding="utf-8"))
    assert on_disk == report.model_dump()
    assert report.summary == "1/1 live targets passed; 0 uncovered layer(s) recorded."


def test_command_failures_report_exit_code_stdout_mismatch_and_spawn_errors(
    project: Path,
) -> None:
    config = _live_config(
        LiveSmokeTarget(
            name="exit-3",
            command=_py("import sys; print('boom', file=sys.stderr); sys.exit(3)"),
        ),
        LiveSmokeTarget(
            name="wrong-output",
            command=_py("print('actual')"),
            expect_stdout="expected",
        ),
        LiveSmokeTarget(name="missing", command=["hypragent-no-such-binary-xyz"]),
        LiveSmokeTarget(name="bad-cwd", command=_py("pass"), cwd="no/such/dir"),
        LiveSmokeTarget(name="fine", command=_py("print('ok')")),
    )
    report = run_live_validation(project, config)

    assert not report.ok
    assert [o.ok for o in report.targets] == [False, False, False, False, True]
    assert [d.rule for d in report.diagnostics] == [
        "live:command-failed",
        "live:stdout-mismatch",
        "live:command-failed",
        "live:command-failed",
    ]
    assert "code 3" in report.targets[0].detail
    assert "'expected'" in report.targets[1].detail
    assert report.diagnostics[0].path == report.artifacts[0]
    assert report.diagnostics[0].severity == "error"
    artifacts = _run_dir(project, report)
    assert "boom" in (artifacts / "exit-3.log").read_text(encoding="utf-8")
    assert "actual" in (artifacts / "wrong-output.log").read_text(encoding="utf-8")
    assert (artifacts / "missing.log").is_file()
    assert report.summary is not None
    assert report.summary.startswith("1/5 live targets passed")
    assert json.loads((artifacts / "report.json").read_text(encoding="utf-8"))[
        "ok"
    ] is (False)


def test_command_timeout_fails_without_hanging(project: Path) -> None:
    target = LiveSmokeTarget(name="hang", command=_py(_HANG), timeout_seconds=1)
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:command-failed"
    assert "timed out after 1s" in report.targets[0].detail


def test_target_filter_selects_one_and_unknown_target_raises(project: Path) -> None:
    config = _live_config(
        LiveSmokeTarget(name="one", command=_py("print(1)")),
        LiveSmokeTarget(name="two", command=_py("print(2)")),
    )
    report = run_live_validation(project, config, target_filter="two")
    assert [o.name for o in report.targets] == ["two"]
    assert not list(project.rglob("one.log"))

    with pytest.raises(ValueError, match="Unknown live target: 'nope'"):
        run_live_validation(project, config, target_filter="nope")
    with pytest.raises(ValueError, match="Unknown live target: 'nope'"):
        run_live_validation(project, HypragentConfig(), target_filter="nope")


def test_log_artifacts_stay_inside_artifacts_dir_and_never_collide(
    project: Path,
) -> None:
    config = HypragentConfig(
        live=LiveConfig(
            artifacts_dir="out/live",
            targets=[
                LiveSmokeTarget(name="../../escape me", command=_py("print('a')")),
                LiveSmokeTarget(name="dup", command=_py("print('first')")),
                LiveSmokeTarget(name="dup", command=_py("print('second')")),
                LiveSmokeTarget(name="dup-2", command=_py("print('third')")),
                LiveSmokeTarget(name="DUP!", command=_py("print('fourth')")),
            ],
        )
    )
    report = run_live_validation(project, config)
    directory = _run_dir(project, report)
    assert directory.parent == project / "out/live"
    assert [
        (project / path).relative_to(directory).as_posix()
        for path in report.artifacts[:-1]
    ] == [
        "escape-me.log",
        "dup.log",
        "dup-2.log",
        "dup-2-2.log",
        "DUP-3.log",
    ]
    assert "first" in (directory / "dup.log").read_text(encoding="utf-8")
    assert "second" in (directory / "dup-2.log").read_text(encoding="utf-8")
    assert sorted(p.name for p in directory.iterdir()) == [
        "DUP-3.log",
        "dup-2-2.log",
        "dup-2.log",
        "dup.log",
        "escape-me.log",
        "report.json",
    ]
    focused = run_live_validation(project, config, target_filter="dup-2")
    focused_dir = _run_dir(project, focused)
    assert focused_dir != directory
    assert project / focused.artifacts[0] == focused_dir / "dup-2-2.log"
    assert "third" in (focused_dir / "dup-2-2.log").read_text()
    assert "second" in (directory / "dup-2.log").read_text()


def test_uncovered_layers_are_reported_and_deduplicated(project: Path) -> None:
    gap = "Playwright WebKit only; real iOS keyboard not verified."
    config = _live_config(
        LiveSmokeTarget(name="a", command=_py("pass")),
        LiveSmokeTarget(name="b", command=_py("pass")),
        LiveSmokeTarget(name="c", command=_py("pass"), uncovered_layers=[gap]),
        LiveSmokeTarget(name="d", command=_py("pass"), tier="tier1"),
    )
    report = run_live_validation(project, config)
    assert report.ok
    assert [o.uncovered_layers for o in report.targets] == [
        [DEFAULT_TIER2_GAP],
        [DEFAULT_TIER2_GAP],
        [gap],
        [],
    ]
    assert report.uncovered_layers == [DEFAULT_TIER2_GAP, gap]
    assert report.summary == "4/4 live targets passed; 2 uncovered layer(s) recorded."


def test_api_target_polls_real_loopback_server_and_cleans_up(project: Path) -> None:
    report = run_live_validation(
        project, _live_config(_api_target(expect_stdout="live-ok"))
    )

    assert report.ok, report.diagnostics
    outcome = report.targets[0]
    assert outcome.status_code == 200
    assert outcome.kind == "api"
    assert "{port}" not in outcome.command
    assert outcome.uncovered_layers == [DEFAULT_TIER2_GAP]
    assert report.uncovered_layers == [DEFAULT_TIER2_GAP]

    artifacts = _run_dir(project, report)
    log = (artifacts / "api.log").read_text(encoding="utf-8")
    port = shlex.split(outcome.command)[-2]
    assert f"GET http://127.0.0.1:{port}/health?probe=1 -> 200" in log
    assert "live-ok /health?probe=1" in log
    assert "server starting" in log
    on_disk = json.loads((artifacts / "report.json").read_text(encoding="utf-8"))
    assert on_disk == report.model_dump()
    assert json.loads((project / ".hypragent/live/report.json").read_text()) == on_disk
    _assert_server_stopped(project, report)


def test_api_target_supports_post_with_json_payload_and_error_status(
    project: Path,
) -> None:
    ok_target = _api_target(
        name="post-ok",
        ready_url="http://127.0.0.1:{port}/summarize",
        method="POST",
        request_json={"entries": []},
        expect_status=200,
        expect_stdout='"count": 0',
    )
    ok_report = run_live_validation(project, _live_config(ok_target))
    assert ok_report.ok, ok_report.diagnostics
    assert ok_report.targets[0].status_code == 200
    ok_log = (_run_dir(project, ok_report) / "post-ok.log").read_text(encoding="utf-8")
    assert "POST http://127.0.0.1:" in ok_log
    assert "-> 200" in ok_log
    _assert_server_stopped(project, ok_report)

    bad_target = _api_target(
        name="post-422",
        ready_url="http://127.0.0.1:{port}/summarize",
        method="POST",
        request_json={"bad": True},
        expect_status=422,
        expect_stdout="missing entries",
    )
    bad_report = run_live_validation(project, _live_config(bad_target))
    assert bad_report.ok, bad_report.diagnostics
    assert bad_report.targets[0].status_code == 422
    _assert_server_stopped(project, bad_report)


def test_api_status_and_body_mismatches_fail_and_still_stop_the_server(
    project: Path,
) -> None:
    report = run_live_validation(project, _live_config(_api_target(expect_status=204)))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:status-mismatch"
    assert report.targets[0].status_code == 200
    assert "Expected HTTP 204" in report.targets[0].detail
    _assert_server_stopped(project, report)

    report = run_live_validation(
        project, _live_config(_api_target(expect_stdout="not in body"))
    )
    assert not report.ok
    assert report.diagnostics[0].rule == "live:stdout-mismatch"
    _assert_server_stopped(project, report)


def test_server_that_exits_or_never_listens_fails_with_captured_log(
    project: Path,
) -> None:
    crashed = _api_target(
        name="crashed", command=_py("import sys; print('boom'); sys.exit(3)")
    )
    silent = _api_target(name="silent", command=_py(_HANG), timeout_seconds=1)
    bad_url = _api_target(name="bad-url", ready_url="ftp://127.0.0.1:{port}/")
    report = run_live_validation(project, _live_config(crashed, silent, bad_url))

    assert [o.ok for o in report.targets] == [False, False, False]
    assert [d.rule for d in report.diagnostics] == [
        "live:command-failed",
        "live:not-ready",
        "live:invalid-ready-url",
    ]
    assert "exited with code 3" in report.targets[0].detail
    assert "did not respond within 1s" in report.targets[1].detail
    assert all(o.status_code is None for o in report.targets)
    log = (_run_dir(project, report) / "crashed.log").read_text(encoding="utf-8")
    assert "boom" in log
    assert not (_run_dir(project, report) / "server.pid").exists()


def test_live_cli_reports_skip_pass_failure_and_unknown_target(project: Path) -> None:
    res = runner.invoke(local_app, ["live", str(project), "--json"])
    assert res.exit_code == 0, res.output
    skipped = json.loads(res.stdout)
    assert skipped["ok"] is True
    assert skipped["summary"] == NO_TARGETS_SUMMARY

    _write_config(
        project,
        {
            "live": {
                "targets": [
                    {
                        "name": "hello",
                        "kind": "cli",
                        "command": _py("print('hello [live]')"),
                        "expect_stdout": "hello [live]",
                    },
                    {"name": "broken", "command": _py("raise SystemExit(4)")},
                ]
            }
        },
    )
    res = runner.invoke(local_app, ["live", str(project), "--target", "hello"])
    assert res.exit_code == 0, res.output
    assert "PASS hello (cli, tier2," in res.output
    assert f"Uncovered: {DEFAULT_TIER2_GAP}" in res.output
    assert (
        "Artifact: .hypragent/live/run-" in res.output and "/report.json" in res.output
    )
    assert "OK 1/1 live targets passed" in res.output

    res = runner.invoke(local_app, ["live", str(project)])
    assert res.exit_code == 1
    assert "FAIL broken (command, tier2," in res.output
    assert "log: .hypragent/live/run-" in res.output and "/broken.log" in res.output
    assert "FAILED 1/2 live targets passed" in res.output

    res = runner.invoke(local_app, ["live", str(project), "--json"])
    assert res.exit_code == 1
    failed = json.loads(res.stdout)
    assert failed["ok"] is False
    assert [d["rule"] for d in failed["diagnostics"]] == ["live:command-failed"]

    res = runner.invoke(local_app, ["live", str(project), "--target", "nope"])
    assert res.exit_code == 2
    assert "Unknown live target: 'nope'" in res.output
    res = runner.invoke(local_app, ["live", str(project), "--target", "nope", "--json"])
    assert res.exit_code == 2
    assert json.loads(res.stdout) == {
        "ok": False,
        "error": "Unknown live target: 'nope'",
    }

    res = runner.invoke(local_app, ["live", str(project / "missing")])
    assert res.exit_code == 2


def test_live_cli_resolves_project_root_from_a_subdirectory(project: Path) -> None:
    _write_config(
        project, {"live": {"targets": [{"name": "t", "command": _py("pass")}]}}
    )
    nested = project / "src" / "pkg"
    nested.mkdir(parents=True)
    res = runner.invoke(local_app, ["live", str(nested), "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["ok"] is True
    assert (project / json.loads(res.stdout)["artifacts"][0]).is_file()
    assert not (nested / ".hypragent").exists()


def test_command_module_keeps_heavy_imports_lazy() -> None:
    code = (
        "import json, sys, typer\n"
        "from hypragent.cli.live_cmd import register_live_command\n"
        "app = typer.Typer()\n"
        "register_live_command(app)\n"
        "try:\n"
        "    app(['--help'])\n"
        "except SystemExit:\n"
        "    pass\n"
        "print(json.dumps(sorted(sys.modules)), file=sys.stderr)\n"
    )
    proc = subprocess.run(_py(code), text=True, capture_output=True, check=True)
    loaded = set(json.loads(proc.stderr))
    forbidden = (
        "pydantic",
        "tomlkit",
        "hypragent.config",
        "hypragent.live",
        "hypragent.templates",
    )
    assert [mod for mod in forbidden if mod in loaded] == []


def test_expected_failure_with_isolated_environment(project: Path) -> None:
    first = LiveSmokeTarget(
        name="invalid",
        command=_py("import os, sys; sys.exit(os.environ['LIVE_TEST_ERROR'])"),
        env={"LIVE_TEST_ERROR": "bad\tinput"},
        expect_exit_code=1,
        expect_stdout_exact="",
        expect_stderr_exact="bad\tinput\n",
        forbid_stderr=["Traceback"],
    )
    second = LiveSmokeTarget(
        name="clean",
        command=_py("import os; print(os.getenv('LIVE_TEST_ERROR', 'clean'))"),
        expect_stdout_exact="clean\n",
        expect_stderr_exact="",
    )
    report = run_live_validation(project, _live_config(first, second))
    assert report.ok
    assert [target.exit_code for target in report.targets] == [1, 0]


@pytest.mark.parametrize(
    "expectations",
    [
        {"expect_stdout_exact": "a b\n"},
        {"expect_stdout_exact": "a\tb\n"},
        {"expect_stdout_exact": "a\tb"},
        {"expect_stderr_exact": "warning"},
        {"expect_stderr": "different"},
        {"forbid_stdout": ["a\tb"]},
        {"forbid_stdout": ["\r"]},
        {"forbid_stderr": ["warn"]},
        {"expect_exit_code": 2},
    ],
)
def test_reject_wrong_stream_or_status(
    project: Path, expectations: dict[str, object]
) -> None:
    target = LiveSmokeTarget.model_validate(
        dict(
            name="streams",
            command=_py(
                r"import sys; sys.stdout.buffer.write(b'a\tb\r\n'); "
                "print('warning', file=sys.stderr)"
            ),
            **expectations,
        )
    )
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.targets[0].exit_code == 0


def test_missing_binary_cannot_satisfy_negative_check(project: Path) -> None:
    target = LiveSmokeTarget(
        name="missing", command=["./missing"], expect_exit_code=127
    )
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.targets[0].exit_code is None


def test_http_exact_body_and_forbidden_text(project: Path) -> None:
    api = _api_target(
        env={"LIVE_PREFIX": "é "}, expect_stdout_exact="é /health?probe=1"
    )
    assert run_live_validation(project, _live_config(api)).ok
    api.forbid_stdout = ["probe"]
    assert not run_live_validation(project, _live_config(api)).ok


@pytest.mark.parametrize(
    "fields",
    [
        {"env": {"bad=key": "x"}},
        {"env": {"K": "x\x00"}},
        {"expect_exit_code": True},
        {"expect_exit_code": -1},
        {"expect_exit_code": 256},
        {"expect_stderr": "x", "expect_stderr_exact": ""},
        {"expect_stdout": "x", "expect_stdout_exact": "y"},
        {"forbid_stdout": [""]},
        {"expect_json_contains": {"ok": True}, "expect_stdout": "ok"},
        {"expect_json_contains": {"ok": True}, "expect_stdout_exact": ""},
        {"expect_json_contains": {}},
        {"expect_json_contains": {"values": [float("nan")]}},
    ],
)
def test_invalid_expectations(fields: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        LiveSmokeTarget.model_validate(dict(name="bad", command=["false"], **fields))


def test_no_false_success_on_truncated_response(project: Path) -> None:
    target = _api_target(
        ready_url="http://127.0.0.1:{port}/huge", forbid_stdout=["forbidden"]
    )
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:body-too-large"


def test_server_rejects_command_only_expectations() -> None:
    with pytest.raises(ValueError):
        _api_target(expect_exit_code=1)
    with pytest.raises(ValueError):
        _api_target(expect_stderr_exact="")


def test_json_response_is_checked_by_key_and_type(project: Path) -> None:
    target = _api_target(method="POST", request_json={"entries": []})
    target.expect_json_contains = {"count": 0}
    assert run_live_validation(project, _live_config(target)).ok
    target.expect_json_contains = {"count": False}
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:json-mismatch"
    assert "/count" in report.targets[0].detail
    _assert_server_stopped(project, report)
    huge = _api_target(
        ready_url="http://127.0.0.1:{port}/huge", expect_json_contains={"ok": True}
    )
    report = run_live_validation(project, _live_config(huge))
    assert report.diagnostics[0].rule == "live:body-too-large"


def test_cli_checks_one_json_document_on_expected_error(project: Path) -> None:
    payload = {"extra": 1, "ok": False, "items": [{"code": "é", "id": 7}, None]}
    target = {
        "name": "error",
        "command": _py(
            "import sys; print(sys.argv[1]); sys.exit(2)", json.dumps(payload)
        ),
        "expect_exit_code": 2,
        "expect_json_contains": {"items": [{"code": "é"}, None], "ok": False},
    }
    (project / "pyproject.toml").unlink()
    (project / "package.json").write_text(
        json.dumps({"hypragent": {"live": {"targets": [target]}}})
    )
    res = runner.invoke(local_app, ["live", str(project), "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["targets"][0]["ok"]


@pytest.mark.parametrize(
    ("body", "path"),
    [
        ('{"old":{"status":"ok"},"status":"failed"}', "/status"),
        ('{"old":{"status":"ok"}}', "/status"),
        ('{"status":"ok","a/b":[1]}', "/a~1b"),
        ('{"status":"ok","a/b":[true,2]}', "/a~1b/0"),
        ('{"status":"ok","a/b":[2,1]}', "/a~1b/0"),
        ('{"status":"ok","a/b":[1,2.00000000000000001]}', "/a~1b/1"),
    ],
)
def test_json_mismatch_identifies_first_difference(
    project: Path, body: str, path: str
) -> None:
    target = LiveSmokeTarget(
        name="health",
        command=_py("import sys; print(sys.argv[1])", body),
        expect_json_contains={"status": "ok", "a/b": [1, 2]},
    )
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:json-mismatch"
    assert path in report.targets[0].detail


@pytest.mark.parametrize(
    "body",
    [
        b'log\n{"ok":true}',
        b'{"ok":true} {}',
        b'{"ok":true,"ok":false}',
        b'{"ok":true,"items":[{"n":1,"n":2}]}',
        b'{"ok":true,"n":NaN}',
        b'{"ok":true,"n":Infinity}',
        b'{"ok":true,"n":"\xff"}',
    ],
)
def test_invalid_json_never_passes_a_matching_field(project: Path, body: bytes) -> None:
    target = LiveSmokeTarget(
        name="bad-json",
        command=_py(f"import sys; sys.stdout.buffer.write({body!r})"),
        expect_json_contains={"ok": True},
    )
    report = run_live_validation(project, _live_config(target))
    assert not report.ok
    assert report.diagnostics[0].rule == "live:invalid-json"
