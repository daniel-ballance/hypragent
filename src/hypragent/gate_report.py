"""Small gate results for automation. The original result retains all output."""

from __future__ import annotations

from hypragent.gate import GateResult, StepOutcome

_MAX_DIAGNOSTICS = 10
_MAX_OUTPUT = 4000
_MAX_FIELD = 600
_TARGET_FIELDS = {
    "name",
    "kind",
    "tier",
    "ok",
    "artifact_path",
    "exit_code",
    "status_code",
    "spec",
    "checker_ran",
    "checker_ok",
}


def _excerpt(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    marker = "\n... [truncated] ...\n"
    size = (limit - len(marker)) // 2
    return text[:size] + marker + text[-size:]


def _compact_step(step: StepOutcome) -> dict[str, object]:
    data: dict[str, object] = {
        "stage": step.stage,
        "name": step.name,
        "status": step.status,
        "duration_ms": step.duration_ms,
    }
    if step.setup:
        data["setup"] = True
    if step.summary:
        data["summary"] = step.summary
    if not step.ok:
        data["command"] = step.command
        if step.exit_code is not None:
            data["exit_code"] = step.exit_code
        # Built-in checks already render their diagnostics into output.
        if step.output and (not step.diagnostics or step.exit_code is not None):
            data["output"] = _excerpt(step.output, _MAX_OUTPUT)
            if len(step.output) > _MAX_OUTPUT:
                data["output_truncated"] = True
    if step.diagnostics:
        diagnostics = []
        for item in step.diagnostics[:_MAX_DIAGNOSTICS]:
            entry = item.model_dump(exclude_none=True)
            entry["message"] = _excerpt(item.message, _MAX_FIELD)
            if item.hint is not None:
                entry["hint"] = _excerpt(item.hint, _MAX_FIELD)
            diagnostics.append(entry)
        data["diagnostics"] = diagnostics
        if len(step.diagnostics) > _MAX_DIAGNOSTICS:
            data["diagnostics_omitted"] = len(step.diagnostics) - _MAX_DIAGNOSTICS
    evidence = {
        key: step.evidence[key]
        for key in ("artifacts", "uncovered_layers")
        if step.evidence.get(key)
    }
    targets = step.evidence.get("targets")
    if isinstance(targets, list) and targets:
        evidence["targets"] = [
            {k: v for k, v in t.items() if k in _TARGET_FIELDS and v is not None}
            for t in targets
        ]
    if evidence:
        data["evidence"] = evidence
    return data


def compact_gate_result(result: GateResult) -> dict[str, object]:
    """Retain the verdict, coverage, timings and actionable failure details."""
    return {
        **result.model_dump(exclude={"steps"}),
        "compact": True,
        "steps": [_compact_step(step) for step in result.steps],
    }
