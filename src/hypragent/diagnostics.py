"""Shared machine-readable Diagnostic and CheckReport models for all checks."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning", "info"]


class Diagnostic(BaseModel):
    """One structured finding emitted by a `hypragent` check."""

    rule: str
    severity: Severity = "error"
    message: str
    path: str | None = None
    line: int | None = None
    hint: str | None = None


class CheckReport(BaseModel):
    """Unified JSON report returned by check subcommands and `hypragent gate`."""

    check: str
    stage: int = 1
    ok: bool
    skipped: bool = False
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    summary: str | None = None
