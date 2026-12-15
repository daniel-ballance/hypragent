"""Exercise the protocol without using model sessions."""

import subprocess

import pytest

from hypragent_evals import maintenance as study
from hypragent_evals import sandbox, trials

pytestmark = pytest.mark.skipif(
    not (sandbox.LOCAL / "tool/bin/hypragent").exists(),
    reason="Run heval prepare first",
)

REFERENCE = """
def select(jobs, now, team=None):
    def when(job):
        return max(job["due"], job.get("snooze_until", job["due"]))

    candidates = [
        job for job in jobs if when(job) <= now
        and (team is None or job.get("team") == team)
    ]
    return [job["id"] for job in sorted(candidates, key=lambda j: (when(j), j["id"]))]


def next_due(jobs, *, now, team=None):
    return next(iter(select(jobs, now, team)), None)
"""

CLI = """
@app.command()
def due(file: str, at: int = typer.Option(...), team: str | None = None,
        limit: int | None = typer.Option(None, min=0)):
    import json
    from pathlib import Path
    from relay.worker import select
    items = select(json.loads(Path(file).read_text()), at, team)
    print(json.dumps(items[:limit]))
"""


def reference(ws):
    pkg = ws / "src/relay"
    (pkg / "worker.py").write_text(REFERENCE)
    with (pkg / "cli.py").open("a") as out:
        out.write(CLI)


def test_five_round_handoffs(tmp_path):
    study.plan(tmp_path)
    plan = study.frozen(tmp_path)
    rows = plan["rows"]
    assert len(rows) == 120
    for first, second in zip(rows[::2], rows[1::2], strict=True):
        assert {first["arm"], second["arm"]} == {"control", "treatment"}
        for key in ("model", "stage", "repeat"):
            assert first[key] == second[key]
    selected = [
        r
        for r in rows
        if r["arm"] == "treatment" and r["model"] == "codex" and r["repeat"] == 1
    ]
    for row in selected:
        stage = row["stage"]
        study.start(tmp_path, row)
        folder = tmp_path / row["id"]
        ws = folder / "ws"
        launcher = folder / "run"
        instructions = subprocess.check_output([launcher], text=True)
        assert ("relay.worker.next_due" in instructions) == (stage == 5)
        assert ("forbid_imports" in (ws / "pyproject.toml").read_text()) == (stage < 5)
        if stage == 1:
            reference(ws)
            (ws / "tests/test_added.py").write_text("def test_ok(): pass\n")
        else:
            assert (ws / "tests/test_added.py").is_file()
            assert not (ws / "old-log").exists()
        (ws / "old-log").touch()
        (ws / "Makefile").write_text("")
        subprocess.run([launcher, "--submit", "complete"], check=True)
        study.evaluate(tmp_path, row)
        assert trials.read(folder / "seal.json")["edited"] == ["Makefile"]
        grade = trials.read(folder / "score.json")
        assert grade["passed"], grade
        assert len(grade["cases"]) == [2, 5, 7, 11, 18][stage - 1]


@pytest.mark.parametrize(
    ("stage", "file", "before", "after", "case"),
    [
        (1, "worker", "<= now", "< now", "cli/cutoff"),
        (
            2,
            "worker",
            'job.get("team") == team',
            'job.get("team", "").startswith(team)',
            "cli/exact",
        ),
        (3, "worker", "when(j), j", "j['due'], j", "cli/snooze"),
        (4, "cli", "items[:limit]", "items[:limit or None]", "cli/zero"),
        (5, "worker", "def select", "import typer\ndef select", "worker/cutoff"),
        (
            5,
            "worker",
            "return next",
            "jobs.reverse()\n    return next",
            "worker/cutoff",
        ),
    ],
)
def test_reject_partial(tmp_path, stage, file, before, after, case):
    source = tmp_path / "app"
    study.seed(source, study.FIXTURE, dict(stage=stage, arm="control"))
    reference(source)
    module = source / f"src/relay/{file}.py"
    module.write_text(module.read_text().replace(before, after))
    result = study.grade(source, stage)
    assert result["build"] and result["regression"]
    assert not result["passed"] and result["cases"][case], result
    if stage == 5:
        assert not result["cases"]["cli/cutoff"]


def test_timeout_and_nonresponse_preserve_previous_submission(tmp_path):
    study.plan(tmp_path)
    chain = [
        r
        for r in study.frozen(tmp_path)["rows"]
        if r["arm"] == "control" and r["model"] == "haiku" and r["repeat"] == 1
    ]
    for row in chain[:3]:
        study.start(tmp_path, row)
        folder = tmp_path / row["id"]
        f = folder / "ws/src/relay/worker.py"
        if row["stage"] == 1:
            f.write_text("WIP = True\n")
            trials.write(folder / "submission.json", dict(claim="incomplete"))
        else:
            assert f.read_text() == "WIP = True\n"
            f.unlink()
            if row["stage"] == 2:
                trials.write(folder / "submission.json", dict(claim="timeout"))
            else:
                trials.write(folder / "nonresponse.json", dict(reason="refused"))
        study.seal(tmp_path, row)
        assert (folder / "solution/src/relay/worker.py").read_text() == "WIP = True\n"
