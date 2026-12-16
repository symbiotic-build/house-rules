## Lens: simplicity and waste

Look for dead code, unused configuration options, duplicated logic, speculative abstractions, drive-by refactors outside PR scope, and tests that guard no real behavior.
- Report minor style, naming, minor duplication, refactoring preferences or verbose docs under **Non-blocking**.
- Report **Blocking** only when waste leaves genuinely dead contradictory mechanisms, breaks test discipline, or causes a concrete measured cost defect.

Out of scope (owning lens):
- Whether the code is correct or has proper access boundaries: `correctness-security`.
- Concurrency, restarts, durability and bounds: `reliability-concurrency` (`concurrency-restarts`).
- Whether requirements are met: `spec-quality` (`spec`).
- Document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md
