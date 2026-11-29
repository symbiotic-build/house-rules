# Client code-audit report template

Use this template for a standalone client code audit of one repository at one commit.
The operator is the accountable human who verifies every finding with the
[verifier checklist](verifier-checklist.md) and signs the report.
Configure the report as a `master` with claim prefix `SEC` under the
[report-set contract](report-contract.md).

**Procedure: prepare the client report**

1. **Complete the verifier’s [pre-draft checks](verifier-checklist.md#before-drafting).**
2. **Copy only the contents inside the Markdown fence** into `00-report.md`.
3. **Fill the placeholders** from the private audit run record and the operator’s signed
   claim ledger. Give the client enough evidence to understand and retest each finding.
4. **Apply the conditional deletions** marked in the template.
5. **Follow the verifier’s [whole-report review](verifier-checklist.md#whole-report)**,
   including its lint step.
6. **Apply the release gate** in the report-set contract.

---

```markdown
# Code security audit: <repository> at <short commit>

Status: DRAFT
Classification: CONFIDENTIAL
Date: <YYYY-MM-DD>
Version: 0.1
Report contract: 1.0
Report owner: [[OWNER:<operator name>; role=Operator and report signatory]]
Technical cut-off: <YYYY-MM-DD>

## Result

<Lead with the scoped audit conclusion and what it means for the client’s decision.
Then summarize counts by severity and say whether any finding was reproduced. If the
operator accepted zero findings, say so and cite embedded evidence of the signed
zero-findings outcome from the audit run record. Set its Supports field to “Result”.
Cite separate scope evidence when needed.>

| Severity | Findings |
| --- | --- |
| Critical | <n> |
| High | <n> |
| Medium | <n> |
| Low | <n> |
| Note | <n> |

**Fix first:** <SEC-NN and the risk it removes. Delete this line if zero findings were accepted.>

## What we audited and how

- **Code:** `<owner/repository>` at commit `<full commit>`, <n> files, languages <list>.
- **Automated auditors:** <n> model auditor jobs over <n> coverage units. The audit map
  assigns one unit per subsystem and focus. For security, it assigns one unit per
  subsystem and trust boundary. Unit paths can overlap. Audit focuses were <list>.
  No auditor job could reach the internet. Each reached only its model service.
- **Scanners:** <If scanners were outside scope, state the exclusion. Otherwise, use the
  run record for each scanner’s version, execution conditions and applicable database date.>
- **Reproductions:** <Use the signed claim ledger to count accepted findings with a probe
  that ran the audited code and accepted findings marked reproduced. Count each finding
  once per total. Use the run record for what ran and the probe isolation. Include setup
  access when it affects assurance.>
- **Verification:** <operator name> checked every finding against the code at the audited
  commit on <YYYY-MM-DD>. <n> candidate findings were merged as duplicates and <n> were
  rejected.

**Assurance notice.** <State what ran, what was excluded, and what separate validation the
client still needs before relying on the conclusion. Name any deployment, configuration,
infrastructure or third-party checks that still apply.>

## Findings

<Use one section per finding in descending severity. Delete this section if zero
findings were accepted.>

### SEC-01: <short title naming the defect>

**Severity:** <For security, give the level, CVSS 4.0 score and base vector. For
correctness or design, give the audit rubric level and reason.>

**Status:** <For “Reproduced on the audited commit”, cite the operator-reviewed probe
record with the observed result and limits. For “Code-supported assessment”, cite
embedded evidence for any material result or limit that the signed ledger records from
a probe attempt. If execution can confirm the impact, name the test. Otherwise, name
the source review and its pass condition.>

**Where:** `<path>:<lines>`, in `<symbol>`.

**What is wrong:** `FACT`: <what the code does, in two or three sentences, with the
lines that show it. When reachability establishes the finding, cite the verified trigger
and the path from the real entry point to the defect.> [1](#evidence-sec-e01)

**Why it matters:** `ASSESSMENT`: <State the concrete consequence and any remaining
impact assumptions. For security, name the less-trusted party, controlled input,
failed control and resource reached.>

**How to fix:** <the smallest change that removes the defect>.

**How to confirm the fix:** <If execution can confirm the fix, name the test that
fails before the fix and passes after it. For a reproduced finding, name the preserved
probe and expected result. If the fix requires source review, name the review and its
pass condition.>

## Dependency, secret and workflow scan

<Count all results from each in-scope scanner. Identify the results covered by each
finding and give dismissal reasons for the rest. Group dependency advisories by package.
Delete this section if no scanners were in scope.>

| Scanner | Total results |
| --- | --- |
| <scanner> | <n> |

- <Scanner and result or group> — <SEC-NN or dismissal reason>.

## Questions for you

<Include each material unknown that can change the audit conclusion, a decision or a
finding. Record its priority in the canonical question. Delete this section if there are
no questions.>

- [[QUESTION:<id>]] <Question, evidence to supply, and how the answer could change the
  audit conclusion, a decision or a finding.>

## Retest

<If a corrective retest of accepted findings is scheduled, ask for the fixing commit.
For every accepted finding, name any preserved probes to rerun and the cited source to
review. List the in-scope scanners to rerun and give the proposed retest date. If no
corrective retest is scheduled, state that.>

## Sign-off

| Item | Value |
| --- | --- |
| Operator (verifier) | <operator name> |
| Date | <YYYY-MM-DD> |
| Report version | <version> |
| Audited commit | `<full commit>` |

## Embedded evidence

[[EVIDENCE-APPENDIX:OPEN]]

<a id="evidence-sec-e01"></a>

### [[EVIDENCE:SEC-E01]] [1] <short description of the record>

**Supports:** SEC-01

**Type and cut-off:** FACT, <how it was observed>, <YYYY-MM-DD>.

**Method or origin:** <repository and commit, file and lines, scanner and rule, or the
reproduction probe and its exit status>.

**Embedded record:** <the short excerpt or output the reader needs. Apply the verifier
checklist’s disclosure step, including its citation rule for hard-coded credentials.>

**Limits:** <what this record does not show>.
```
