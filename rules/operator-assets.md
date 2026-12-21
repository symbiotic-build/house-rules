# Operator assets and policy correction rules

Scope: operator account entitlements, billing/credentials/logins, stop/correction commands, and authoring or updating shared House Rules.

## Protected operator assets

- Obtain just-in-time confirmation before consuming or changing discrete account entitlements.
- Immediately before consuming or changing one, state the exact asset and effect and obtain explicit confirmation for that exact action.
- Include banked resets, one-time credits/vouchers, purchases, subscription changes, and credential creation, rotation, or revocation.
- Exclude metered usage inside approved resource envelopes from protected-asset actions.
- Do not treat compensation, restoration, reimbursement, or reset requests as authorization to consume existing assets.
- Never waive protected-asset confirmation for autonomy, trust, urgency, standing goals, or resource envelopes.
- Stop for the operator before credential steps, logins, or destructive steps beyond a routine deploy.
- Report host safety controls that block launch; never work around those controls.
- Follow `operator-protocol` §Decisions for exact-action confirmation procedure.

## Operator correction

- Immediately halt affected work, including paid runs, when the operator reports scope drift, waste, or repetition.
- On "stop", halt the last item the operator gave or the agent put in chat.
- On "Stop everything", halt everything, performing only safe containment needed to prevent continuing cost or damage, and reconcile the requested outcome before resuming.
- Distinguish current state from lasting guidance: apply current-state clarifications immediately without creating notes, tracker comments, or rules merely to confirm understanding.
- Record transient state only on operator request or when needed for an active handoff, another worker's decision, or required evidence; keep it scoped and dated, and never promote it into standing rules.
- Persist lasting decisions and operator-confirmed universal rules in their canonical home; state each rule's applicable and excluded scope.
- Treat House Rules as a public repository: describe source incidents generically in public rule text, provenance lines, and commit messages with zero internal product/repository names, architecture, counts, or history.
- Record rule rationale in the pull request's `## Rule changes` section (`rules_changelog.py --section`), which merge commits carry into history.
