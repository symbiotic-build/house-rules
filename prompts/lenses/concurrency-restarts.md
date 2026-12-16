## Lens: concurrency, restarts and bounds

Look for:
- Two at once: two callers, workers, processes or hosts running changed code at the same time; check-then-act races, lost updates, lock order, shared state without ownership.
- Crash or restart mid-step: partial writes, temporary files left behind, recovery trusting half-written state, write/fsync/rename durability ordering.
- Retries and replay: duplicated side effects, idempotency keys, out-of-order events, stale reads used for state decisions, clock skew.
- Bounds and cleanup: memory, disk, file handles, processes, queue length, retries, timeouts and cost that grow without a limit; cleanup on failure or cancellation that never deletes another job's resources.

Out of scope (owning lens):
- Wrong results on a single sequential path, authorization and confidentiality: `correctness-security`.
- Fit with the issue, specification and settled decisions: `spec-quality` (`spec`, `waste`).
- Document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md

Trace shared inputs, check-to-use gates, retries and resource bounds directly; report only concrete defects and coverage gaps concisely without multi-row empty tables for passing paths.
