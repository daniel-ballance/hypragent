# Rust + PyO3 + Maturin Golden Stack

Drop to Rust inside a Python project only when profiling proves a real CPU, memory, concurrency, or native-ecosystem bottleneck—never prematurely. When you do cross the FFI boundary, keep the seam narrow, strongly typed, and boring.

## Standard Library & Toolchain First

Rust's built-in toolchain already covers formatting, testing, and package management cleanly—don't layer competing wrappers on top of `cargo`, `rustfmt`, and `clippy`.

## Blessed Go-Tos

| Use case | Go-to | Avoid / Standardize Away From |
| --- | --- | --- |
| Python ↔ Rust build & bindings | `maturin` + `pyo3` | Cython, handwritten C extensions, `ctypes` glue |
| Linting & formatting | `clippy` (`-D warnings`) + `rustfmt` | Unchecked warnings or ad-hoc style |
| Fast test execution | `cargo test` / `cargo-nextest` | Slow serial integration harnesses |
| Property-based testing | `proptest` | Hand-rolled randomized loops |
| Dead code & unused dependencies | Rust `dead_code` lints + `cargo-machete` | Unused crates lingering in `Cargo.toml` |
| Dependency advisories & licenses | `cargo-deny` (or `cargo-audit`) | Unaudited transitive native crates |
| Error modeling | `thiserror` (libraries) | Stringly-typed `Result<T, String>` errors |
| Serialization | `serde` | Handwritten byte/JSON parsers unless profiling demands it |
| Micro-benchmarking | `divan` or `criterion` | Ad-hoc `Instant::now()` print loops |
| Targeted formal checking | `kani` (for critical `unsafe` / stateful / numeric kernels) | Hand-waving soundness on `unsafe` blocks |

## Rust / PyO3-Specific "What" Invariants

1. **Strict compiler & Clippy signal:**
   - Treat Clippy and `rustc` warnings as errors in gates (`-D warnings`).
   - Deny `unsafe_code` at the crate level unless explicitly scoped and documented with a `// SAFETY:` invariant at an unavoidable boundary.
   - Keep `Cargo.lock` committed for reproducible builds and audit native crates alongside Python deps.

2. **Narrow, typed Python ↔ Rust FFI seam:**
   - Expose a small, coarse-grained API across FFI rather than chattering back and forth per item (FFI call overhead erases Rust wins fast).
   - Ship accurate `.pyi` type stubs matching the compiled extension so `ty`, VS Code, and coding agents get exact static types across the boundary—and verify stub parity in tests.
   - Map Rust errors cleanly to typed Python exceptions (`PyValueError`, custom exception subclasses), never panicking across FFI.

3. **Respect the GIL and async event loops:**
   - Detach from the GIL (`py.detach(...)`) around CPU-heavy or blocking Rust work so Python threads and `asyncio` loops stay responsive.
   - Keep pure Rust core logic separate from the thin `#[pyfunction]` / `#[pyclass]` wrapper module so core algorithms can be tested and property-tested natively with `cargo test` without embedding Python.

4. **Portable builds & wheel hygiene:**
   - Prefer `abi3` stable ABI builds when features allow, reducing wheel-matrix churn across Python minor versions.
   - Keep `maturin develop` fast in local iteration and gate extension cold-import overhead alongside Python startup budgets.
