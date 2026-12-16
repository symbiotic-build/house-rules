## Lens: reliability, concurrency and bounds

Focus on concurrent callers, failure recovery, durability and finite resource bounds:
- Concurrent paths: two callers, workers, processes or hosts running at once; check-then-act races, lost updates, lock order, shared state without ownership.
- Crash or restart mid-step: partial writes, temporary state left behind, unsafe recovery after interruption, durability ordering (write, fsync, rename).
- Retries and replay: duplicated side effects, idempotency keys, out-of-order events, stale reads used for state transitions, clock skew.
- Bounds and cleanup: memory, disk, file handles, processes, queue length, retry caps, timeouts and cost that grow without limit; cleanup on failure or cancellation.

Out of scope (owning lens):
- Sequential logic, authorization and data validation: `correctness-security`.
- Specification traceability and simplification: `spec-quality`.
- Design document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md
