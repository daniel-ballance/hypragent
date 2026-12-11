"""Behavioral tests for Stage 2 formal verification (`hypragent verify`)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from hypragent.cli.verify_cmd import register_verify_command
from hypragent.config import HypragentConfig, VerifyConfig, VerifyTarget
from hypragent.verify import check_verify, mark_verify_synced, parse_spec_headers

runner = CliRunner()


def _make_verify_app() -> typer.Typer:
    local = typer.Typer(add_completion=False)

    @local.callback()
    def _root() -> None:
        pass

    register_verify_command(local)
    return local


def _init_git_repo(repo: Path) -> None:
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _git_commit_all(repo: Path, msg: str) -> str:
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", msg], cwd=repo, check=True, capture_output=True
    )
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        text=True,
        capture_output=True,
        check=True,
    )
    return proc.stdout.strip()


def test_parse_spec_headers_supports_multiple_comment_styles() -> None:
    tla = (
        r"\* Covers: src/app/lock.py, src/app/queue.py"
        + "\n"
        + r"\* Synced to commit abcdef1234"
    )
    covers, synced = parse_spec_headers(tla)
    assert covers == ["src/app/lock.py", "src/app/queue.py"]
    assert synced == "abcdef1234"

    qnt = "// Covers: src/core/state.ts\n// Synced-To: 1234567\n"
    assert parse_spec_headers(qnt) == (["src/core/state.ts"], "1234567")


def test_verify_skips_honestly_when_no_targets_configured(tmp_path: Path) -> None:
    report = check_verify(tmp_path, HypragentConfig())
    assert report.ok
    assert report.stage == 2
    assert report.targets == []
    assert "No formal verification targets" in (report.summary or "")


def test_verify_flags_spec_missing_covers_header(tmp_path: Path) -> None:
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "orphan.qnt").write_text("module orphan {}\n", encoding="utf-8")

    report = check_verify(tmp_path, HypragentConfig())
    assert not report.ok
    assert len(report.diagnostics) == 1
    assert report.diagnostics[0].rule == "verify:missing-covers"
    assert report.diagnostics[0].path == "specs/orphan.qnt"


def test_verify_detects_committed_and_dirty_sync_drift_and_resyncs(
    tmp_path: Path,
) -> None:
    _init_git_repo(tmp_path)
    src = tmp_path / "src" / "app"
    src.mkdir(parents=True)
    (src / "lock.py").write_text(
        "def acquire(owner: str) -> str:\n    return owner\n", encoding="utf-8"
    )
    specs = tmp_path / "specs"
    specs.mkdir()
    spec_file = specs / "lock.qnt"
    spec_file.write_text(
        "// Covers: src/app/lock.py\nmodule lock {}\n", encoding="utf-8"
    )
    first_sha = _git_commit_all(tmp_path, "feat: add lock module and spec")

    cfg = HypragentConfig()
    # Missing Synced-To header fails clearly.
    missing_hdr = check_verify(tmp_path, cfg)
    assert not missing_hdr.ok
    assert missing_hdr.diagnostics[0].rule == "verify:missing-sync-header"

    # Stamp Synced-To via mark_verify_synced -> passes cleanly.
    synced = mark_verify_synced(tmp_path, cfg)
    assert synced == ["specs/lock.qnt"]
    assert f"Synced-To: {first_sha}" in spec_file.read_text(encoding="utf-8")
    _git_commit_all(tmp_path, "docs: stamp lock spec sync sha")
    assert check_verify(tmp_path, cfg).ok

    # Uncommitted edit to covered file triggers sync-drift and blocks --mark-synced.
    (src / "lock.py").write_text(
        "def acquire(owner: str) -> str:\n    return owner.strip()\n",
        encoding="utf-8",
    )
    dirty_rep = check_verify(tmp_path, cfg)
    assert not dirty_rep.ok
    assert dirty_rep.diagnostics[0].rule == "verify:sync-drift"
    assert dirty_rep.targets[0].drifted_files == ["src/app/lock.py"]
    with pytest.raises(ValueError, match="uncommitted edits"):
        mark_verify_synced(tmp_path, cfg)

    # Committed edit still fails sync-drift until re-synced.
    second_sha = _git_commit_all(tmp_path, "fix: strip whitespace in acquire")
    committed_drift = check_verify(tmp_path, cfg)
    assert not committed_drift.ok
    assert committed_drift.diagnostics[0].rule == "verify:sync-drift"

    # Re-syncing stamps the new HEAD SHA cleanly and passes.
    mark_verify_synced(tmp_path, cfg)
    assert f"Synced-To: {second_sha}" in spec_file.read_text(encoding="utf-8")
    assert check_verify(tmp_path, cfg).ok


def test_verify_runs_checker_commands_captures_failure_and_checks_bite(
    tmp_path: Path,
) -> None:
    _init_git_repo(tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "math_core.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    specs = tmp_path / "specs"
    specs.mkdir()
    spec = specs / "math.py"
    spec.write_text("# Covers: src/math_core.py\n", encoding="utf-8")
    sha = _git_commit_all(tmp_path, "feat: add math core")
    spec.write_text(
        f"# Covers: src/math_core.py\n# Synced-To: {sha}\n", encoding="utf-8"
    )
    _git_commit_all(tmp_path, "docs: stamp math spec")

    real_checker = [
        sys.executable,
        "-c",
        "import sys; sys.path.insert(0, 'src'); import math_core; "
        "assert math_core.add(2, 3) == 5",
    ]
    cfg = HypragentConfig(
        verify=VerifyConfig(
            targets=[
                VerifyTarget(
                    name="math-law",
                    spec="specs/math.py",
                    command=real_checker,
                )
            ]
        )
    )
    # Real checker passes AND bites when math_core.py is mutated!
    bite_ok = check_verify(tmp_path, cfg, check_bite=True)
    assert bite_ok.ok
    assert bite_ok.targets[0].checker_ok is True
    assert bite_ok.targets[0].bite_checked is True
    assert bite_ok.targets[0].bite_caught is True

    # Tautological checker passes unmutated, but FAILS `--check-bite`!
    tautology_cfg = HypragentConfig(
        verify=VerifyConfig(
            targets=[
                VerifyTarget(
                    name="tautology",
                    spec="specs/math.py",
                    command=[sys.executable, "-c", "assert True"],
                )
            ]
        )
    )
    no_bite = check_verify(tmp_path, tautology_cfg, check_bite=True)
    assert not no_bite.ok
    assert any(d.rule == "verify:no-bite" for d in no_bite.diagnostics)

    # Failing checker captures counterexample output.
    failing_cfg = HypragentConfig(
        verify=VerifyConfig(
            targets=[
                VerifyTarget(
                    name="broken",
                    spec="specs/math.py",
                    command=[
                        sys.executable,
                        "-c",
                        "print('Counterexample: state=2'); raise SystemExit(1)",
                    ],
                )
            ]
        )
    )
    failed = check_verify(tmp_path, failing_cfg)
    assert not failed.ok
    assert any(
        d.rule == "verify:checker-failed" and "Counterexample: state=2" in d.message
        for d in failed.diagnostics
    )

    # CLI JSON & --mark-synced smoke test.
    (tmp_path / "pyproject.toml").write_text(
        "[tool.hypragent.verify]\n"
        'scan_dirs = ["specs"]\n\n'
        "[[tool.hypragent.verify.targets]]\n"
        'name = "math-law"\n'
        'spec = "specs/math.py"\n'
        f"command = {json.dumps(real_checker)}\n",
        encoding="utf-8",
    )
    cli_app = _make_verify_app()
    res = runner.invoke(cli_app, ["verify", str(tmp_path), "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["stage"] == 2


def test_verify_check_bite_isolates_venv_pth_and_prefers_mutated_copy(
    tmp_path: Path,
) -> None:
    """`--check-bite` sets UV_NO_SYNC/PYTHONPATH so host `.venv` stays intact."""
    _init_git_repo(tmp_path)
    src = tmp_path / "src" / "demo_pkg"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "calc.py").write_text(
        "def double(n: int) -> int:\n    return n * 2\n", encoding="utf-8"
    )
    specs = tmp_path / "specs"
    specs.mkdir()
    spec = specs / "calc.py"
    spec.write_text("# Covers: src/demo_pkg/calc.py\n", encoding="utf-8")
    sha = _git_commit_all(tmp_path, "feat: add demo calc")
    spec.write_text(
        f"# Covers: src/demo_pkg/calc.py\n# Synced-To: {sha}\n", encoding="utf-8"
    )
    _git_commit_all(tmp_path, "docs: stamp calc spec")

    # Simulate an editable `.venv` whose `.pth` points at the original `tmp_path/src`.
    pth_file = tmp_path / ".venv" / "lib" / "site-packages" / "demo_pkg.pth"
    pth_file.parent.mkdir(parents=True)
    original_pth = str(tmp_path / "src") + "\n"
    pth_file.write_text(original_pth, encoding="utf-8")

    # Checker mimics a `.venv` editable install by appending `tmp_path/src` to sys.path
    # AFTER PYTHONPATH; during bite check, PYTHONPATH must win and UV_NO_SYNC must be 1.
    checker_code = (
        "import os, pathlib, sys\n"
        f"orig_src = {str(tmp_path / 'src')!r}\n"
        "sys.path.append(orig_src)\n"
        "if pathlib.Path.cwd().resolve() != pathlib.Path(orig_src).parent.resolve():\n"
        "    assert os.environ.get('UV_NO_SYNC') == '1'\n"
        "    assert os.environ.get('UV_OFFLINE') == '1'\n"
        "from demo_pkg import calc\n"
        "assert calc.double(4) == 8\n"
    )
    cfg = HypragentConfig(
        verify=VerifyConfig(
            targets=[
                VerifyTarget(
                    name="calc-law",
                    spec="specs/calc.py",
                    command=[sys.executable, "-c", checker_code],
                )
            ]
        )
    )
    report = check_verify(tmp_path, cfg, check_bite=True)
    assert report.ok, [d.message for d in report.diagnostics]
    assert report.targets[0].checker_ok is True
    assert report.targets[0].bite_checked is True
    assert report.targets[0].bite_caught is True
    assert pth_file.read_text(encoding="utf-8") == original_pth
