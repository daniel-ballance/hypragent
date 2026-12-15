"""Bounded capture and cleanup for commands owned by one verification run."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import IO

DEFAULT_OUTPUT_LIMIT = 4 * 1024 * 1024


class CommandLimitError(ValueError):
    """A timeout or incomplete stream cannot count as an expected test exit."""

    def __init__(self, reason: str, message: str, stdout: bytes, stderr: bytes):
        super().__init__(message)
        self.reason = reason
        self.stdout = stdout
        self.stderr = stderr


def kill_group(proc: subprocess.Popen[bytes]) -> None:
    """Stop the owned session, including children left after the leader exits."""
    with suppress(ProcessLookupError, PermissionError):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()


class Capture:
    """Drain both pipes concurrently, enforcing an independent limit per stream."""

    def __init__(
        self, proc: subprocess.Popen[bytes], limit: int = DEFAULT_OUTPUT_LIMIT
    ):
        self.proc = proc
        self.limit = limit
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.failure: str | None = None
        self.readers: list[threading.Thread] = []
        for pipe, sink in ((proc.stdout, self.stdout), (proc.stderr, self.stderr)):
            if pipe is not None:
                reader = threading.Thread(
                    target=self._read, args=(pipe, sink), daemon=True
                )
                reader.start()
                self.readers.append(reader)

    def _read(self, pipe: IO[bytes], sink: bytearray) -> None:
        try:
            with pipe:
                while chunk := os.read(pipe.fileno(), 65536):
                    remaining = self.limit - len(sink)
                    sink.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        self.failure = f"Output exceeded {self.limit} bytes per stream."
                        kill_group(self.proc)
                        return
        except OSError as exc:
            self.failure = f"Could not capture output: {exc}"
            kill_group(self.proc)

    def finish(self) -> None:
        for reader in self.readers:
            reader.join(timeout=1)
            if reader.is_alive():
                self.failure = "A descendant kept an output stream open after exit."


def run_bytes(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int,
    limit: int = DEFAULT_OUTPUT_LIMIT,
) -> subprocess.CompletedProcess[bytes]:
    """Run an argv without a shell. Never accept partial output as a success."""
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    capture = Capture(proc, limit)
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        kill_group(proc)
        proc.wait(timeout=2)
        capture.finish()
    stdout, stderr = bytes(capture.stdout), bytes(capture.stderr)
    if timed_out:
        raise CommandLimitError(
            "timeout", f"Command timed out after {timeout}s.", stdout, stderr
        )
    if capture.failure is not None:
        raise CommandLimitError("output-limit", capture.failure, stdout, stderr)
    return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)


def run_text(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int,
    limit: int = DEFAULT_OUTPUT_LIMIT,
) -> subprocess.CompletedProcess[str]:
    """Decode captured streams for checks whose contract is text."""
    run = run_bytes(argv, cwd=cwd, env=env, timeout=timeout, limit=limit)
    return subprocess.CompletedProcess(
        argv,
        run.returncode,
        run.stdout.decode(errors="replace"),
        run.stderr.decode(errors="replace"),
    )
