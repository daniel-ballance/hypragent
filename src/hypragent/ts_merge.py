"""Idempotent `package.json` and `tsconfig.json` mergers for TypeScript projects."""

from __future__ import annotations

import re
from copy import deepcopy

from hypragent.config import Profile, WebFramework, detect_web_framework
from hypragent.fs import format_json, parse_jsonc_object

__all__ = [
    "detect_web_framework",
    "merge_package_json",
    "merge_tsconfig_json",
    "normalize_npm_name",
    "unscoped_bin_name",
]

_NPM_SEGMENT_RE = re.compile(r"[^a-z0-9._-]+")

_BASE_DEV_DEPS: dict[str, str] = {
    "@types/node": "^22.20.7",
    "fast-check": "^4.11.0",
    "knip": "^6.55.0",
    "oxfmt": "^0.82.0",
    "oxlint": "^1.97.0",
    "vite": "^8.4.2",
    "vitest": "^5.1.2",
}

_REACT_DEPS: dict[str, str] = {
    "react": "^19.3.1",
    "react-dom": "^19.3.1",
}

_REACT_DEV_DEPS: dict[str, str] = {
    "@types/react": "^19.3.3",
    "@types/react-dom": "^19.3.0",
    "@vitejs/plugin-react": "^6.3.1",
}

_SVELTE_DEV_DEPS: dict[str, str] = {
    "@sveltejs/vite-plugin-svelte": "^7.3.3",
    "svelte": "^5.60.2",
    "svelte-check": "^4.7.9",
}

_API_DEPS: dict[str, str] = {
    "@hono/node-server": "^2.1.11",
    "hono": "^5.0.0",
}

_LIB_DECL_BUILD_CMD = (
    "vite build && tsc --ignoreConfig --noEmit false --declaration "
    "--emitDeclarationOnly --module ESNext --moduleResolution bundler "
    "--target ES2023 --strict --skipLibCheck --outDir dist src/index.ts"
)


def normalize_npm_name(raw_name: str) -> str:
    """Normalize a raw directory or package name into a valid npm package name."""
    trimmed = raw_name.strip()
    if trimmed.startswith("@") and "/" in trimmed:
        scope, _, pkg = trimmed[1:].partition("/")
        clean_scope = _NPM_SEGMENT_RE.sub("-", scope.lower()).strip(".-")
        clean_pkg = _NPM_SEGMENT_RE.sub("-", pkg.lower()).strip(".-")
        if not clean_scope or not clean_pkg:
            raise ValueError(
                f"Cannot derive a valid npm package name from {raw_name!r}."
            )
        return f"@{clean_scope}/{clean_pkg}"
    cleaned = _NPM_SEGMENT_RE.sub("-", trimmed.lower()).strip(".-")
    if not cleaned:
        raise ValueError(f"Cannot derive a valid npm package name from {raw_name!r}.")
    return cleaned


def unscoped_bin_name(npm_name: str) -> str:
    """Return the valid npm `bin` command name (stripping any `@scope/` prefix)."""
    if npm_name.startswith("@") and "/" in npm_name:
        return npm_name.split("/", 1)[1]
    return npm_name


def _ensure_object(parent: dict[str, object], key: str) -> dict[str, object]:
    existing = parent.get(key)
    if existing is None:
        created: dict[str, object] = {}
        parent[key] = created
        return created
    if isinstance(existing, dict):
        normalized: dict[str, object] = {str(k): v for k, v in existing.items()}
        parent[key] = normalized
        return normalized
    raise ValueError(f"Expected JSON object at `{key}`.")


def _merge_missing_entries(
    target: dict[str, object],
    defaults: dict[str, str],
) -> None:
    for key in sorted(defaults):
        if key not in target:
            target[key] = defaults[key]


def _fmt_targets(
    framework: WebFramework | None,
    *,
    source_dir: str = "src",
    include_vite_config: bool = True,
) -> str:
    parts = [source_dir]
    if include_vite_config:
        parts.append("vite.config.ts")
    if framework == "svelte":
        parts.extend(["svelte.config.js", "index.html"])
    elif framework == "react":
        parts.append("index.html")
    return " ".join(parts)


def _default_scripts(
    *,
    profile: Profile,
    framework: WebFramework | None,
    standalone: bool,
    source_dir: str = "src",
    include_vite_config: bool = True,
) -> dict[str, str]:
    scripts: dict[str, str] = {}
    if framework is not None:
        scripts["dev"] = "vite"
    elif profile == "api":
        scripts["start"] = "node dist/server.js"
    targets = _fmt_targets(
        framework,
        source_dir=source_dir,
        include_vite_config=include_vite_config,
    )
    lint_targets = f"{source_dir} vite.config.ts" if include_vite_config else source_dir
    build_cmd = (
        _LIB_DECL_BUILD_CMD if framework is None and profile == "lib" else "vite build"
    )
    scripts.update(
        {
            "fmt": f"oxfmt --write {targets}",
            "fmt:check": f"oxfmt --check {targets}",
            "lint": (
                "oxlint --deny-warnings "
                "-D typescript/no-explicit-any "
                "-D typescript/ban-ts-comment "
                f"{lint_targets}"
            ),
            "check": (
                "svelte-check --tsconfig ./tsconfig.json"
                if framework == "svelte"
                else "tsc --noEmit"
            ),
            "deadcode": "knip",
            "test": "vitest run",
            "build": build_cmd,
        }
    )
    if standalone:
        scripts["md:fmt"] = "rumdl fmt --disable MD013 ."
        scripts["md:check"] = "rumdl check --disable MD013 ."
    return scripts


def _default_knip_config(
    *,
    framework: WebFramework | None,
    source_dir: str = "src",
) -> dict[str, object]:
    if framework == "react":
        return {
            "entry": [f"{source_dir}/main.tsx"],
            "project": [f"{source_dir}/**/*.{{ts,tsx}}"],
        }
    if framework == "svelte":
        return {
            "entry": [f"{source_dir}/main.ts"],
            "project": [f"{source_dir}/**/*.{{ts,svelte}}"],
        }
    return {
        "project": [f"{source_dir}/**/*.ts"],
    }


def _desired_dependencies(
    *,
    profile: Profile,
    framework: WebFramework | None,
) -> dict[str, str]:
    if framework == "react":
        return dict(_REACT_DEPS)
    if framework is None and profile == "api":
        return dict(_API_DEPS)
    return {}


def _seed_ts_starter_stages(
    hypr: dict[str, object],
    *,
    project_name: str,
    profile: Profile,
    framework: WebFramework | None,
    source_dir: str,
) -> None:
    if framework in {"react", "svelte"}:
        hypr.setdefault(
            "boundaries",
            {
                "forbid_imports": [
                    {
                        "from": f"{source_dir}/lib",
                        "forbid": ["react", "react-dom", "svelte"],
                    }
                ]
            },
        )
        return
    if profile == "api":
        hypr.setdefault(
            "boundaries",
            {
                "forbid_imports": [
                    {
                        "from": f"{source_dir}/api.ts",
                        "forbid": ["@hono/node-server"],
                    }
                ]
            },
        )
        hypr.setdefault(
            "live",
            {
                "targets": [
                    {
                        "name": "api-health",
                        "kind": "api",
                        "command": [
                            "node",
                            "dist/server.js",
                            "--host",
                            "127.0.0.1",
                            "--port",
                            "{port}",
                        ],
                        "ready_url": "http://127.0.0.1:{port}/health",
                        "expect_status": 200,
                        "expect_stdout_exact": '{"status":"ok"}',
                        "tier": "tier2",
                    }
                ]
            },
        )
    elif profile == "cli":
        bin_cmd = unscoped_bin_name(project_name)
        hypr.setdefault(
            "live",
            {
                "targets": [
                    {
                        "name": "cli-version",
                        "kind": "cli",
                        "command": ["node", "dist/cli.js", "--version"],
                        "expect_stdout_exact": f"{bin_cmd} 0.1.0\n",
                        "tier": "tier2",
                    }
                ]
            },
        )


def _desired_dev_dependencies(
    *,
    framework: WebFramework | None,
    standalone: bool,
) -> dict[str, str]:
    dev_deps = dict(_BASE_DEV_DEPS)
    # svelte-check declares peerDependency `typescript: "^5.0.0 || ^6.0.0"`.
    dev_deps["typescript"] = "^6.0.3" if framework == "svelte" else "^7.0.2"
    if standalone:
        dev_deps["rumdl"] = "^0.4.1"
    if framework == "react":
        dev_deps.update(_REACT_DEV_DEPS)
    elif framework == "svelte":
        dev_deps.update(_SVELTE_DEV_DEPS)
    return dev_deps


def merge_package_json(
    raw_json: str,
    *,
    project_name: str,
    profile: Profile = "lib",
    framework: WebFramework | None = None,
    standalone: bool = True,
    source_dir: str = "src",
    include_vite_config: bool = True,
) -> str:
    """Merge strict hypragent TypeScript defaults into `package.json`."""
    is_new = not raw_json.strip()
    data = deepcopy(parse_jsonc_object(raw_json, "package.json"))
    data.setdefault("name", project_name)
    data.setdefault("version", "0.1.0")

    # Apply packaging defaults only on fresh manifests; never alter existing CJS
    # or publishable brownfield packages.
    if is_new:
        data.setdefault("type", "module")
        if framework is None and profile == "lib":
            data.setdefault("types", "./dist/index.d.ts")
            data.setdefault(
                "exports",
                {
                    ".": {
                        "types": "./dist/index.d.ts",
                        "import": "./dist/index.js",
                    }
                },
            )
            data.setdefault("files", ["dist"])
        else:
            data.setdefault("private", True)
        if framework is None and profile == "cli":
            data.setdefault("bin", {unscoped_bin_name(project_name): "./dist/cli.js"})
            data.setdefault("files", ["dist"])

    scripts = _ensure_object(data, "scripts")
    for key, command in _default_scripts(
        profile=profile,
        framework=framework,
        standalone=standalone,
        source_dir=source_dir,
        include_vite_config=include_vite_config,
    ).items():
        scripts.setdefault(key, command)

    runtime_deps = _desired_dependencies(profile=profile, framework=framework)
    if runtime_deps:
        deps_obj = _ensure_object(data, "dependencies")
        _merge_missing_entries(deps_obj, runtime_deps)

    dev_deps_obj = _ensure_object(data, "devDependencies")
    _merge_missing_entries(
        dev_deps_obj,
        _desired_dev_dependencies(framework=framework, standalone=standalone),
    )

    if "knip" not in data:
        data["knip"] = _default_knip_config(framework=framework, source_dir=source_dir)

    if standalone:
        hypr = _ensure_object(data, "hypragent")
        hypr.setdefault("stacks", ["typescript"])
        if framework is not None:
            hypr.setdefault("web_framework", framework)
        hypr_vscode = _ensure_object(hypr, "vscode")
        hypr_vscode.setdefault("sync", True)
        if is_new:
            _seed_ts_starter_stages(
                hypr,
                project_name=project_name,
                profile=profile,
                framework=framework,
                source_dir=source_dir,
            )

    return format_json(data)


def _tsconfig_defaults(
    *,
    framework: WebFramework | None,
    strict_only: bool,
) -> dict[str, object]:
    strict_defaults: dict[str, object] = {
        "strict": True,
        "noUncheckedIndexedAccess": True,
        "verbatimModuleSyntax": True,
        "noFallthroughCasesInSwitch": True,
        "noImplicitOverride": True,
    }
    if strict_only:
        return strict_defaults
    defaults: dict[str, object] = {
        "target": "ES2023",
        "module": "ESNext",
        "moduleResolution": "bundler",
        **strict_defaults,
        "isolatedModules": True,
        "noEmit": True,
        "skipLibCheck": True,
    }
    if framework is None:
        defaults["lib"] = ["ES2023"]
        defaults["types"] = ["node"]
        return defaults
    defaults["lib"] = ["ES2023", "DOM", "DOM.Iterable"]
    defaults["types"] = ["vite/client"]
    if framework == "react":
        defaults["jsx"] = "react-jsx"
    else:
        defaults["resolveJsonModule"] = True
    return defaults


def merge_tsconfig_json(
    raw_json: str,
    *,
    framework: WebFramework | None = None,
) -> str:
    """Merge strict TypeScript `compilerOptions` into `tsconfig.json`.

    Brownfield `tsconfig.json` files only receive missing strictness flags so
    existing `include`, `noEmit`, `module`, and build pipelines are preserved.
    """
    is_new = not raw_json.strip()
    data = deepcopy(parse_jsonc_object(raw_json, "tsconfig.json"))
    compiler = _ensure_object(data, "compilerOptions")
    strict_only = not is_new or isinstance(data.get("extends"), (str, list))

    for key, value in _tsconfig_defaults(
        framework=framework, strict_only=strict_only
    ).items():
        compiler.setdefault(key, value)

    if is_new:
        data["include"] = ["src", "vite.config.ts"]

    return format_json(data)
