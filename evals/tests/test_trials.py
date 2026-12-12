import time
import tomllib
from collections import Counter

import pytest

from hypragent_evals import evaluator, report, trials
from hypragent_evals.sandbox import ROOT


def test_assignment_balance():
    cfg = tomllib.loads((ROOT / "pilot.toml").read_text())
    rows = trials.schedule(cfg)
    assert rows == trials.schedule(cfg)
    assert len({r["id"] for r in rows}) == 60
    assert Counter(r["arm"] for r in rows) == {"control": 30, "treatment": 30}
    assert len(report.pairs([dict(r, passed=True) for r in rows])) == 30


def test_pairing_keeps_incomplete_pairs_out_of_comparison():
    def row(n, arm, passed):
        return dict(
            model="a",
            task="x",
            repeat=n,
            arm=arm,
            passed=passed,
            claim="complete",
            seconds=n,
            regression=True,
            false_green=not passed,
            replay=True,
        )

    data = report.aggregate(
        [
            row(1, "control", False),
            row(1, "treatment", True),
            row(2, "control", True),
            row(2, "treatment", None),
        ]
    )
    assert data["matched"] == data["treatment_only"] == 1
    assert data["control"]["gate_misses"] == 1
    assert data["control"]["passed"] == 1
    assert data["control"]["paired_passed"] == 0
    assert data["treatment"]["submissions"] == 1


def test_submissions_are_final_and_deadlines_apply(tmp_path):
    trials.write(
        tmp_path / "plan.json",
        dict(rows=[dict(id="01"), dict(id="02")], config=dict(seconds=5)),
    )
    trial = tmp_path / "01"
    trial.mkdir()
    trials.execute(trial, ["--submit", "incomplete"])
    with pytest.raises(SystemExit, match="Already submitted"):
        trials.execute(trial, ["--submit", "complete"])
    expired = tmp_path / "02"
    expired.mkdir()
    trials.write(expired / "started", time.time() - 10)
    with pytest.raises(SystemExit, match="expired"):
        trials.execute(expired, ["--submit", "complete"])
    assert trials.read(expired / "submission.json")["claim"] == "timeout"


def test_symlinks_cannot_import_host_files(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    (original / "leak").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="symlink"):
        evaluator.snapshot(original, tmp_path / "copy")


def test_ungraded_runs_are_not_counted_as_passes(tmp_path):
    with pytest.raises(ValueError, match="no score"):
        report.submitted(tmp_path, {"id": "unknown"})


def test_frozen_config_prevents_inadvertent_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(trials, "fingerprints", lambda: {"oracle": "new"})
    trials.write(tmp_path / "plan.json", {"oracle": "before"})
    with pytest.raises(ValueError, match="oracle changed"):
        trials.verify_inputs(tmp_path)


def test_scheduler_emits_one_launcher_per_unstarted_session(
    tmp_path, monkeypatch, capsys
):
    from hypragent_evals import cli

    monkeypatch.setattr(trials, "provision", lambda *args: None)
    trials.write(
        tmp_path / "plan.json",
        {
            "rows": [dict(id="01", model="haiku", arm="control")],
            "config": {
                "models": {
                    "haiku": dict(
                        provider="claudeAgent",
                        model="claude-haiku-5-5",
                        options={"effort": "high"},
                    )
                },
                "seconds": 1200,
            },
        },
    )
    cli.dispatch(tmp_path)
    result = trials.json.loads(capsys.readouterr().out)
    assert result["target"]["options"] == {"effort": "high"}
    assert str(tmp_path / "01/run") in result["task"]
    (tmp_path / "01/started").touch()
    cli.dispatch(tmp_path)
    assert capsys.readouterr().out == ""
