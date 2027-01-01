# Big-3 Synthesis & Disposition Ledger Template

Record every Big-3 round using this single ledger. Omit optional sections only if empty; never omit Sections 1, 2, or 5.

---

```markdown
# {{DELIVERABLE_NAME}} — Big-3 Synthesis (Round {{N}})

- **Date:** {{YYYY-MM-DD}}
- **Topology:** {{Parallel Blind Cross-Check | Sequential Adversarial Hardening}}
- **Roster Status:** {{Verified Big-3 (3 distinct families, all receipts verified) | Unverified 3-Family Review (3 distinct families participated; >=1 verification criterion unmet) | 2-Family Review (missing: X) | Security-Routed 2-Family Review (missing: X) | Security-Routed Verified Big-3 | Security-Routed Unverified 3-Family Review}}
- **Evidence Snapshot:** {{COMMIT_SHA_OR_FROZEN_DIR}}
- **`evidence_set_digest`:** `{{sha256 of UTF-8 LF manifest (<sha256>  <posix_rel_path>\n, sorted by path bytes, saved beside ledger and self-excluded)}}`
- **`tool_manifest_digest`:** `{{sha256 of verified active-tool manifest, or mcp-skills.lock with zero-drift refresh proof, else unavailable (drift: ... | unverified)}}`
- **`policy_revision`:** `{{House Rules commit SHA / ruleset revision (+ local policy revision if used)}}`
- **`coverage_gaps`:** {{none (required for Verified Big-3) | explicit list of unread files, failed reads, incomplete verification, truncated outputs, or unverified active tool sources required for agreed scope}}

## 1. Model Execution Receipts (Requested vs Observed)

| Role | Family | Requested Model / Effort | Observed Executed Model ID | Verification Source | Read-Only Check | Coverage Proof | Saved Review |
|---|---|---|---|---|---|---|---|
| Lead (A) | {{Family A}} | `{{req-a}}` | `{{obs-a or unavailable}}` | {{session/API/log}} | Orchestrator | {{scope}} | {{draft link}} |
| Reviewer (B) | {{Family B}} | `{{req-b}}` | `{{obs-b or unavailable}}` | {{session/API/log}} | {{verified ro or manual}} | {{N files, 0 err}} | {{review link}} |
| Reviewer (C) | {{Family C}} | `{{req-c}}` | `{{obs-c or unavailable}}` | {{session/API/log}} | {{verified ro or manual}} | {{N files, 0 err}} | {{review link}} |

*(Record family participation separately from verification status. Use `Verified Big-3` only when three distinct families participated, all three executed model IDs are verified, read-only enforcement held, and zero failed reads or error outputs occurred. Use `Unverified 3-Family Review` whenever three distinct families participated but any `Verified Big-3` criterion failed — such as an unavailable/manual model ID on any role, a failed read, or an error output — and record the exact gap in the table columns above.)*

## 2. Reconciled Verdict

> **{{GO | CONDITIONAL GO | HOLD}}** — {{1-2 sentence plain-English bottom line. Never mark GO if any Confirmed Blocking finding remains unresolved; mark HOLD when pausing for a pending decision outside lead authority or when any Confirmed Blocking finding remains unresolved at the round cap.}}

## 3. Factual Self-Corrections to Lead Draft

*(Omit if none.)*
1. **{{Claim in draft}}** -> Corrected by {{Family}}: {{verified fact + file:line}}.

## 4. Design Disagreements & Confirmed Design Blockers Resolved

*(Omit if none.)*

| Topic | Lead (v1) | Family B | Family C | **Lead Decision & Rationale** |
|---|---|---|---|---|
| {{Topic}} | {{pos}} | {{pos}} | {{pos}} | **{{chosen option}}** — {{why}} |

## 5. Complete Finding Disposition Ledger (100% Traceable)

Use collision-free IDs: `R<round>-<family>-<n>` (for example `R1-B-1`). Record blocking status (`Blocking` / `Non-blocking`) separately from shared priority (`P0`–`P3`, per [rules/priority-labels.md](../../../rules/priority-labels.md)). Lead must directly verify the exact citation for every `Blocking` and `P1` finding (blocking or non-blocking) before acting on or integrating it; for failure-scenario blockers, also verify a real-use trigger, and route confirmed design blockers about the mechanism itself to a lead decision (Section 4 or Section 6).

| ID | Original ID | Blocking | Priority | Summary & Exact Citation | Lead Verification Check (`Confirmed` / `Refuted` / `Open Question`) | Disposition (`Integrated` / `Lead Decision` / `Modified` / `Deferred` / `Rejected`) | Resolution Location or Rationale |
|---|---|---|---|---|---|---|---|
| `R1-B-1` | `B-1` | Blocking | P1 | {{summary + file:line}} | Confirmed | Integrated | `{{file#section}}` |
| `R1-C-1` | `NB-1` | Non-blocking | P1 | {{summary + file:line}} | Confirmed | Deferred | {{proposed fix + milestone + why non-blocking}} |

## 6. Escalations / Decisions for User (Only If Outside Lead Authority or Cap Reached)

*(Omit if all Confirmed Blocking findings are resolved within existing authority.)*

1. **{{Decision or Unresolved Confirmed Blocker at Cap}}**
   - **Options:** 1. (Recommended) ... / 2. ...
   - **Trade-off:** ...
```
