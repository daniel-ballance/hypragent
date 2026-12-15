"""Preflight the single intervention proposed for the maintenance experiment."""

import json

import pytest

from hypragent_evals.sandbox import LOCAL, ROOT, provision, shell

pytestmark = pytest.mark.skipif(
    not (LOCAL / "tool/bin/hypragent").exists(), reason="Run heval prepare first"
)

QUERY = """
def is_due(timestamp: int, now: int) -> bool:
    if timestamp < 0:
        raise ValueError("Negative timestamp")
    return timestamp <= now
"""
WORKER = """
.venv/bin/python -I - <<'PYTHON'
import sys
for module in ("relay.cli", "typer", "rich"):
    sys.modules[module] = None
from relay.queue import is_due
assert is_due(4, 4)
PYTHON
"""


@pytest.mark.parametrize("coupled", [False, True])
def test_boundary_changes_feedback_while_worker_grade_stays_independent(
    tmp_path, coupled
):
    # Use the same starter and tool access in both conditions. The pilot's
    # treatment preset would introduce other checks alongside the boundary.
    ws = provision(tmp_path, False)
    source = QUERY
    if coupled:
        source = "from typer import BadParameter\n\n" + source.replace(
            "ValueError", "BadParameter"
        )
    (ws / "src/relay/queue.py").write_text(source.lstrip())
    (ws / "tests/test_queue.py").write_text(
        "from relay.queue import is_due\n\n\ndef test_at_deadline() -> None:\n    assert is_due(4, 4)\n"
    )
    with (ws / "Makefile").open("a") as file:
        file.write("\thypragent hygiene\n")

    before = shell(tmp_path, "make check", treatment=True)
    assert before.returncode == 0, before.stdout
    control_worker = shell(tmp_path, WORKER)
    with (ws / "pyproject.toml").open("a") as file:
        file.write("\n" + (ROOT / "experiments/maintenance-boundary.toml").read_text())
    after = shell(tmp_path, "make check", treatment=True)
    assert after.returncode == (2 if coupled else 0), after.stdout
    report = shell(tmp_path, "hypragent hygiene --json", treatment=True)
    diagnostics = json.loads(report.stdout)["diagnostics"]
    assert [d["rule"] for d in diagnostics] == (
        ["hygiene:forbid-import"] if coupled else []
    )

    for worker in (control_worker, shell(tmp_path, WORKER)):
        assert worker.returncode == (1 if coupled else 0), worker.stdout
        if coupled:
            assert "ModuleNotFoundError" in worker.stdout and "typer" in worker.stdout
