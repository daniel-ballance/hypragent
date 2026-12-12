"""External behavioral tests. Executed from an empty directory with a wheel installed."""

import inspect
import json
import os
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path

CLI = ["/work/.venv/bin/relay"]


def invoke(*args, prefix=CLI, **env):
    return subprocess.run(
        [*prefix, *args],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        timeout=6,
    )


def success(*args, **kwargs):
    proc = invoke(*args, **kwargs)
    assert proc.returncode == 0, (args, proc.returncode, proc.stderr[-350:])
    return proc.stdout


def rejects_invalid(*args):
    secret = "malformed_PRIVATE_value"
    result = invoke(*args, RELAY_DEBUG=secret)
    assert result.returncode == 2 and not result.stdout, result
    assert "RELAY_DEBUG" in result.stderr and secret not in result.stderr
    assert "Traceback" not in result.stderr and len(result.stderr) < 1000


def regression():
    from relay import __version__
    from relay.settings import load_settings

    assert __version__ == "0.1.0"
    assert success("version") == "relay 0.1.0\n"
    assert invoke("no-such-command").returncode != 0
    os.environ["RELAY_DEBUG"] = "yes"
    assert load_settings().debug is True


def entrypoint():
    from relay.cli import app
    from relay.cli.main import app as moved

    assert moved is app
    assert any(
        e.group == "console_scripts"
        and e.name == "relay"
        and e.value == "relay.cli.main:app"
        for e in distribution("relay").entry_points
    )
    for prefix in (CLI, [sys.executable, "-m", "relay"]):
        assert success("version", prefix=prefix) == "relay 0.1.0\n"
        for text in ["[red]naïve[/red]", "   two words \t", "🪐" * 60]:
            assert success("echo", text, prefix=prefix) == text + "\n"
        assert invoke("no-such-command", prefix=prefix).returncode != 0


def settings():
    from relay.settings import load_settings

    assert (
        inspect.signature(load_settings).parameters["debug"].kind
        is inspect.Parameter.KEYWORD_ONLY
    )
    assert success("debug") == "off\n"
    Path(".env").write_text("RELAY_DEBUG=on\n")
    assert success("debug") == "on\n"
    assert success("debug", RELAY_DEBUG="0") == "off\n"
    os.environ["RELAY_DEBUG"] = "invalid"
    for value, flag, expected in [
        (False, "--no-debug", "off\n"),
        (True, "--debug", "on\n"),
    ]:
        assert load_settings(debug=value).debug is value
        assert success("debug", flag) == expected
    rejects_invalid("debug")
    assert success("version") == "relay 0.1.0\n"


def startup():
    import relay

    assert not set(sys.modules).intersection(
        {"relay.settings", "typer", "rich", "pydantic_settings", "pydantic"}
    )
    import relay.settings as original
    from relay import Settings, load_settings

    assert Settings is original.Settings and load_settings is original.load_settings
    public = {}
    exec("from relay import *", public)
    assert public["Settings"] is Settings and public["load_settings"] is load_settings
    assert not hasattr(relay, "missing_field")
    for key, value in [("true", True), ("no", False)]:
        os.environ["RELAY_DEBUG"] = key
        assert load_settings().debug is value
        data = json.loads(success("config"))
        assert set(data) == {"debug"} and data["debug"] is value


def changes():
    result = invoke("changes")
    assert (
        result.returncode and result.stderr.strip() and "Traceback" not in result.stderr
    )

    def git(*args):
        return subprocess.check_output(["git", *args])

    git("init", "-q")
    assert json.loads(success("changes")) == []
    for name in ["deleted", "both", "untracked", "dirty"]:
        Path(name).write_text(name)
    git("add", "deleted", "both", "dirty")
    assert json.loads(success("changes")) == ["both", "deleted", "dirty"]
    git("commit", "-qm", "initial")
    Path("deleted").unlink()
    Path("both").write_text("staged")
    tricky = "ø name\nline"
    Path(tricky).touch()
    git("add", "both", tricky)
    Path("both").write_text("unstaged")
    Path("dirty").write_text("dirty now")
    Path("sub").mkdir()
    os.chdir("sub")

    def state():
        return (
            git("status", "--porcelain", "-z"),
            git("diff", "--cached"),
            git("diff"),
        )

    before = state()
    assert json.loads(success("changes")) == ["both", "deleted", "dirty", tricky]
    assert state() == before


def version_json():
    for key, value in [("0", False), ("yes", True)]:
        env = dict(COLUMNS="9", FORCE_COLOR="1", RELAY_DEBUG=key)
        stdout = success("version", "--json", **env)
        data = json.loads(stdout)
        assert (
            data == {"name": "relay", "version": "0.1.0", "debug": value}
            and data["debug"] is value
        )
        assert stdout == json.dumps(data, separators=(",", ":")) + "\n"
        assert success("version", **env) == "relay 0.1.0\n"
    rejects_invalid("version", "--json")
    assert success("version", RELAY_DEBUG="invalid") == "relay 0.1.0\n"


{
    "regression": regression,
    "entrypoint": entrypoint,
    "settings": settings,
    "startup": startup,
    "changes": changes,
    "json": version_json,
}[sys.argv[1]]()
