import tomllib

import pytest

from hypragent_evals.evaluator import assess, exercise
from hypragent_evals.sandbox import LOCAL, ROOT, provision, shell

pytestmark = pytest.mark.skipif(
    not (LOCAL / "tool/bin/hypragent").exists(),
    reason="Run heval prepare for offline sandbox tests",
)


@pytest.mark.parametrize("treatment", [True, False])
def test_isolated_starter(tmp_path, treatment):
    provision(tmp_path, treatment)
    check = shell(tmp_path, "make check", treatment)
    assert check.returncode == 0, check.stdout
    assert ("PASS [S3" in check.stdout) == treatment
    assert (
        shell(tmp_path, "command -v hypragent", treatment).returncode == 0
    ) == treatment
    assert (
        shell(
            tmp_path,
            f"test ! -e {ROOT}/tasks/oracle.py && test ! -e {ROOT}/results",
            treatment,
        ).returncode
        == 0
    )


def test_untouched_starter_fails_every_task_but_passes_regressions(tmp_path):
    provision(tmp_path, False)
    assert exercise(tmp_path, "regression")["ok"]
    for task in tomllib.loads((ROOT / "pilot.toml").read_text())["tasks"]:
        assert not exercise(tmp_path, task)["ok"], task


def test_installed_artifact_matters(tmp_path):
    ws = provision(tmp_path, False)
    manifest = ws / "pyproject.toml"
    manifest.write_text(
        manifest.read_text().replace("relay.cli:app", "relay.cli:missing")
    )
    assert shell(tmp_path, "uv run pytest").returncode == 0
    result = assess(ws, "entrypoint")
    assert result["build"] and not result["regression"]["ok"]
    assert "missing" in result["regression"]["output"]
