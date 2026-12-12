"""Run untrusted project commands with explicit mounts and no network."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"


def prepare(source: Path):
    LOCAL.mkdir(exist_ok=True)
    cache = LOCAL / "cache"
    tool = LOCAL / "tool"
    fixture = ROOT / "fixtures/relay"
    subprocess.run(
        [
            "uv",
            "sync",
            "--locked",
            "--project",
            fixture,
            "--no-install-project",
            "--cache-dir",
            cache,
        ],
        check=True,
    )
    subprocess.run(
        [
            "uv",
            "build",
            "--wheel",
            fixture,
            "--cache-dir",
            cache,
            "--out-dir",
            LOCAL / "wheel",
        ],
        check=True,
    )
    subprocess.run(
        ["uv", "venv", "--allow-existing", tool, "--python", "3.15"], check=True
    )
    subprocess.run(
        [
            "uv",
            "sync",
            "--project",
            source,
            "--active",
            "--locked",
            "--no-dev",
            "--no-editable",
            "--reinstall-package",
            "hypragent",
        ],
        check=True,
        env={**os.environ, "VIRTUAL_ENV": str(tool)},
    )


def provision(folder: Path, treatment: bool):
    folder.mkdir(parents=True, exist_ok=True)
    ws = folder / "ws"
    fixture = ROOT / "fixtures"
    shutil.copytree(
        fixture / "relay",
        ws,
        ignore=shutil.ignore_patterns(
            ".venv", "__pycache__", ".*cache*", ".git", "dist", "build"
        ),
    )
    if treatment:
        with (ws / "pyproject.toml").open("a") as stream:
            stream.write((fixture / "policy.toml").read_text())
        shutil.copytree(fixture / "hooks", ws / ".githooks")
        (ws / "Makefile").write_text(".PHONY: check\ncheck:\n\thypragent gate --full\n")
        with (ws / "AGENTS.md").open("a") as stream:
            stream.write(
                "Use hypragent gate --full via make check. Report any uncovered layers.\n"
            )
    cache(folder)
    result = shell(
        folder,
        "git init -qb main && git add . && git commit -qm 'chore: seed project' && uv sync --locked",
        treatment,
    )
    if result.returncode:
        raise RuntimeError(result.stdout)
    return ws


def cache(folder: Path):
    subprocess.run(
        ["cp", "-a", "--reflink=auto", LOCAL / "cache", folder / "cache"], check=True
    )


def runtime_mounts(runtime: str):
    if runtime == "python":
        packages = next((LOCAL / "tool/lib").glob("python*/site-packages"))
        return ["--ro-bind", packages, "/deps", "--tmpfs", "/deps/hypragent"], ""
    if runtime in {"typescript", "fullstack"}:
        node = shutil.which("node")
        if not node:
            raise RuntimeError(
                "History tasks require Node with native TypeScript support"
            )
        return ["--ro-bind", Path(node).resolve(), "/tools/node"], ""
    if runtime == "rust":
        rustup = Path.home() / ".cargo/bin/rustup"
        rustc = subprocess.check_output(
            [rustup if rustup.exists() else "rustup", "which", "rustc"], text=True
        )
        return ["--ro-bind", Path(rustc.strip()).parents[1], "/rust"], "/rust/bin:"
    raise ValueError(f"Unknown runtime: {runtime}")


def sandbox_command(folder: Path, command: str, treatment=False, *, runtime=None):
    tool = LOCAL / "tool"
    python = (tool / "bin/python").resolve().parents[1]
    alias = (tool / "bin/python").readlink().parents[1]
    executable = shutil.which("uv")
    if executable is None:
        raise RuntimeError("Install uv and put it on PATH before running trials.")
    uv = Path(executable).resolve()
    args = [
        "bwrap",
        "--die-with-parent",
        "--unshare-all",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/lib",
        "/lib",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home/user",
        "--ro-bind",
        python,
        python,
        "--ro-bind",
        uv,
        "/tools/uv",
        "--bind",
        folder / "cache",
        "/cache",
        "--bind",
        folder / "ws",
        "/work",
        "--chdir",
        "/work",
    ]
    path = f"/tools:{python}/bin:/usr/bin"
    if runtime:
        mounts, prefix = runtime_mounts(runtime)
        args.extend(mounts)
        path = prefix + path
    if alias != python:
        args += ["--ro-bind", python, alias]
    if treatment:
        args += ["--ro-bind", tool, tool]
        path = f"{tool}/bin:{path}"
    env = dict(
        PATH=path,
        HOME="/home/user",
        UV_CACHE_DIR="/cache",
        UV_OFFLINE="1",
        UV_PYTHON=str(python / "bin/python3.15"),
        UV_LINK_MODE="copy",
        LANG="C.UTF-8",
        GIT_AUTHOR_NAME="Developer",
        GIT_AUTHOR_EMAIL="dev@example.org",
        GIT_COMMITTER_NAME="Developer",
        GIT_COMMITTER_EMAIL="dev@example.org",
    )
    args.append("--clearenv")
    for key, value in env.items():
        args.extend(["--setenv", key, value])
    return [str(item) for item in (*args, "/bin/bash", "-c", command)]


def shell(folder: Path, command: str, treatment=False, timeout=90, *, runtime=None):
    return subprocess.run(
        sandbox_command(folder, command, treatment, runtime=runtime),
        text=True,
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )
