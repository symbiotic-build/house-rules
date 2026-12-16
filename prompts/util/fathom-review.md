## Diff navigation and Fathom MCP usage

When Fathom MCP tools (`audit.diff`, `context.brief`, `workspace.map`, `symbols.outline`, `code.get`, `types.impls`, `refactor.impact`, `audit.sinks`, `unsafe.audit`, `control_flow.loop_effects`, `code.search`, plus `audit.taint` / `calls.list` / `perf.bloat` in full/MIR mode) are available (`--auto-bind --output text`, or `--config <admitted.json> --root .` when pre-indexed MIR is mounted):
- **Turn-1 Parallel Radars (match your lens, skip full-repo sweeps):**
  - Every lens starts with `audit.diff(base_ref: "<merge_base_or_fix_base>", head_ref: "<head_sha>", include_patch: false)` + `context.brief(paths: [<changed_files>])` (gathers sibling guard outliers, `[raw_store_bypass]`, field writers, direct callers/callees, and focal source in 1 call).
  - `correctness-security`: pair with `unsafe.audit(paths: [<changed_files>])` + `audit.sinks(paths: [<changed_files>])` (+ `audit.taint` when MIR mode is active).
  - `reliability-concurrency`: pair with `control_flow.loop_effects(paths: [<changed_files>])` (+ `calls.list(depth: 1..4)` when full MIR toolset is active).
  - `spec-quality`: pair with `types.impls(names: [...], include_tests: true)` + `refactor.impact(symbol, include_tests: true)` + `symbols.outline(paths: [...], pub_only: true, include_docs: true)`.
  - Unfamiliar crate/repo: add `workspace.map(max_tokens: 1200)` once.
- **Turn-2 Batched Pinpoint Reads:**
  - Batch up to 16 `symbols` or `ranges` (`ranges: [{path, start_line, end_line}]`, never `"range"` string) in `code.get` to inspect flagged lines (`>220L` auto-skeletons; pass `view: "full"` only when needed; paginate `next_cursor` rather than switching to `rg`).
  - Parameter hygiene: on `unsafe.audit` only pass `crate_name`, `include_tests`, `paths` (never `limit`); on `code.search` pass `pattern`/`patterns`/`path`/`include_tests`/`cursor` (never `limit`/`max_matches`); never pass `include_callers` to `audit.diff`.
- **Non-Rust & Mixed Files:** Fathom Wave 12 `audit.diff` and `workspace.map` already scan mixed `.ts`/`.py`/`.go`/`.sql`/`.sh`/`.yaml`/`.toml` files; read exact non-Rust hunks or config files directly only when line verification is needed.
- **Anti-Reread & Stop-and-Synthesize:** When a radar reports `COVERAGE: 100%` without truncation caveats, do not re-grep or re-read clean files. Check `gaps`/`unknowns` honestly (source-only vs `compiler_mir`). Once core findings have verified workspace-relative `path:line` anchors (typically 3–6 tool turns), stop exploring and write your verdict immediately.
- If Fathom MCP is unavailable on a repository or fails to bind, fall back cleanly to read-only `git diff` and direct file reads without retrying failing MCP calls.
