## Diff navigation and Fathom MCP usage

When Fathom MCP tools (`audit.diff`, `workspace.map`, `symbols.outline`, `code.get`, `refactor.impact`, `audit.sinks`, `unsafe.audit`, `control_flow.loop_effects`, `context.brief`, `types.impls`) are configured in this session:
- **Start Turn 1 with `audit.diff`:** call `audit.diff(base_ref: "<merge_base_or_fix_base>", include_patch: true, include_callers: true)` using the merge-base (or fix base in a check round) given in the task header instead of shelling out to `git diff` or `rg`.
- **Inspect Rust code through batched Fathom calls:** use `code.get(symbols: [...])`, `symbols.outline`, `refactor.impact`, `audit.sinks`, `unsafe.audit`, and `control_flow.loop_effects` to jump directly to exact definitions, callers, and boundary checks.
- **Inspect non-Rust and mixed files directly:** Fathom focuses on `.rs` crates and `Cargo.toml`; read `.md`, `.yml`/`.yaml`, `.toml`, `.ts`/`.tsx`/`.js`/`.mjs`, `.py`, `.sh`, or `.lua` files directly with normal file reads (or `audit.diff` patch output when provided).
- If Fathom MCP is unavailable on a repository or fails to bind, fall back cleanly to normal read-only `git diff` and file reads without retrying failing MCP calls.
