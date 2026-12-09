"""Top-level `init_project` dispatcher routing Python vs. standalone TypeScript."""

from __future__ import annotations

from pathlib import Path

from hypragent.init.common import InitOptions, InitResult
from hypragent.init.python import init_python_repo
from hypragent.init.typescript import init_standalone_typescript


def _is_standalone_ts(root: Path, options: InitOptions) -> bool:
    if options.primary_stack == "typescript":
        return True
    if options.primary_stack == "python":
        return False
    return not (root / "pyproject.toml").is_file() and (root / "package.json").is_file()


def _validate_ts_standalone_options(options: InitOptions) -> None:
    if options.python_version is not None and options.python_version != "":
        raise ValueError("`--python` is not applicable to standalone TypeScript repos.")
    if options.index is not None:
        raise ValueError(
            "`--index-url` is not applicable to standalone TypeScript repos."
        )
    if options.with_db:
        raise ValueError(
            "`--with-db` is not applicable to standalone TypeScript repos."
        )
    if options.web_dir is not None and options.web_dir != "":
        raise ValueError(
            "`--web-dir` is only applicable to full-stack Python + TypeScript repos."
        )
    if "rust-pyo3" in options.stacks:
        raise ValueError(
            "`--with rust-pyo3` is only supported when Python is the primary stack."
        )


def init_project(options: InitOptions) -> InitResult:
    """Bootstrap a greenfield Python or TypeScript repo, or adopt an existing repo."""
    root = options.target_dir.resolve()
    if _is_standalone_ts(root, options):
        _validate_ts_standalone_options(options)
        return init_standalone_typescript(options)
    return init_python_repo(options)
