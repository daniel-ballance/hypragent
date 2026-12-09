"""Small atomic filesystem and JSON helpers."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path


def atomic_write_text(
    path: Path,
    content: str,
    *,
    executable: bool = False,
) -> None:
    """Write UTF-8 text atomically via a sibling temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=f".{path.name}.",
        delete=False,
    ) as handle:
        temp_path = Path(handle.name)
        handle.write(content)
    if executable:
        temp_path.chmod(0o755)
    elif path.exists():
        temp_path.chmod(path.stat().st_mode & 0o777)
    temp_path.replace(path)


def read_json_object(path: Path) -> dict[str, object]:
    """Read a JSON file and require a top-level object."""
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"Expected top-level JSON object in {path}.")
    return {str(key): value for key, value in loaded.items()}


def format_json(data: dict[str, object]) -> str:
    """Serialize a JSON object with 2-space indentation and trailing newline."""
    return json.dumps(data, indent=2) + "\n"
