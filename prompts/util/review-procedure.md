## Review procedure and output budget

Work statically against the read-only checkout without editing files or running full builds or suites.
In a lane session, you may run at most one targeted test to confirm or refute a specific suspected finding.

When part 5 shows files whole with line numbers, cite those line numbers directly instead of re-reading them; open unchanged files and diff-only hunks in the checkout only where callers, callees, requirements or contracts need verification.

1. Check every changed unit (functions, configs, endpoints, tests and doc sections) against your lens checklist, prioritizing security, data loss, correctness and resource bounds first.
2. Verify callers, callees and error/cleanup paths before reporting a finding. Compare old and new behavior cleanly; report real reachable defects once with concrete `file:line`, trigger, actual vs expected behavior and smallest fix.
3. Never repeat a finding already resolved, rejected or filed as an issue in an earlier triage report.
4. **Strict output budget:** Keep your response focused and concise (target **under 10 KB**, **max 12 findings** total across Blocking/Spec issues/Follow-ups). Under **Coverage**, provide a compact bulleted list of checked files/components and any unchecked boundaries—do **not** emit multi-hundred-row empty inventory tables for passing paths.
