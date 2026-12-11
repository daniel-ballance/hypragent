"""Behavioral tests for Stage 3 live validation and bundled agent skills."""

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

from hypragent.cli.live_skills_cmd import register_live_and_skills_commands
from hypragent.config import (
    HypragentConfig,
    LiveConfig,
    LiveSmokeTarget,
    SkillsConfig,
)
from hypragent.live import (
    DEFAULT_TIER2_GAP,
    NO_TARGETS_SUMMARY,
    LiveReport,
    run_live_validation,
)
from hypragent.skills import (
    check_skills,
    is_managed_skill,
    plan_skills_sync,
    sync_skills,
)
from hypragent.templates.skills import (
    BUNDLED_SKILLS,
    MANAGED_SKILL_MARKER,
    render_skill_markdown,
)

runner = CliRunner()
local_app = typer.Typer()
register_live_and_skills_commands(local_app)

_SERVER = """\
import http.server, os, pathlib, sys

pathlib.Path(sys.argv[2], "server.pid").write_text(str(os.getpid()))


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"live-ok " + self.path.encode()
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


def _assert_server_stopped(project: Path, report: LiveReport) -> None:
    """The run-owned server process is reaped and its ephemeral port is closed."""
    pid = int((project / ".hypragent/live/server.pid").read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    port = int(shlex.split(report.targets[0].command)[-2])
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), 1):
        pass


def _write_config(project: Path, section: dict[str, object]) -> None:
    (project / "pyproject.toml").write_text(
        tomlkit.dumps({"tool": {"hypragent": section}}), encoding="utf-8"
    )


# --- Stage 3 live validation -------------------------------------------------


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
    # Tier 1 with no declared gaps records none; nothing is invented.
    assert outcome.uncovered_layers == []
    assert report.uncovered_layers == []

    artifacts = project / ".hypragent" / "live"
    assert (artifacts / "evidence.txt").read_text(encoding="utf-8") == "seen"
    assert outcome.artifact_path == ".hypragent/live/hello.log"
    log = (artifacts / "hello.log").read_text(encoding="utf-8")
    assert "hello live" in log
    assert "warned" in log
    assert "exit code: 0" in log
    assert report.artifacts == [
        ".hypragent/live/hello.log",
        ".hypragent/live/report.json",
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
    assert report.diagnostics[0].path == ".hypragent/live/exit-3.log"
    assert report.diagnostics[0].severity == "error"
    artifacts = project / ".hypragent" / "live"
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
    assert not (project / ".hypragent/live/one.log").exists()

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
            ],
        )
    )
    report = run_live_validation(project, config)
    assert [o.artifact_path for o in report.targets] == [
        "out/live/escape-me.log",
        "out/live/dup.log",
        "out/live/dup-2.log",
    ]
    assert "first" in (project / "out/live/dup.log").read_text(encoding="utf-8")
    assert "second" in (project / "out/live/dup-2.log").read_text(encoding="utf-8")
    assert sorted(p.name for p in (project / "out" / "live").iterdir()) == [
        "dup-2.log",
        "dup.log",
        "escape-me.log",
        "report.json",
    ]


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

    artifacts = project / ".hypragent" / "live"
    log = (artifacts / "api.log").read_text(encoding="utf-8")
    port = shlex.split(outcome.command)[-2]
    assert f"GET http://127.0.0.1:{port}/health?probe=1 -> 200" in log
    assert "live-ok /health?probe=1" in log
    assert "server starting" in log
    on_disk = json.loads((artifacts / "report.json").read_text(encoding="utf-8"))
    assert on_disk == report.model_dump()
    assert ".hypragent/live/report.json" in report.artifacts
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
    ok_log = (project / ".hypragent/live/post-ok.log").read_text(encoding="utf-8")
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
    log = (project / ".hypragent/live/crashed.log").read_text(encoding="utf-8")
    assert "boom" in log
    # The invalid URL is rejected before any server process is spawned.
    assert not (project / ".hypragent/live/server.pid").exists()


# --- Bundled agent skills ----------------------------------------------------


def test_bundled_skills_have_frontmatter_marker_and_cover_config_defaults() -> None:
    assert set(HypragentConfig().skills.enabled) <= set(BUNDLED_SKILLS)
    assert set(BUNDLED_SKILLS) == {"live-qa", "formal-verify", "perf-profile"}
    for slug, skill in BUNDLED_SKILLS.items():
        rendered = render_skill_markdown(slug)
        lines = rendered.splitlines()
        assert skill.slug == slug
        assert lines[0] == "---"
        assert lines[1] == f"name: hypragent-{slug}" == f"name: {skill.name}"
        assert lines[2] == f"description: {skill.summary}"
        # A bare `: ` would turn the plain YAML scalar into a nested mapping.
        assert ": " not in skill.summary
        assert lines[3] == "---"
        assert lines[5] == MANAGED_SKILL_MARKER
        assert lines[7].startswith("# ")
        assert is_managed_skill(rendered)
        assert rendered.endswith(skill.content)
        assert rendered.endswith("\n")
        assert not rendered.endswith("\n\n")
    assert "pkill" in BUNDLED_SKILLS["live-qa"].content
    assert "Synced-To:" in BUNDLED_SKILLS["formal-verify"].content
    assert "hypragent perf" in BUNDLED_SKILLS["perf-profile"].content

    with pytest.raises(ValueError, match="Unknown bundled skill: 'nope'"):
        render_skill_markdown("nope")


def test_bundled_skills_pass_rumdl_with_default_rules(tmp_path: Path) -> None:
    for slug in BUNDLED_SKILLS:
        target = tmp_path / slug / "SKILL.md"
        target.parent.mkdir()
        target.write_text(render_skill_markdown(slug), encoding="utf-8")
    proc = subprocess.run(
        ["uv", "run", "rumdl", "check", "--isolated", str(tmp_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"{len(BUNDLED_SKILLS)} files" in proc.stdout


def test_skills_sync_creates_checks_and_is_idempotent(project: Path) -> None:
    config = HypragentConfig()
    assert len(check_skills(project, config)) == 3

    dry = sync_skills(project, config, dry_run=True)
    assert [p.status for p in dry] == ["create", "create", "create"]
    assert not (project / ".agents").exists()

    plans = sync_skills(project, config)
    assert [(p.slug, p.path, p.status) for p in plans] == [
        ("live-qa", ".agents/skills/live-qa/SKILL.md", "create"),
        ("formal-verify", ".agents/skills/formal-verify/SKILL.md", "create"),
        ("perf-profile", ".agents/skills/perf-profile/SKILL.md", "create"),
    ]
    for plan in plans:
        written = (project / plan.path).read_text(encoding="utf-8")
        assert written == render_skill_markdown(plan.slug) == plan.content
    assert check_skills(project, config) == []

    again = sync_skills(project, config)
    assert [p.status for p in again] == ["unchanged", "unchanged", "unchanged"]
    assert all(p.drift_reasons == [] for p in again)


def test_hand_edited_managed_skill_drifts_and_sync_restores_it(project: Path) -> None:
    config = HypragentConfig(skills=SkillsConfig(target_dir="tools/skills"))
    sync_skills(project, config)
    skill = project / "tools" / "skills" / "live-qa" / "SKILL.md"
    skill.write_text(
        skill.read_text(encoding="utf-8") + "\nLocal tweak.\n", encoding="utf-8"
    )

    assert check_skills(project, config) == [
        "tools/skills/live-qa/SKILL.md: skill content drifted from hypragent template"
    ]
    statuses = {p.slug: p.status for p in sync_skills(project, config)}
    assert statuses == {
        "live-qa": "update",
        "formal-verify": "unchanged",
        "perf-profile": "unchanged",
    }
    assert skill.read_text(encoding="utf-8") == render_skill_markdown("live-qa")
    assert check_skills(project, config) == []


def test_unmanaged_skill_conflicts_unless_forced(project: Path) -> None:
    config = HypragentConfig(skills=SkillsConfig(enabled=["live-qa"]))
    custom = project / ".agents" / "skills" / "live-qa" / "SKILL.md"
    custom.parent.mkdir(parents=True)
    custom.write_text("# My own live QA notes\n", encoding="utf-8")

    plans = sync_skills(project, config)
    assert [p.status for p in plans] == ["conflict"]
    assert "--force" in plans[0].drift_reasons[0]
    assert custom.read_text(encoding="utf-8") == "# My own live QA notes\n"
    assert len(check_skills(project, config)) == 1

    assert [p.status for p in plan_skills_sync(project, config, force=True)] == [
        "update"
    ]
    forced = sync_skills(project, config, force=True)
    assert [p.status for p in forced] == ["update"]
    assert custom.read_text(encoding="utf-8") == render_skill_markdown("live-qa")
    assert check_skills(project, config) == []


def test_disabling_a_skill_removes_only_the_stale_managed_copy(project: Path) -> None:
    sync_skills(project, HypragentConfig())
    skills_dir = project / ".agents" / "skills"
    custom = skills_dir / "house-rules" / "SKILL.md"
    custom.parent.mkdir()
    custom.write_text("# House rules\n", encoding="utf-8")
    # A user-authored skill squatting on a disabled bundled slug is left alone.
    perf = skills_dir / "perf-profile" / "SKILL.md"
    perf.write_text("# My perf notes\n", encoding="utf-8")
    keep = skills_dir / "formal-verify" / "notes.txt"
    keep.write_text("user file\n", encoding="utf-8")

    config = HypragentConfig(skills=SkillsConfig(enabled=[]))
    assert check_skills(project, config) == [
        ".agents/skills/formal-verify/SKILL.md: stale managed skill present but "
        "not enabled in `[tool.hypragent.skills]`",
        ".agents/skills/live-qa/SKILL.md: stale managed skill present but "
        "not enabled in `[tool.hypragent.skills]`",
    ]
    dry = sync_skills(project, config, dry_run=True)
    assert [(p.slug, p.status) for p in dry] == [
        ("formal-verify", "remove"),
        ("live-qa", "remove"),
    ]
    assert (skills_dir / "live-qa" / "SKILL.md").is_file()

    sync_skills(project, config)
    assert not (skills_dir / "live-qa").exists()
    assert not (skills_dir / "formal-verify" / "SKILL.md").exists()
    assert keep.read_text(encoding="utf-8") == "user file\n"
    assert custom.read_text(encoding="utf-8") == "# House rules\n"
    assert perf.read_text(encoding="utf-8") == "# My perf notes\n"
    assert check_skills(project, config) == []
    assert sync_skills(project, config) == []


def test_unknown_enabled_skill_slug_is_rejected(project: Path) -> None:
    config = HypragentConfig(skills=SkillsConfig(enabled=["live-qa", "nope"]))
    with pytest.raises(ValueError, match="Unknown bundled skill"):
        plan_skills_sync(project, config)
    assert not (project / ".agents").exists()


# --- CLI -----------------------------------------------------------------------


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
    assert "Artifact: .hypragent/live/report.json" in res.output
    assert "OK 1/1 live targets passed" in res.output

    res = runner.invoke(local_app, ["live", str(project)])
    assert res.exit_code == 1
    assert "FAIL broken (command, tier2," in res.output
    assert "log: .hypragent/live/broken.log" in res.output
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
    assert (project / ".hypragent" / "live" / "t.log").is_file()
    assert not (nested / ".hypragent").exists()


def test_skills_cli_list_sync_check_and_conflict_flow(project: Path) -> None:
    res = runner.invoke(local_app, ["skills", "list", "--json"])
    assert res.exit_code == 0, res.output
    listed = json.loads(res.stdout)["skills"]
    assert [s["slug"] for s in listed] == ["live-qa", "formal-verify", "perf-profile"]
    assert all(s["name"] == f"hypragent-{s['slug']}" and s["summary"] for s in listed)
    res = runner.invoke(local_app, ["skills", "list"])
    assert res.exit_code == 0
    assert "live-qa (hypragent-live-qa):" in res.output

    res = runner.invoke(local_app, ["skills", "check", str(project)])
    assert res.exit_code == 1
    assert "DRIFT .agents/skills/live-qa/SKILL.md: file does not exist" in res.output

    res = runner.invoke(local_app, ["skills", "sync", str(project), "--dry-run"])
    assert res.exit_code == 0, res.output
    assert ".agents/skills/live-qa/SKILL.md: would_create" in res.output
    assert not (project / ".agents").exists()

    res = runner.invoke(local_app, ["skills", "sync", str(project), "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["dry_run"] is False
    assert [f["status"] for f in payload["files"]] == ["create", "create", "create"]
    res = runner.invoke(local_app, ["skills", "check", str(project)])
    assert res.exit_code == 0, res.output
    assert "in sync" in res.output

    skill = project / ".agents" / "skills" / "perf-profile" / "SKILL.md"
    skill.write_text("# Custom perf skill\n", encoding="utf-8")
    res = runner.invoke(local_app, ["skills", "check", str(project), "--json"])
    assert res.exit_code == 1
    checked = json.loads(res.stdout)
    assert checked["check"] == "skills"
    assert checked["ok"] is False
    assert [d["rule"] for d in checked["diagnostics"]] == ["skills:drift"]

    res = runner.invoke(local_app, ["skills", "sync", str(project)])
    assert res.exit_code == 1
    assert ".agents/skills/perf-profile/SKILL.md: conflict" in res.output
    assert "pass `--force` to replace" in res.output
    assert skill.read_text(encoding="utf-8") == "# Custom perf skill\n"

    res = runner.invoke(local_app, ["skills", "sync", str(project), "--force"])
    assert res.exit_code == 0, res.output
    assert ".agents/skills/perf-profile/SKILL.md: update" in res.output
    assert skill.read_text(encoding="utf-8") == render_skill_markdown("perf-profile")


def test_skills_cli_removes_disabled_skill_and_rejects_bad_config(
    project: Path,
) -> None:
    assert runner.invoke(local_app, ["skills", "sync", str(project)]).exit_code == 0
    _write_config(project, {"skills": {"enabled": ["live-qa"]}})
    res = runner.invoke(local_app, ["skills", "sync", str(project)])
    assert res.exit_code == 0, res.output
    assert ".agents/skills/formal-verify/SKILL.md: remove" in res.output
    assert sorted(p.name for p in (project / ".agents" / "skills").iterdir()) == [
        "live-qa"
    ]

    _write_config(project, {"skills": {"enabled": ["nope"]}})
    for command in ("sync", "check"):
        res = runner.invoke(local_app, ["skills", command, str(project)])
        assert res.exit_code == 2
        assert "Unknown bundled skill" in res.output
    res = runner.invoke(local_app, ["skills", "sync", str(project / "missing")])
    assert res.exit_code == 2


def test_command_module_keeps_heavy_imports_lazy() -> None:
    code = (
        "import json, sys, typer\n"
        "from hypragent.cli.live_skills_cmd import register_live_and_skills_commands\n"
        "app = typer.Typer()\n"
        "register_live_and_skills_commands(app)\n"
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
        "hypragent.skills",
        "hypragent.templates",
    )
    assert [mod for mod in forbidden if mod in loaded] == []
