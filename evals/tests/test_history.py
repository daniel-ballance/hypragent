"""Exercise both the benchmark and its ability to reject misleading successes."""

import shutil
import subprocess
from collections import Counter

import pytest

from hypragent_evals import evaluator, history, report, trials
from hypragent_evals.sandbox import LOCAL


def test_case_provenance_and_drivers():
    assert Counter(t["runtime"] for t in history.TASKS.values()) == {
        "python": 3,
        "typescript": 2,
        "rust": 3,
        "fullstack": 2,
    }
    for name, spec in history.TASKS.items():
        assert len(bytes.fromhex(spec["fix"])) == 20
        assert spec["repo"] and spec["path"] and spec["prompt"]
        for driver in ("public", "probe", "hidden", "core"):
            assert len(list((history.CASES / name).glob(driver + ".*"))) == 1


prepared = pytest.mark.skipif(
    not (LOCAL / "tool/bin/hypragent").exists(),
    reason="Run heval prepare first",
)


@prepared
def test_history_plan_and_scoring(tmp_path):
    trials.plan(tmp_path, "history")
    trials.verify_inputs(tmp_path)
    data = trials.read(tmp_path / "plan.json")
    assert len(data["rows"]) == 120
    assert len(report.pairs([dict(row, passed=True) for row in data["rows"]])) == 60
    data["rows"] = [
        row
        for row in data["rows"]
        if row["task"] == "numeric" and row["model"] == "haiku" and row["repeat"] == 1
    ]
    (tmp_path / "plan.json").unlink()
    trials.write(tmp_path / "plan.json", data)
    for row in data["rows"]:
        trials.start(tmp_path, row)
        folder = tmp_path / row["id"]
        run = folder / "run"
        subprocess.run([run], check=True)
        subprocess.run(
            [
                run,
                "test ! -e hidden.py && test ! -e core.py && test ! -e /deps/hypragent/config.py && ! command -v hypragent",
            ],
            check=True,
        )
        result = subprocess.run([run, "--check"], capture_output=True, text=True)
        assert (result.returncode == 0) == (row["arm"] == "control"), result.stdout
        if row["arm"] == "treatment":
            assert "FAIL example" in result.stdout
            shutil.rmtree(folder / "ws/src")
            history.sources(folder / "ws", "numeric", fixed=True)
            subprocess.run([run, "--check"], check=True)
        subprocess.run([run, "--submit", "complete"], check=True)
    evaluator.evaluate(tmp_path)
    evaluator.replay(tmp_path)
    results = report.report(tmp_path)
    assert results["treatment_only"] == 1
    assert results["control"]["gate_passes"] == 0
    assert results["treatment"]["gate_passes"] == 1
    report.review(tmp_path)
    assert any(
        "StrictInt" in p.read_text() for p in (tmp_path / "review").glob("*.diff")
    )


@prepared
@pytest.mark.parametrize(
    ("task", "module", "dependency"),
    [
        ("numeric", "hypragent/config.py", "import typer"),
        ("usage", "message.ts", 'import "./display.ts";'),
        ("sessions", "catalog.rs", "use crate::text;"),
        ("context", "codec.py", "from . import endpoint"),
    ],
)
def test_working_but_coupled_solution_is_rejected(tmp_path, task, module, dependency):
    history.sources(tmp_path, task, fixed=True)
    with (tmp_path / "src" / module).open("a") as file:
        file.write("\n" + dependency + "\n")
    result = history.assess(tmp_path, task)
    assert result["acceptance"]["ok"], result
    assert result["regression"]["ok"], result
    assert not result["architecture"]["ok"], result
