"""Check that negative controls fail for behavioral reasons."""

import pytest

from hypragent_evals import history
from hypragent_evals.partial_fixes import PARTIAL_FIXES, PartialFix
from hypragent_evals.sandbox import LOCAL


def test_every_task_has_a_distinct_partial_fix():
    assert PARTIAL_FIXES.keys() == history.TASKS.keys()
    for controls in PARTIAL_FIXES.values():
        assert controls and len(set(controls)) == len(controls)


@pytest.mark.parametrize("source", ["different code", "match match", "unchanged"])
def test_stale_ambiguous_or_ineffective_edit_leaves_source_alone(tmp_path, source):
    module = tmp_path / "src/module.py"
    module.parent.mkdir()
    module.write_text(source)
    old = "unchanged" if source == "unchanged" else "match"
    control = PartialFix("stale patch", "module.py", old, "unchanged")
    with pytest.raises(ValueError, match="Expected one distinct edit"):
        control.apply(tmp_path)
    assert module.read_text() == source


@pytest.mark.parametrize(
    "output",
    [
        "Timeout",
        'File "/work/hidden.py", line 1\nModuleNotFoundError: No module named app',
        '  File "/work/hidden.py", line 3\n  File "/work/src/app.py", line 8\nAssertionError',
        "AssertionError [ERR_ASSERTION]: bad\n    at f (file:///work/src/app.ts:1:1)\n    at file:///work/hidden.ts:5:2",
        "Error: AssertionError in file:///work/hidden.ts:5",
        "thread 'main' panicked at hidden.rs:6:2:\nindex out of bounds",
    ],
)
def test_infrastructure_errors_and_crashes_cannot_count_as_detection(output):
    assert not history.hidden_assertion_failed(output)


prepared = pytest.mark.skipif(
    not (LOCAL / "tool/bin/hypragent").exists(), reason="Run heval prepare first"
)


@prepared
@pytest.mark.parametrize(
    ("task", "control"),
    [
        pytest.param(task, control, id=f"{task}-{i}")
        for task, controls in PARTIAL_FIXES.items()
        for i, control in enumerate(controls)
    ],
)
def test_partial_passes_example_but_fails_independent_grading(task, control):
    history.calibrate_variant(task, control)


@prepared
def test_equivalent_edit_cannot_be_reported_as_a_caught_bug():
    harmless = PartialFix(
        "add parentheses", "message.ts", "cacheWrite: 0", "cacheWrite: (0)"
    )
    with pytest.raises(ValueError, match="unexpected acceptance"):
        history.calibrate_variant("usage", harmless)
