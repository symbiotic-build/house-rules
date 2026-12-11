# INDEX.md — Universal

House Rules provides shared operating rules and task-specific skills.
This file is its index.

- Repository instructions and explicit operator choices override House Rules when they conflict.
- Both stay subject to the host instruction hierarchy, permissions, access, and approval controls.
- A repository override may tighten or loosen any House Rules rule, including a security rule, and names the rule it changes.

## Always load

At session start and after every reset or compaction, load this compact invariant card first:

- [Tier-0 rules](rules/tier0.md)

## Load when the task needs it

- Core workspace conventions, session-start reading order, and protected-asset rules: load [core rules](rules/core.md).
- Outcome classification, resource envelopes, and three-occurrence reassessment: load [outcome rules](rules/outcome.md).
- Delivery scope, trackers, CI, and handoff continuity: load [delivery rules](rules/delivery.md).
- Full writing style, claim labels, and pre-send checks: load [writing rules](rules/writing.md).
- Operator documents, path linking, and formal multi-choice question formatting: load [session writing rules](rules/session-writing.md).
- Git branch, commit, and safety rules: load [Git rules](rules/git.md).
- Finding priority definitions (`P0`–`P3`): load [priority labels](rules/priority-labels.md).
- Artifact paths, naming, or placement: load [STRUCTURE.md](STRUCTURE.md).
- Project or stack defaults: load [PREFERENCES.md](PREFERENCES.md).
- Parallel agents, lanes, workflows, background jobs, or builds and tests on a shared machine: load [agent-lanes](skills/agent-lanes/SKILL.md).
- Evidence-based audit or due-diligence reports: load [audit-report-authoring](skills/audit-report-authoring/SKILL.md).
- Comparative benchmarks, evaluations, A/B tests, or tuning sweeps: load [bench-discipline](skills/bench-discipline/SKILL.md).
- CI build time, cost, caching, or scheduling work: load [ci-build-optimization](skills/ci-build-optimization/SKILL.md).
- Choices needing operator input, decisions, or explanations: load [decision-brief](skills/decision-brief/SKILL.md).
- Design decisions, components, refactors, specs, or architecture reviews: load [design-canon](skills/design-canon/SKILL.md).
- Features, design documents, prototypes, spikes, or feature closeout: load [design-flow](skills/design-flow/SKILL.md).
- New or changed benchmark, evaluation, A/B test, or tuning plans: load [experiment-planning](skills/experiment-planning/SKILL.md).
- Concrete failures, regressions, incorrect results, or unexpected performance: load [failure-forensics](skills/failure-forensics/SKILL.md).
- Ambiguous work, specs, agent prompts, surprising output, or significant merges: load [finding-unknowns](skills/finding-unknowns/SKILL.md).
- Autonomous iteration toward an explicit target or acceptance checklist: load [goal-loop](skills/goal-loop/SKILL.md).
- Compaction, session end, continuation, handover, or durable external runs: load [handoff-continuity](skills/handoff-continuity/SKILL.md).
- Status, steering, progress on long-running work, or decision escalation: load [operator-protocol](skills/operator-protocol/SKILL.md).
- Any operator-facing text: load [operator-writing](skills/operator-writing/SKILL.md).
- Push preparation, review rounds, review fixes, or PR merges: load [pr-ready](skills/pr-ready/SKILL.md).
- New projects or deliberate reconsideration of project foundations: load [project-bootstrap](skills/project-bootstrap/SKILL.md).
- Assumptions, causal claims, or verification needing deliberate checkpoints: load [reasoning-moves](skills/reasoning-moves/SKILL.md).
- Installing or checking repository checks in a clone, or a refused commit or push: load [repository-checks](skills/repository-checks/SKILL.md).
- Writing, fixing or reviewing code that stays, in any language: load [code canon](prompts/skills/code-canon.md).
- Rust implementation, crate scaffolding, or structured verification loops: load [rust-canon](skills/rust-canon/SKILL.md).
- Writing or reviewing specs, design documents, or system maps: load [spec-writing](skills/spec-writing/SKILL.md).
- Specifications, design documents, or their agent context: load [specification rules](rules/specifications.md).
- Dependency defects, upstream reports or fixes, or maintainer feedback: load [upstream-contribution](skills/upstream-contribution/SKILL.md).
- Creating, claiming, handing off, closing, coordinating, or checking tracked work: load [work-tracking](skills/work-tracking/SKILL.md).
