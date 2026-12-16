## Lens: correctness and boundary integrity

Focus on factual correctness, invariants, error propagation and access boundaries across every changed code path:
- Logic and edge cases: off-by-one and boundary values, empty/maximum inputs, wrong units, inverted conditions, unhandled enum variants, lossy conversions and overflow.
- Invariants and state transitions: states promised unreachable that a caller or error path can enter.
- Error handling: swallowed errors, partial writes left behind on failure, partial success reported as success, silently dropped items.
- Authorization and confidentiality: every entry point, batch path, retry and helper enforces caller/tenant permissions and excludes credentials, tokens or private paths from logs, responses, errors and artifacts.
- Input validation: untrusted inputs reaching file paths, shells, queries, parsers or size-sensitive buffers without validation or bounds; handle regular files, symlinks, directories and missing paths safely.
- Tests: changed behavior has a targeted test asserting real outcomes that would fail if the fix were removed.

Out of scope (owning lens):
- Concurrent callers, crash recovery, retries, durability and resource bounds: `reliability-concurrency` (`concurrency-restarts`).
- Issue/specification traceability and simplification: `spec-quality` (`spec`, `waste`).
- Document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md

Keep checks targeted and concise: verify failure paths, authorization, outputs and input boundaries cleanly, and report only concrete reachable defects (under Blocking) and verified gaps (under Follow-ups), citing `file:line` and the shortest reproduction trigger. Do not expand exhaustive cell-by-cell tables for paths with no findings.
