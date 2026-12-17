---
name: goal-loop
description: Run autonomous iteration toward an explicit measurable target or acceptance checklist. Use when the operator sets such a target, including overnight work and "do not stop" mandates. The loop remains bound to the operator's outcome and approved resource envelope; a supporting subproblem cannot become the goal.
license: MIT
---

# Goal Loop

When a target is set (a score, acceptance checklist, "polished production ready", "until
conclusive"), the loop is the standing order inside the accepted outcome and resource
envelope. Status does not stop the loop, but a supporting subproblem never replaces its
target.

## Loop contract

1. **Ledger first.** Open or refresh the campaign's work item (a new claim record; skill
   `work-tracking`). Its definition
   holds the operator outcome, measurable target or acceptance checklist, current
   completion gap, approved resource envelope, allowed primary/supporting work categories,
   baseline with measured variance where applicable, and knob map with wired/tested
   status; its campaign ledger — attempt records on the campaign branch — holds the
   tried→result→verdict log. After a context reset,
   resume per skill `handoff-continuity` §Resuming.
2. **Cheap first.** Order the idea queue by cost (skill `bench-discipline` §Cost ladder).
   Promote to expensive runs only on cheap-tier wins.
3. **Iterate.** Test → forensics on misses → mechanism hypothesis → targeted fix → verify
   knob fired → measure vs noise floor → log verdict → next. Every cycle records which
   target or acceptance criterion moved. A supporting result counts only when it changes
   the completion gap. Diagnostic targeted loops, never random knob hunting. Parallelize
   independent probes via skill `agent-lanes`.
4. **Checkpoint everything.** Every step resumable; overnight work must survive crashes and
   kills. An empty morning result from a checkpointed campaign is your failure, not fate.
5. **Status without stopping.** Emit status lines (skill `operator-protocol` §Progress) at milestones; keep
   money counters live. Surface hard failures immediately — a dead API or exhausted credits
   kills the loop loudly, never silently.
6. **Expand only along the binding gap.** Exhausting the approved idea queue may justify
   research or a new mechanism only when it addresses the current binding completion gap
   and remains inside the resource envelope. Otherwise propose the expansion and continue
   any available primary work. Claim a ceiling only with a quantified honest-noise-floor
   argument where metrics apply.

## Hard iteration (visual/quality targets without a numeric score)

When the goal is "match this reference" or "iterate until perfect":

- Store the reference artifact locally; **diff every iteration against it before
  reporting** — never claim "closer" without having looked.
- Log each attempt in the campaign ledger as tried → result → distance-to-goal. If a
  change moved away from the reference, revert before the next idea.
- Set an iteration budget inside the resource envelope (for example, after the approved
  number of attempts without convergence, stop patching and restart from a simpler base).
  Record the budget in the campaign issue body.
- When synthesis from a reference keeps failing: **replicate it 1:1 first** (same libs,
  same parameters, same scene), verify parity, then swap components one at a time.
- For parameter-tuning against human taste, build a calibration surface (sliders, knobs)
  and let the operator hand back values to persist as defaults — cheaper than twenty
  rounds of verbal "move it left".

## Stop or reassessment conditions

- Budget, credit, token, runtime, or round boundary reached (report exact spend + best next
  step before exceeding it).
- PR review convergence cap reached: follow the single completed-review round-counting,
  Round 3 reassessment stop (before pushing any fix that starts review round 4),
  authorization conditions for extra rounds 4–6 (unresolved Critical or High defects or
  explicit scope blockers), and Round 6 hard cap in
  [`pr-ready` §3](../pr-ready/SKILL.md#3-review-rounds). Never set an unbounded
  `"Warden APPROVE"` loop target, push past the applicable cap, or use `--force` to bypass
  caps; file remaining Medium or Low items as GitHub issues, document settled choices in
  PR `## Decisions`, and escalate or proceed under `pr-ready` §4.
- Credentials or an operator-only action required (name it precisely).
- Destructive/irreversible fork, or a genuine design fork → present options + recommendation.
- The third consecutive failure of the same class → three-occurrence reassessment
  (rules/outcome.md §Three-occurrence reassessment) before another attempt.
- Supporting work is consuming the critical path without changing the completion gap.
- Continuing requires a new work category or expansion of the resource envelope.
- Target reached → confirm with repeated runs sized per skill `bench-discipline`
  §Measurement and uncertainty, then full wrap-up: final score vs baseline, what moved
  the needle, what didn't, updated ledger, docs.

These conditions pause the affected loop, not unrelated primary work.

## Not stop conditions

Sub-step completion, "should I continue?", context pressure (write a handoff per skill
`handoff-continuity`; the loop continues in the successor session), a single failed
attempt, nightfall.
