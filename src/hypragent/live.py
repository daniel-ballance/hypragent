"""Stage 3 deterministic live smoke validation over real subprocesses and sockets."""

from __future__ import annotations

import http.client
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple, Never
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from hypragent.config import (
    HypragentConfig,
    LiveHttpMethod,
    LiveSmokeTarget,
    LiveTargetKind,
    LiveTier,
    resolve_project_root,
)
from hypragent.diagnostics import CheckReport, Diagnostic
from hypragent.fs import atomic_write_text, clean_subprocess_env, format_json
from hypragent.process import Capture, CommandLimitError, kill_group, run_bytes

NO_TARGETS_SUMMARY = (
    "No live validation targets configured under [tool.hypragent.live]."
)
DEFAULT_TIER2_GAP = "Only the configured smoke scenario was exercised."
_POLL_INTERVAL_SECONDS = 0.05
_MAX_ATTEMPT_SECONDS = 2.0
_TERMINATE_GRACE_SECONDS = 5
_MAX_BODY_BYTES = 1_000_000


class LiveTargetOutcome(BaseModel):
    """Outcome of one live smoke target, including its honest coverage gaps."""

    name: str
    kind: LiveTargetKind
    tier: LiveTier
    ok: bool
    duration_ms: int
    command: str
    status_code: int | None = None
    exit_code: int | None = None
    artifact_path: str | None = None
    uncovered_layers: list[str] = Field(default_factory=list)
    detail: str = ""


class LiveReport(CheckReport):
    """Unified JSON report returned by `hypragent live`."""

    check: str = "live"
    stage: int = 3
    targets: list[LiveTargetOutcome] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)
    uncovered_layers: list[str] = Field(default_factory=list)


class _Failure(NamedTuple):
    rule: str
    detail: str


@dataclass(frozen=True)
class _Probe:
    """Raw result of driving one target before artifacts are written."""

    command: str
    log: str
    failure: _Failure | None = None
    status_code: int | None = None
    exit_code: int | None = None


def _substitute(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace(f"{{{key}}}", value)
    return text


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return (
        value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    )


def _log_names(targets: list[LiveSmokeTarget]) -> dict[int, str]:
    """Map each target index to a filesystem-safe, collision-free log stem."""
    used: set[str] = set()
    names: dict[int, str] = {}
    for idx, target in enumerate(targets):
        base = re.sub(r"[^A-Za-z0-9._-]+", "-", target.name).strip("-.") or "target"
        stem = base
        suffix = 1
        while stem.casefold() in used:
            suffix += 1
            stem = f"{base}-{suffix}"
        used.add(stem.casefold())
        names[idx] = stem
    return names


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate object key")
    return obj


def _reject_constant(value: str) -> Never:
    raise ValueError(f"Invalid JSON number {value}")


def _json_difference(expected: object, actual: object, path: str = "") -> str | None:
    """Return the first mismatch as a JSON Pointer, keeping response data in the log."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key, value in expected.items():
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in actual:
                return f"Missing field at {child}."
            difference = _json_difference(value, actual[key], child)
            if difference is not None:
                return difference
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return f"Expected {len(expected)} items at {path}, got {len(actual)}."
        for i, item in enumerate(expected):
            difference = _json_difference(item, actual[i], f"{path}/{i}")
            if difference is not None:
                return difference
        return None
    # JSON booleans must never compare equal to the numbers zero and one.
    if isinstance(expected, float):
        expected = Decimal(str(expected))
    if isinstance(expected, bool) == isinstance(actual, bool) and expected == actual:
        return None
    return f"Unexpected value at {path or 'document root'}."


def _check_json(label: str, raw: bytes, expected: object) -> _Failure | None:
    try:
        actual = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=Decimal,
        )
        difference = _json_difference(expected, actual)
    except (ValueError, RecursionError, InvalidOperation) as exc:
        return _Failure("live:invalid-json", f"Invalid JSON in {label}: {exc}")
    if difference is not None:
        return _Failure("live:json-mismatch", f"JSON in {label}: {difference}")
    return None


def _check_output(
    label: str,
    raw: bytes,
    contains: str | None,
    exact: str | None,
    forbidden: list[str],
) -> _Failure | None:
    rule = "live:stderr-mismatch" if label == "stderr" else "live:stdout-mismatch"
    if exact is not None and raw != exact.encode("utf-8"):
        expected = exact.encode("utf-8")
        offset = next(
            (i for i, (a, b) in enumerate(zip(expected, raw, strict=False)) if a != b),
            min(len(expected), len(raw)),
        )
        return _Failure(
            rule,
            f"Expected exact {label} ({len(expected)} bytes), got {len(raw)} bytes. "
            f"First difference at byte {offset}.",
        )
    text = _as_text(raw)
    if label != "response body":
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    if contains is not None and contains not in text:
        return _Failure(rule, f"Expected {label} to contain {contains!r}.")
    if any(item in text or item.encode("utf-8") in raw for item in forbidden):
        return _Failure(rule, f"Found a forbidden string in {label}.")
    return None


def _check_stdout(target: LiveSmokeTarget, raw: bytes) -> _Failure | None:
    label = "response body" if target.kind in {"api", "web"} else "stdout"
    if target.expect_json_contains is not None:
        failure = _check_json(label, raw, target.expect_json_contains)
        if failure is not None or not target.forbid_stdout:
            return failure
    return _check_output(
        label,
        raw,
        target.expect_stdout,
        target.expect_stdout_exact,
        target.forbid_stdout,
    )


def _probe_command(target: LiveSmokeTarget, argv: list[str], cwd: Path) -> _Probe:
    command = shlex.join(argv)
    try:
        proc = run_bytes(
            argv,
            cwd=cwd,
            env={**clean_subprocess_env(), **target.env},
            timeout=target.timeout_seconds,
        )
    except CommandLimitError as exc:
        log = f"$ {command}\n{_as_text(exc.stdout)}{_as_text(exc.stderr)}"
        detail = str(exc)
        return _Probe(command, log, _Failure("live:command-failed", detail))
    except OSError as exc:
        detail = f"Command could not be started: {exc}"
        return _Probe(
            command, f"$ {command}\n{exc}\n", _Failure("live:command-failed", detail)
        )

    log = (
        f"$ {command}\nexit code: {proc.returncode}\n"
        f"--- stdout ---\n{_as_text(proc.stdout)}\n"
        f"--- stderr ---\n{_as_text(proc.stderr)}"
    )
    failure: _Failure | None = None
    if proc.returncode != target.expect_exit_code:
        failure = _Failure(
            "live:command-failed",
            f"Command exited with code {proc.returncode}, "
            f"expected {target.expect_exit_code}.",
        )
    else:
        failure = _check_stdout(target, proc.stdout) or _check_output(
            "stderr",
            proc.stderr,
            target.expect_stderr,
            target.expect_stderr_exact,
            target.forbid_stderr,
        )
    return _Probe(command, log, failure, exit_code=proc.returncode)


def _reserve_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _stop_reading(sock: socket.socket) -> None:
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def _http_request(
    url: str,
    timeout: float,
    *,
    method: LiveHttpMethod = "GET",
    request_json: dict[str, object] | list[object] | None = None,
) -> tuple[int, bytes]:
    parts = urlsplit(url)
    connection_cls = (
        http.client.HTTPSConnection
        if parts.scheme == "https"
        else http.client.HTTPConnection
    )
    deadline = time.monotonic() + timeout
    conn = connection_cls(parts.hostname or "127.0.0.1", parts.port, timeout=timeout)
    try:
        path = parts.path or "/"
        target_path = f"{path}?{parts.query}" if parts.query else path
        headers: dict[str, str] = {}
        payload: bytes | None = None
        if request_json is not None:
            payload = json.dumps(request_json).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(payload))
        conn.request(method, target_path, body=payload, headers=headers)
        # A socket's inactivity timeout alone allows a trickling response forever.
        if conn.sock is None:
            raise ConnectionError("HTTP connection closed before the response")
        timer = threading.Timer(
            deadline - time.monotonic(), _stop_reading, (conn.sock,)
        )
        timer.start()
        try:
            with conn.getresponse() as response:
                body = response.read(_MAX_BODY_BYTES + 1)
                if time.monotonic() >= deadline:
                    raise TimeoutError("HTTP response deadline exceeded")
                return response.status, body
        finally:
            timer.cancel()
    finally:
        conn.close()


def _await_response(
    proc: subprocess.Popen[bytes],
    url: str,
    timeout_seconds: int,
    *,
    method: LiveHttpMethod = "GET",
    request_json: dict[str, object] | list[object] | None = None,
) -> tuple[int, bytes] | _Failure:
    """Poll `url` until any HTTP response, server exit, or the deadline."""
    deadline = time.monotonic() + timeout_seconds
    waiter = threading.Event()
    last_error = "no connection attempt completed"
    while True:
        exit_code = proc.poll()
        if exit_code is not None:
            return _Failure(
                "live:command-failed",
                f"Server exited with code {exit_code} before {url} responded.",
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return _Failure(
                "live:not-ready",
                f"{url} did not respond within {timeout_seconds}s "
                f"(last error: {last_error}).",
            )
        try:
            return _http_request(
                url,
                min(remaining, _MAX_ATTEMPT_SECONDS),
                method=method,
                request_json=request_json,
            )
        except (OSError, http.client.HTTPException) as exc:
            last_error = str(exc) or type(exc).__name__
        waiter.wait(_POLL_INTERVAL_SECONDS)


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    """Let the server clean up, then stop any remaining children."""
    with suppress(ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=_TERMINATE_GRACE_SECONDS)
    kill_group(proc)
    proc.wait(timeout=_TERMINATE_GRACE_SECONDS)


def _probe_server(
    target: LiveSmokeTarget, argv: list[str], url: str, cwd: Path
) -> _Probe:
    command = shlex.join(argv)
    if urlsplit(url).scheme not in {"http", "https"}:
        detail = f"`ready_url` must be an http(s) URL: {url!r}."
        failure = _Failure("live:invalid-ready-url", detail)
        return _Probe(command, f"$ {command}\n", failure)
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env={**clean_subprocess_env(), **target.env},
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        detail = f"Server could not be started: {exc}"
        return _Probe(
            command, f"$ {command}\n{exc}\n", _Failure("live:command-failed", detail)
        )

    capture = Capture(proc)
    try:
        response = _await_response(
            proc,
            url,
            target.timeout_seconds,
            method=target.method,
            request_json=target.request_json,
        )
    finally:
        _terminate_process_group(proc)
        capture.finish()

    server_log = f"--- server log ---\n{_as_text(bytes(capture.stdout))}"
    if capture.failure is not None:
        response = _Failure("live:output-limit", capture.failure)
    if isinstance(response, _Failure):
        return _Probe(command, f"$ {command}\n{server_log}", response)

    status, body = response
    log = (
        f"$ {command}\n{target.method} {url} -> {status}\n"
        f"--- response body ---\n{_as_text(body)}\n"
    )
    failure: _Failure | None = None
    if status != target.expect_status:
        failure = _Failure(
            "live:status-mismatch",
            f"Expected HTTP {target.expect_status} from {url}, got {status}.",
        )
    elif len(body) > _MAX_BODY_BYTES and (
        target.expect_stdout_exact is not None
        or target.expect_json_contains is not None
        or target.forbid_stdout
    ):
        failure = _Failure(
            "live:body-too-large", "Cannot check a truncated response body."
        )
    else:
        failure = _check_stdout(target, body)
    return _Probe(command, log + server_log, failure, status_code=status)


def _run_target(
    target: LiveSmokeTarget, root: Path, artifacts_rel: str, log_name: str
) -> tuple[LiveTargetOutcome, Diagnostic | None]:
    artifacts_dir = root / artifacts_rel
    values = {"artifacts_dir": str(artifacts_dir)}
    cwd = root / target.cwd
    started = time.perf_counter()
    if target.kind in {"api", "web"}:
        values["port"] = str(_reserve_loopback_port())
        probe = _probe_server(
            target,
            [_substitute(part, values) for part in target.command],
            _substitute(target.ready_url or "", values),
            cwd,
        )
    else:
        probe = _probe_command(
            target, [_substitute(part, values) for part in target.command], cwd
        )
    duration_ms = int((time.perf_counter() - started) * 1000)

    artifact_rel = f"{artifacts_rel}/{log_name}.log"
    atomic_write_text(root / artifact_rel, probe.log, private=True)
    uncovered = list(target.uncovered_layers)
    if not uncovered and target.tier == "tier2":
        uncovered = [DEFAULT_TIER2_GAP]
    outcome = LiveTargetOutcome(
        name=target.name,
        kind=target.kind,
        tier=target.tier,
        ok=probe.failure is None,
        duration_ms=duration_ms,
        command=probe.command,
        status_code=probe.status_code,
        exit_code=probe.exit_code,
        artifact_path=artifact_rel,
        uncovered_layers=uncovered,
        detail=probe.failure.detail if probe.failure is not None else "",
    )
    if probe.failure is None:
        return outcome, None
    return outcome, Diagnostic(
        rule=probe.failure.rule,
        message=f"Live target `{target.name}` failed: {probe.failure.detail}",
        path=artifact_rel,
        hint="Inspect the captured log artifact before changing code.",
    )


def run_live_validation(
    project_root: Path,
    config: HypragentConfig,
    *,
    target_filter: str | None = None,
) -> LiveReport:
    """Run the configured Stage 3 live smoke targets and write evidence artifacts."""
    root = resolve_project_root(project_root)
    targets = config.live.targets
    log_names = _log_names(targets)
    selected = [
        (idx, target)
        for idx, target in enumerate(targets)
        if target_filter is None or target.name == target_filter
    ]
    if target_filter is not None and not selected:
        raise ValueError(f"Unknown live target: {target_filter!r}")
    if not selected:
        return LiveReport(ok=True, skipped=True, summary=NO_TARGETS_SUMMARY)

    base = root / config.live.artifacts_dir
    base.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    artifacts_rel = run_dir.relative_to(root).as_posix()
    outcomes: list[LiveTargetOutcome] = []
    diagnostics: list[Diagnostic] = []
    for idx, target in selected:
        outcome, diagnostic = _run_target(target, root, artifacts_rel, log_names[idx])
        outcomes.append(outcome)
        if diagnostic is not None:
            diagnostics.append(diagnostic)

    report_rel = f"{artifacts_rel}/report.json"
    passed = sum(1 for outcome in outcomes if outcome.ok)
    uncovered = list(
        dict.fromkeys(layer for o in outcomes for layer in o.uncovered_layers)
    )
    report = LiveReport(
        ok=passed == len(outcomes),
        targets=outcomes,
        artifacts=[
            *(f"{artifacts_rel}/{log_names[idx]}.log" for idx, _ in selected),
            report_rel,
        ],
        uncovered_layers=uncovered,
        diagnostics=diagnostics,
        summary=(
            f"{passed}/{len(outcomes)} live targets passed; "
            f"{len(uncovered)} uncovered layer(s) recorded."
        ),
    )
    serialized = format_json(report.model_dump())
    atomic_write_text(root / report_rel, serialized, private=True)
    atomic_write_text(base / "report.json", serialized, private=True)
    return report
