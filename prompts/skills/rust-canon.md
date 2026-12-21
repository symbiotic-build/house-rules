Rust canon, applied together with the code canon whenever the change touches Rust code.
Every role that carries the code canon carries it. The scope lines of the code canon apply
here too: disposable code follows only its "Always" lines.

- No `unwrap()` in library code; tests may use it. Errors reach the caller.
- `thiserror` in libraries, `anyhow` only in binaries and never on hot paths.
- Public items carry `///` docs.
- Split large modules by concern (state, domain/layout, rendering/IO, tests) before they grow past ~1,000–1,500 lines, and place substantial unit test suites in sibling `tests.rs` submodules (`#[cfg(test)] mod tests;`). `rustc` partitions incremental dependencies and parallel LLVM codegen units (CGUs) along module boundaries, so monolith files defeat incremental rebuilds.
- Keep `crate-type = ["cdylib"]` (WASM, C/Python/Node FFI) in a thin entrypoint shim crate (`<product>-wasm`, `<product>-ffi`) over a pure `rlib` application crate so incremental `rlib` compilation and cache reuse stay fast.
- Async uses tokio; non-blocking and multi-threaded by default.
- Property and sequence tests use `proptest`; fuzzing uses `cargo-fuzz`.
- Experimental Cargo features default off, and output is byte-identical when they are off.
- Where the repository ships build or test scripts, use them instead of raw cargo commands.
- Zero warnings: `cargo fmt --check` and `cargo clippy -- -D warnings` pass on the
  changed crates. Local scope and build profiles follow Local builds (match the repository's
  existing or default profile instead of forcing `--release` over a debug cache unless CI,
  a benchmark, or an explicit release gate requires `--release`).
- Every `unsafe` block states and upholds its soundness invariant (`// SAFETY:`).
- Check `Send`/`Sync` bounds and ensure no lock guard is held across `.await`.
- Avoid panic-DoS and unbounded allocations on untrusted inputs; add `cargo-fuzz` targets
  for parsers handling untrusted data.
- Zeroize secrets and keys in memory (`Zeroize` / `ZeroizeOnDrop`) where applicable.
