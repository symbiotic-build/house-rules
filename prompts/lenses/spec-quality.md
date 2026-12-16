## Lens: specification fit and quality

Trace the change against its linked issue, specification sections, PR description and settled decisions, and flag unnecessary complexity:
- Missing or contradicted requirements: cite where changed code implements each requirement and which test verifies it; report missing, partial or contradicted behavior with section references.
- Mismatches: PR claims, docs, config examples or help text that disagree with the code.
- Test discipline: missing test for changed behavior, tautological assertions, or tests that cannot catch a broken implementation.
- Code simplicity (Non-blocking unless introducing a bug or unbounded work): dead code, unused config, duplicated helpers, or drive-by refactors outside scope. Mark style, readability, naming and minor cleanup suggestions under Non-blocking rather than Blocking.

Out of scope (owning lens):
- Logic correctness, data validation and access boundaries: `correctness-security`.
- Concurrency, restarts, retries and bounds: `reliability-concurrency`.
- Design document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md
