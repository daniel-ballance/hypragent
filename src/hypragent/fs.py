"""Small atomic filesystem and JSON/JSONC helpers."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def atomic_write_text(
    path: Path,
    content: str,
    *,
    executable: bool = False,
    private: bool = False,
) -> None:
    """Write UTF-8 text atomically via a sibling temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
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
        if private:
            temp_path.chmod(0o600)
        elif executable:
            temp_path.chmod(0o755)
        elif path.exists():
            existing_mode = path.stat().st_mode & 0o777
            # Avoid persisting legacy 0o600 permissions created by older versions.
            temp_path.chmod(0o644 if existing_mode == 0o600 else existing_mode)
        elif os.name == "posix":
            temp_path.chmod(0o644)
        temp_path.replace(path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _strip_jsonc_comments(raw: str, comments: list[str] | None = None) -> str:
    """Strip `//` and `/* ... */` comments outside JSON string literals."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_string = False
    while i < n:
        ch = raw[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "/":
            start = i
            i += 2
            while i < n and raw[i] not in "\r\n":
                i += 1
            if comments is not None:
                comments.append(raw[start:i])
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "*":
            end = raw.find("*/", i + 2)
            if end == -1:
                raise ValueError("Unterminated block comment in JSONC.")
            if comments is not None:
                comments.append(raw[i : end + 2])
            # Preserve newlines so JSON decode error line numbers stay accurate.
            out.append("\n" * raw[i : end + 2].count("\n"))
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(raw: str) -> str:
    """Remove trailing commas before `}` or `]` outside JSON string literals."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_string = False
    while i < n:
        ch = raw[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and raw[j] in " \t\r\n":
                j += 1
            if j < n and raw[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse_jsonc_object(raw_text: str, label: str) -> dict[str, object]:
    """Parse a JSON or JSONC string (comments + trailing commas) into a dict."""
    if not raw_text.strip():
        return {}
    try:
        cleaned = _strip_trailing_commas(_strip_jsonc_comments(raw_text))
        loaded: object = json.loads(cleaned)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {label}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"Expected top-level JSON object in {label}.")
    return {str(key): value for key, value in loaded.items()}


def read_json_object(path: Path) -> dict[str, object]:
    """Read a JSON/JSONC file and require a top-level object."""
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    return parse_jsonc_object(raw_text, str(path))


def format_json(data: dict[str, object]) -> str:
    """Serialize a JSON object with 2-space indent, UTF-8 preserved, and LF ending."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def format_jsonc_update(original: str, data: dict[str, object]) -> str:
    """Keep existing JSONC comments as a preamble when rewriting managed keys."""
    comments: list[str] = []
    _strip_jsonc_comments(original, comments)
    return "".join(f"{comment}\n" for comment in comments) + format_json(data)


def clean_subprocess_env() -> dict[str, str]:
    """Strip outer virtualenv/project vars so inner `uv` targets the target repo."""
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    env.pop("UV_PROJECT", None)
    return env
