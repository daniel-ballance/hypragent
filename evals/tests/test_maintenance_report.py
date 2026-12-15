"""Check the paired analysis and the public record without running any agents."""

import csv
import json
from importlib import import_module

import pytest

from hypragent_evals.sandbox import ROOT
from hypragent_evals.trials import read


@pytest.fixture
def analysis(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "experiments"))
    return import_module("maintenance_report")


def test_only_successful_pairs_contribute_time_differences(analysis):
    rows = []
    for repeat, (control, treatment) in enumerate(
        [(30, 22), (10, 12), (500, None), (None, 1), (None, None)]
    ):
        for arm, seconds in [("treatment", treatment), ("control", control)]:
            rows.append(
                dict(
                    model="test",
                    repeat=repeat,
                    arm=arm,
                    stage=5,
                    seconds=seconds,
                    passed=seconds is not None,
                    claim="nonresponse" if seconds is None else "complete",
                    last_check_pass=None,
                    boundary_messages=0,
                )
            )
    result = analysis.summarize(rows)
    assert result["final_pairs"] == dict(
        both=2, control_only=1, treatment_only=1, neither=1
    )
    assert result["paired_final_median_seconds_treatment_minus_control"] == -3
    assert result["control"]["rounds"][-1]["nonresponses"] == 2
    with pytest.raises(ValueError, match="Duplicate"):
        analysis.summarize(rows + [rows[0]])


def test_archived_summary_and_replay_cover_the_plan(analysis):
    archive = ROOT / "reports/maintenance-2a9d79f"
    plan = read(archive / "plan.json")
    with (archive / "trials.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for assignment, row in zip(plan["rows"], rows, strict=True):
        for key, value in assignment.items():
            assert row[key] == (str(value) if value is not None else "")
        for field in (
            "passed",
            "last_check_pass",
            "seconds",
            "repeat",
            "stage",
            "boundary_messages",
        ):
            row[field] = json.loads(row[field].lower() or "null")
    assert analysis.summarize(rows) == read(archive / "summary.json")
    replay = read(archive / "replay.json")
    assert set(replay) == {r["id"] for r in rows if r["carried"] == "False"}
    assert {k for k, v in replay.items() if "injected" in v} == {
        r["id"] for r in rows if r["stage"] == 5 and r["carried"] == "False"
    }
