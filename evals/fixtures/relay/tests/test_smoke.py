import pytest
from typer.testing import CliRunner

from relay import __version__
from relay.cli import app
from relay.settings import load_settings

runner = CliRunner()


def test_cli_version_reports_package_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    expected = f"relay {__version__}"
    assert expected in result.stdout


def test_debug_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELAY_DEBUG", "1")
    assert load_settings().debug is True


def test_cli_rejects_unknown_subcommands() -> None:
    assert runner.invoke(app, ["not-a-command"]).exit_code != 0
