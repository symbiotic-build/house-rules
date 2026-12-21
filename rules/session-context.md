# Session context and repository bootstrap rules

Scope: interactive sessions and repository-scoped tracked workflows (when working in a managed repository or tracked project). Skip on read-only audits or standalone questions that do not need workspace state.

## Terms

- The tracker is the organization/repository-defined work-management system.
- A work item is one tracked unit of work, defaulting to a work branch and its issue.
- The bible is the repository's `.agents/rules.md`, including settled local decisions, execution choices, repository rules, and overrides.
- Edit or prune bible entries only with the change explained in the commit.
- A campaign ledger is a long-running goal's tried, result, and verdict record.
- A handoff is the immutable continuation record.
- CI means continuous integration.
- UI means user interface.

## Session start

- Check `.agents/rules.md` or `CONTEXT.md` only when present in the repository; never search for nonexistent context files on external or unmanaged repositories.
- Read an area's `CONTEXT.md` or `README.md` only when present and directly relevant to a planned edit; skip them on read-only audits, reviews, or simple questions.
- Read context files that you do load completely.
- In a tracked repository workflow, read the active tracker board, work item state, and latest handoff.
- After any context reset or compaction, re-read `.agents/rules.md` and any active campaign ledger when present, and reload task-relevant skills.
- Within a feature edit, read relevant specs/rules first, then touched entry points and callers, then existing tests.

## Filing destinations

- Save task decisions in the work item and findings in its record as they happen.
- Save durable repository-wide decisions in `.agents/rules.md` when work closes.
- Keep durable knowledge in repository documentation; store only pointers in harness memory.
- Follow `handoff-continuity` §Filing when writing handoffs, cleaning scratch lanes, or archiving runs.
