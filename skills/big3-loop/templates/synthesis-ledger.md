# Big-3 Synthesis & Disposition Ledger Template

Record every Big-3 round using this single ledger. Omit optional sections only if empty; never omit Sections 1, 2, or 5.

---

```markdown
# {{DELIVERABLE_NAME}} — Big-3 Synthesis (Round {{N}})

- **Date:** {{YYYY-MM-DD}}
- **Topology:** {{Parallel Blind Cross-Check | Sequential Adversarial Hardening}}
- **Roster Status:** {{Verified Big-3 (3 distinct families, all model IDs verified) | Unverified 3-Family Review (3 distinct families participated; >=1 model ID unavailable/manual) | 2-Family Review (missing: X) | Security-Routed Review}}
- **Evidence Snapshot:** {{COMMIT_SHA_OR_FROZEN_DIR}}

## 1. Model Execution Receipts (Requested vs Observed)

| Role | Family | Requested Model / Effort | Observed Executed Model ID | Verification Source | Read-Only Check | Coverage Proof | Saved Review |
|---|---|---|---|---|---|---|---|
| Lead (A) | {{Family A}} | `{{req-a}}` | `{{obs-a or unavailable}}` | {{session/API/log}} | Orchestrator | {{scope}} | {{draft link}} |
| Reviewer (B) | {{Family B}} | `{{req-b}}` | `{{obs-b or unavailable}}` | {{session/API/log}} | {{verified ro or manual}} | {{N files, 0 err}} | {{review link}} |
| Reviewer (C) | {{Family C}} | `{{req-c}}` | `{{obs-c or unavailable}}` | {{session/API/log}} | {{verified ro or manual}} | {{N files, 0 err}} | {{review link}} |

*(Record family participation separately from model-ID verification. Use `Verified Big-3` only when all three distinct families have verified executed model IDs and zero failed reads or error outputs; use `Unverified 3-Family Review` when all three families participated via manual handoff or a tool that does not expose executed model IDs.)*

## 2. Reconciled Verdict

> **{{GO | CONDITIONAL GO | HOLD}}** — {{1-2 sentence plain-English bottom line. Never mark GO if any Confirmed Blocking finding remains unresolved.}}

## 3. Factual Self-Corrections to Lead Draft

*(Omit if none.)*
1. **{{Claim in draft}}** -> Corrected by {{Family}}: {{verified fact + file:line}}.

## 4. Design Disagreements Resolved

*(Omit if none.)*

| Topic | Lead (v1) | Family B | Family C | **Decision & Rationale** |
|---|---|---|---|---|
| {{Topic}} | {{pos}} | {{pos}} | {{pos}} | **{{chosen option}}** — {{why}} |

## 5. Complete Finding Disposition Ledger (100% Traceable)

Use collision-free IDs: `R<round>-<family>-<n>` (for example `R1-B-1`). Record blocking status (`Blocking` / `Non-blocking`) separately from shared priority (`P0`–`P3`, per [rules/priority-labels.md](../../../rules/priority-labels.md)). Lead must directly verify both the citation and a real-use trigger for every `Blocking` finding before integration.

| ID | Original ID | Blocking | Priority | Summary & Exact Citation | Lead Citation & Trigger Check (`Confirmed` / `Refuted` / `Open Question`) | Disposition (`Integrated` / `Modified` / `Deferred` / `Rejected`) | Resolution Location or Rationale |
|---|---|---|---|---|---|---|---|
| `R1-B-1` | `B-1` | Blocking | P1 | {{summary + file:line}} | Confirmed | Integrated | `{{file#section}}` |
| `R1-C-1` | `NB-1` | Non-blocking | P2 | {{summary + file:line}} | Confirmed | Deferred | {{milestone + why non-blocking}} |

## 6. Escalations / Decisions for User (Only If Outside Lead Authority or Cap Reached)

*(Omit if all Confirmed Blocking findings are resolved within existing authority.)*

1. **{{Decision or Unresolved Confirmed Blocker at Cap}}**
   - **Options:** 1. (Recommended) ... / 2. ...
   - **Trade-off:** ...
```
