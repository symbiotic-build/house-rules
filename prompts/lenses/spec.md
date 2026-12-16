## Lens: specification and requirements fit

Trace the change against its requirements: the linked issue, referenced specification sections, PR description, maintainer comments and settled decisions.
Look for:
- Each requirement and acceptance test: cite where changed code implements it and which test proves it; report missing, partial or contradicted requirements with their section or issue item.
- Claims in the PR description, commit messages or docs that the code does not perform, or docs/configs/help text that disagree with the code.
- Specification problems: silent, contradictory or infeasible requirements under Spec issues (blocking only when code faithfully implements a wrong requirement).

Out of scope (owning lens):
- Defects inside a correctly specified path: `correctness-security` and `reliability-concurrency` (`concurrency-restarts`).
- Simplicity and cleanup: `spec-quality` (`waste`).
- Document premise and readability: `design-spec`.

@rule house-rules:prompts/util/targeted-lens.md
@rule house-rules:prompts/util/review-procedure.md

Keep checks focused and concise; cite specific file:line evidence without generating exhaustive empty tables for unaffected cases.
