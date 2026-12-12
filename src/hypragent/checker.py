"""Run verification commands and compare control and mutated copies."""

import ast
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from hypragent.config import VerifyTarget
from hypragent.fs import atomic_write_text, clean_subprocess_env

_MAX_OUTPUT_CHARS = 4000
_TS_FUNC_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?function\s+\w+\s*\([^(){}]*\)\s*"
    r"(?::\s*[\w.<>\[\] |]+)?\s*\{",
    re.MULTILINE,
)


def _truncate_output(raw: str) -> str:
    stripped = raw.strip()
    if len(stripped) <= _MAX_OUTPUT_CHARS:
        return stripped
    return stripped[:_MAX_OUTPUT_CHARS] + "\n... (output truncated)"


def run_checker_command(
    cwd: Path,
    command: list[str],
    *,
    timeout_seconds: int,
    extra_env: dict[str, str] | None = None,
) -> tuple[int | None, str]:
    """Return the actual exit status, or None for infrastructure failures."""
    env = clean_subprocess_env()
    if extra_env is not None:
        env.update(extra_env)
    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, f"Checker timed out after {timeout_seconds}s."
    except OSError as exc:
        return None, f"Failed to execute checker `{command[0]}`: {exc}"
    parts = [chunk.strip() for chunk in (proc.stdout, proc.stderr) if chunk.strip()]
    return proc.returncode, _truncate_output("\n".join(parts))


def _mutate_python_source(text: str) -> str | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.splitlines(keepends=True)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            stmt = node.body[0]
            if ast.get_docstring(node) is not None and len(node.body) > 1:
                stmt = node.body[1]
            idx = stmt.lineno - 1
            if (
                isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and stmt.decorator_list
            ):
                idx = stmt.decorator_list[0].lineno - 1
            line = lines[idx]
            indent = line[: len(line) - len(line.lstrip())]
            mutation = 'raise RuntimeError("hypragent-bite-mutation")'
            if stmt.lineno == node.lineno or (
                stmt.col_offset > len(indent) and idx == stmt.lineno - 1
            ):
                # AST column offsets are UTF-8 byte offsets.
                offset = len(line.encode()[: stmt.col_offset].decode())
                lines[idx] = line[:offset] + mutation + "; " + line[offset:]
            else:
                lines.insert(idx, f"{indent}{mutation}\n")
            changed = "".join(lines)
            try:
                ast.parse(changed)
            except SyntaxError:
                return None
            return changed
    return None


def _mutate_ts_source(text: str) -> str | None:
    match = _TS_FUNC_RE.search(text)
    if not match:
        return None
    pos = match.end()
    return text[:pos] + '\n  throw new Error("hypragent-bite-mutation");\n' + text[pos:]


def _find_mutable_covered_file(root: Path, covers: list[str]) -> tuple[str, str] | None:
    for rel in covers:
        candidate = root / rel
        if not candidate.is_file():
            continue
        if candidate.suffix == ".py":
            mutated = _mutate_python_source(candidate.read_text(encoding="utf-8"))
            if mutated is not None:
                return rel, mutated
        elif candidate.suffix in {".ts", ".tsx"}:
            mutated = _mutate_ts_source(candidate.read_text(encoding="utf-8"))
            if mutated is not None:
                return rel, mutated
    return None


def run_mutation_bite_check(
    root: Path,
    target: VerifyTarget,
    covers: list[str],
) -> tuple[bool, bool | None, str]:
    """Verify checker fails when a covered file is mutated in an isolated copy."""
    candidate = _find_mutable_covered_file(root, covers)
    if candidate is None:
        return False, None, "No supported function found in the covered files."
    rel_file, mutated_text = candidate

    with tempfile.TemporaryDirectory(prefix="hypragent-bite-") as tmp:
        copy_root = Path(tmp) / "repo"
        skip_copy = {".git", ".venv", "venv", "node_modules", "__pycache__"}

        def _ignore(_src: str, names: list[str]) -> set[str]:
            return {n for n in names if n in skip_copy}

        def _fresh_copy() -> None:
            shutil.copytree(root, copy_root, ignore=_ignore, symlinks=True)
            for shared_env in (".venv", "node_modules"):
                orig_env = root / shared_env
                if orig_env.exists():
                    os.symlink(orig_env, copy_root / shared_env)

        _fresh_copy()
        path = copy_root / rel_file
        if not path.is_file() or path.resolve() != path:
            return False, None, "Cannot safely mutate the covered file in isolation."
        py_paths = [str(copy_root / "src")] if (copy_root / "src").is_dir() else []
        py_paths.append(str(copy_root))
        existing_py_path = os.environ.get("PYTHONPATH")
        if existing_py_path is not None and existing_py_path != "":
            py_paths.append(existing_py_path)
        bite_env = {
            "UV_NO_SYNC": "1",
            "UV_OFFLINE": "1",
            "PYTHONPATH": os.pathsep.join(py_paths),
        }
        control, detail = run_checker_command(
            copy_root,
            target.command,
            timeout_seconds=target.timeout_seconds,
            extra_env=bite_env,
        )
        if control != 0:
            return False, None, f"Unmodified copy failed (exit {control}): {detail}"
        # Keep the working directory identical while discarding control artifacts.
        shutil.rmtree(copy_root)
        _fresh_copy()
        if not path.is_file() or path.resolve() != path:
            return False, None, "Checker changed the covered path."
        atomic_write_text(path, mutated_text)
        status, detail = run_checker_command(
            copy_root,
            target.command,
            timeout_seconds=target.timeout_seconds,
            extra_env=bite_env,
        )
        if status not in (0, 1):
            return True, None, f"Mutation result inconclusive (exit {status}): {detail}"
        return True, status == 1, detail
