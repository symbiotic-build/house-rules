# Session context and repository bootstrap rules

Scope: interactive sessions and repository-scoped tracked workflows (when working in a managed repository or tracked project). Skip only on standalone questions or audits that do not need workspace context.

## Terms

- The tracker is the organization/repository-defined work-management system.
- A work item is one tracked unit of work, defaulting to a work branch and its issue.
- The bible is the repository's `.agents/rules.md`, including settled local decisions, execution choices, repository rules and overrides.
- The repository's `AGENTS.md` points to it.
- Edit or prune bible entries only with the change explained in the commit.
- A campaign ledger is a long-running goal’s tried, result, and verdict record.
- A handoff is the immutable continuation record.
- CI means continuous integration.
- UI means user interface.

## Session start

- When the bible (`.agents/rules.md`) or `CONTEXT.md` exists in the repository, read it first at session start (reading the bible before `CONTEXT.md` when both are present); never search for nonexistent context files on external or unmanaged repositories.
- Then read the tracker board, followed by your work item's state and latest handoff, defaulting to the project board.
- Read subsystem `CONTEXT.md` and `README.md` when present in the repository before modifying that subsystem or running an audit that depends on workspace context; never search for nonexistent files on repositories without them, and skip them on simple questions.
- Read context files that you do load fully.
- After any context reset, including a compaction, re-read the bible and any active campaign ledger when present, and reload the skills the current task uses.
- Follow `work-tracking` §Session loop: fetch, update, reconcile for tracker procedure.
- Follow `design-flow` §5 for feature reading order.

## Filing destinations

- Save settled decisions with continuing relevance and operator-confirmed rules in their proper home (`handoff-continuity` §Filing for destinations).
- Never leave settled decisions or findings only in chat.
- Never leave operator-confirmed rules only in chat.
- Save task decisions in the work item.
- Save durable repo-wide decisions in the bible when work closes.
- Save findings in the work item's record as they happen.
- Keep knowledge in repository documentation.
- Store only pointers in harness memory.
- Follow `rules/operator-assets.md` §Operator correction for current-state clarifications.
