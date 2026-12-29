# Big-3 Loop — Local Adapter Template

Copy this file to `local-adapter.md` beside `SKILL.md` (or in your private/local skill overlay) and fill in the **three distinct frontier model families** and tools available in your environment. Keep machine paths, account names, and private routing rules in your local copy — do not commit personal config to a public repository.

## 1. Roster (Three Distinct Model Families)

Choose three different model families so reviewers do not share the same blindspots. Examples include any mix of Anthropic Claude, OpenAI GPT/Codex, Google Gemini, DeepSeek, Qwen, Kimi, Grok, Mistral, or Llama-family models.

| Slot | Model Family | Provider / CLI / Web Client | Default Model & Effort | Read-Only Mode |
|---|---|---|---|---|
| **Family A (Lead)** | `<e.g. your active coding agent>` | `<e.g. IDE agent / CLI>` | `<model + effort>` | Orchestrator |
| **Family B (Reviewer)** | `<distinct family #2>` | `<CLI or manual web chat>` | `<model + effort>` | `<exact read-only flag or manual>` |
| **Family C (Reviewer)** | `<distinct family #3>` | `<CLI or manual web chat>` | `<model + effort>` | `<exact read-only flag or manual>` |

*Only have two distinct families?* Leave Family C as `unavailable` and label synthesis outputs **2-Family Review (missing: Family C)** — never claim a verified Big-3 review with two families or two runs of the same family.

## 2. Evidence-Sharing Hygiene & Read-Only Reviewer Commands

Before handing any frozen evidence to an external CLI or manual web chat, follow [rules/core.md §Security](../../../rules/core.md#security): redact secrets and diagnostics at capture, share only sanitized extracts, and obtain an explicit operator decision before sending sensitive non-credential data outside approved local storage.

*(Skip the CLI command blocks below if you use manual handoff.)*

Fill in the exact read-only command you use to invoke each external reviewer CLI on a sanitized, approved frozen evidence folder `$EVIDENCE_DIR` with a prompt file `$PROMPT_FILE`, writing output outside `$EVIDENCE_DIR` (for example `$RUN_DIR/reviews/`).

### Family B Command
```sh
# Replace with your read-only CLI invocation for Family B.
# Ensure external plugins/MCP servers/write tools are disabled and output goes outside $EVIDENCE_DIR.
<family-b-cli> --read-only --prompt-file "$PROMPT_FILE" > "$RUN_DIR/reviews/family-b-r1.md"
```

### Family C Command
```sh
# Replace with your read-only CLI invocation for Family C.
<family-c-cli> --read-only --prompt-file "$PROMPT_FILE" > "$RUN_DIR/reviews/family-c-r1.md"
```

## 3. Receipt Verification (Requested vs Observed Model ID)

Record how to confirm the model that actually ran (rather than trusting CLI flags alone):

- **Family A (Lead) receipt source:** `<e.g. session JSONL/log, API response metadata field, or "manual (unverified by local log)">`
- **Family B receipt source:** `<e.g. JSON response metadata field, CLI startup banner, or "manual (unverified by local log)">`
- **Family C receipt source:** `<e.g. JSON response metadata field, CLI startup banner, or "manual (unverified by local log)">`

## 4. Restricted-Domain / Security Routing (Fail Closed)

If your organization restricts vulnerability hunting, CVE triage, exploit proofs, or fault-injection traces to specific approved models or tiers, declare them here:

- **Authorized security models:** `<list approved models/tiers, or "none configured — stop and escalate">`
- **Prohibited models for restricted artifacts:** `<list models that must never see restricted files>`
- **Fail-closed rule:** If no authorized model is configured or verified, stop and escalate to the user instead of falling back to general reviewers.
