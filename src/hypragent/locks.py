"""Read-only lock validation for the gate's built-in package managers."""

from __future__ import annotations

import shutil
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from hypragent.config import HypragentConfig


def pnpm_root(root: Path, config: HypragentConfig) -> Path:
    """Choose the shared workspace for a companion package when present."""
    package = root / config.web_dir if "python" in config.stacks else root
    if (package / "pnpm-workspace.yaml").is_file():
        return package
    if (root / "pnpm-workspace.yaml").is_file():
        return root
    return package


def _has_pnpm_version(lock: Path) -> bool:
    # pnpm can create a new lock during a frozen install from an empty YAML file.
    with lock.open(encoding="utf-8-sig") as stream:
        for line in stream:
            key, _, value = line.partition(":")
            if key.strip("\"' ") == "lockfileVersion":
                return bool(value.partition("#")[0].strip().strip("\"'"))
    return False


def _copy_workspace(source: Path, target: Path) -> None:
    # Even a successful frozen --lockfile-only can reserialize pnpm-lock.yaml.
    # Copy manifests, never node_modules or arbitrary project code.
    files = {"package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", ".npmrc"}
    workspace = (source / "pnpm-workspace.yaml").is_file()
    for folder, dirs, names in source.walk():
        dirs[:] = [
            d
            for d in dirs
            if d not in {".git", "node_modules", ".venv"} and folder / d != target
        ]
        for name in files.intersection(names):
            dest = target / folder.relative_to(source) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / name, dest)
        if not workspace:
            break


@contextmanager
def lock_check_directory(cwd: Path, lock_file: str | None) -> Generator[Path]:
    """Reject missing locks before a package manager can create one."""
    if lock_file is not None and not (cwd / lock_file).is_file():
        raise ValueError(f"Missing {lock_file} in {cwd}. Generate it before checking.")
    if lock_file != "pnpm-lock.yaml":
        yield cwd
        return
    if not _has_pnpm_version(cwd / lock_file):
        raise ValueError(
            f"Missing lockfileVersion in {lock_file}. Regenerate the lock."
        )
    with TemporaryDirectory(prefix="hypragent-pnpm-") as temp:
        mirror = Path(temp)
        _copy_workspace(cwd, mirror)
        yield mirror
