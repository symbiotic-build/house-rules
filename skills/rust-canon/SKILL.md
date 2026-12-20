---
name: rust-canon
description: Rust implementation defaults and quality gates for workspace layout, dependencies, errors, configuration, and applicable model integrations. Use when writing Rust or scaffolding crates; general project stack selection belongs to project-bootstrap.
license: MIT
---

# Rust Canon

This skill applies after Rust is selected (stack choice: `PREFERENCES.md` in the installed
House Rules root). Its tooling choices are overridable defaults like the rest of House
Rules.

## Workspace

- Cargo workspace, crates prefixed `<product>-<name>`; edition 2024 for new crates.
- `rust-toolchain.toml` pinned and committed in every Rust repo; install Rust with rustup,
  not a system package manager.
- Feature gates for optional subsystems (`sqlite`, `http`, `cli`, `experimental-*`).
- Minimal dependencies — hand-roll small things before importing heavy deps. Household set: serde, serde_json,
  thiserror, anyhow, chrono, clap (derive), tokio, reqwest, rusqlite, axum, tracing.
- Split large modules by concern (state, domain/layout, rendering/IO, tests) before they grow past ~1,000–1,500 lines, and place substantial unit test suites in sibling `tests.rs` submodules (`#[cfg(test)] mod tests;`). `rustc` partitions incremental tracking and parallel LLVM codegen units (CGUs) along module boundaries.
- Keep `crate-type = ["cdylib"]` in a thin entrypoint shim crate (`<product>-wasm`, `<product>-ffi`) over a pure `rlib` application crate; putting `cdylib` directly on a large app crate degrades incremental `rlib` compilation and cache reuse.
- For large top-level app or UI crates rebuilt frequently under `--release`, set `[profile.release.package.<app>] codegen-units = 256` so incremental release LLVM codegen stays parallel; reserve lower CGUs for a dedicated release or benchmark profile only when measurements justify the compile time.

## Code rules

- Rust-specific code rules: [Rust canon](../../prompts/skills/rust-canon.md).
- Language-neutral code rules, including performance-sensitive paths and what disposable
  code may skip: [Code canon](../../prompts/skills/code-canon.md).
- Every worker role that carries the code canon also carries the Rust canon. A session
  writing Rust reads both before its first edit.
- Follow [Local builds](../../prompts/skills/local-builds.md) for build profiles. Reusing compiled outputs across gates, experimental Rust Forge incremental setup (`forge worktree seed`, `FORGE_STORE_VERIFY=1`, LLVM release parity), and persistent `FATHOM_CACHE_DIR` MIR snapshots: skill `ci-build-optimization`.

## Repo tooling

Repository build and test scripts encode repository law (scope checks, pinned flags) that
raw cargo silently violates; the Rust canon requires them. Local test scope: [Local builds](../../prompts/skills/local-builds.md). Git itself is used directly;
repo commit/push wrappers are retired.

## Gates

Full CI gate below; local worker scope: [Local builds](../../prompts/skills/local-builds.md).
Reviewer scope: [reviewer role](../../prompts/roles/reviewer.md).
Build profiles follow [Local builds](../../prompts/skills/local-builds.md). The no-PR-CI exception
lives in `pr-ready` §4.

```
cargo fmt --all --check
cargo clippy --release --workspace --all-targets -- -D warnings
cargo test --release --workspace --all-features --no-fail-fast
```

Zero warnings is the bar. The repo's architecture guard scripts, if any, run after
structural changes. Env-mutating tests use `#[serial(env)]`; test data follows
rules/core.md §Security. Fixtures are date-relative (no fixture rot).

## WASM and FFI builds

- Separate fast local iteration (`--dev` / `--fast`, incremental build without `wasm-opt`) from ship builds (`--release` / `--ship`, with `wasm-opt -O2`), and log per-phase timings (`cargo`, `wasm-bindgen`, `wasm-opt`) so the real bottleneck stays visible.
- Stage generated `.wasm`, `.js`, and binding outputs into a staging directory and atomically move them into the serving directory (`dist/`) so live dev servers never serve mismatched bindings and binaries.
- Do not set `strip = true` or `strip = "symbols"` in Cargo profiles consumed by `wasm-bindgen`: stripping drops the WASM `target_features` custom section before `wasm-bindgen` reads it. Let `wasm-opt` strip after `wasm-bindgen`.

## Config layering (default for Rust products)

```
built-in sane defaults → versioned TOML (profiles/presets) → env vars → CLI flags
```

- Per-product config crates — the same kit gets different settings per consuming product.
- Model/provider settings layer general → provider → provider-model (the shared
  configuration crate owns them); no blanket rpm/tpm defaults buried in code.
- Env-var tuning (ad-hoc `MYAPP_*` knobs) is for experiments, not a production artifact —
  promote proven knobs into typed config keys.
- Record config hash in run params; versioned prompts live in config, not code.

## Model stack policy

Apply this section only to components that actually use models; do not add a model stack.

- The settled model stack (embedder + dims, reranker, workhorse LLM, judge — with exact
  reasoning-effort levels per role) lives in the repo bible. Treat it as settled
  (rules/core.md prime rule 10); never substitute.
- Cheap/free-first: the cheapest model that clears the quality bar wins; report cost per
  run; no expensive models outside the approved standing or campaign resource envelope.
- Local inference and cloud egress: skill `design-canon` §Security & sovereignty.
- Inspect the configured credential provider without displaying values; credential
  storage and diagnostic capture follow rules/core.md §Security.

## Security

Rust-specific security checks (`// SAFETY:` soundness invariants, `Send`/`Sync` and locks across `.await`, panic-DoS and unbounded allocations, `cargo-fuzz` for untrusted parsers, and `Zeroize` / `ZeroizeOnDrop` for secrets) live in [Rust canon](../../prompts/skills/rust-canon.md).

## Storage

Follow `PREFERENCES.md` and the project's selected canonical store. Use `design-canon`
for derived-data boundaries. Preserve shipped data compatibility and recovery needs;
rebuild is appropriate only when the required canonical data and equivalence are known.
