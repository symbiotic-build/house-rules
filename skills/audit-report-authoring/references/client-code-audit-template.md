# Client code-audit report template

Use this template for a client report on one code audit: one repository at one commit,
reviewed by automated auditors, standard scanners and reproductions, with every finding
checked by a named verifier under [the verifier checklist](verifier-checklist.md).
It is one report of kind `master` with claim prefix `SEC` in the
[report-set contract](report-contract.md). A larger engagement adds specialist reports
under the same contract.

Copy everything below the line into `00-report.md`. Replace each `<...>` with engagement
data. Delete a section only where its instruction says it may be deleted.

Write for a client engineer who has only this report. Each finding must say what is
wrong, where, why it matters, what to change and how to prove the change works, without
the reader opening another document.

---

```markdown
# Code security audit: <repository> at <short commit>

Status: DRAFT
Classification: CONFIDENTIAL
Date: <YYYY-MM-DD>
Version: 0.1
Report contract: 1.0
Report owner: [[OWNER:<verifier name>; role=Verifier and report signatory]]
Technical cut-off: <YYYY-MM-DD>

## Result

<One paragraph: how many findings at each severity, which one to fix first and why, and
whether any finding was reproduced by running code.>

| Severity | Findings |
| --- | --- |
| Critical | <n> |
| High | <n> |
| Medium | <n> |
| Low | <n> |
| Note | <n> |

**Fix first:** <SEC-NN, one sentence on the risk it removes>.

## What we audited and how

- **Code:** `<owner/repository>` at commit `<full commit>`, <n> files, languages <list>.
- **Automated auditors:** <n> model auditor jobs over <n> coverage units, in focuses
  <list>. No auditor job could reach the internet; each reached only its model service.
- **Scanners:** <list each scanner with version>, run offline against the same commit.
  Their databases date from <YYYY-MM-DD>.
- **Reproductions:** <n> findings had a probe that ran the audited code in an isolated
  sandbox without network access. <n> reproduced the defect.
- **Verification:** <verifier name> checked every finding against the code at the audited
  commit on <YYYY-MM-DD>. <n> candidate findings were merged as duplicates and <n> were
  rejected.

**Assurance notice:** this is a code audit of one commit. We did not test a running
deployment, its configuration, its infrastructure or its third-party services. A finding
labelled "code-supported assessment" shows the defect in the code; its impact was not
confirmed by running code. <Delete or adjust any sentence that does not match the
engagement.>

## Findings

<One section per finding, in descending severity. Delete the sections of an empty
severity.>

### SEC-01: <short title that names the defect, not the fix>

**Severity:** <High> (CVSS 4.0 <score>, `<vector>`)

**Status:** <Reproduced on the audited commit | Code-supported assessment>

**Where:** `<path>:<lines>`, in `<symbol>`.

**What is wrong:** `FACT`: <what the code does, in two or three sentences, with the
lines that show it>. [1](#evidence-sec-e01)

**Why it matters:** `ASSESSMENT`: <who can exploit it, through which input, and what they
reach>. <Name every assumption about code outside the audited repository.>

**How to fix:** <the smallest change that removes the defect>.

**How to confirm the fix:** <the test that fails before the fix and passes after it; for
a reproduced finding, the preserved probe and its expected result>.

## Dependency, secret and workflow scan

<Summarize scanner results that are not already a finding above. Group dependency
advisories by package. Delete a row only when the scanner was not in scope.>

| Scanner | Results | Covered by |
| --- | --- | --- |
| <scanner> | <n> | <SEC-NN, or "no finding: reason"> |

## Questions for you

<Each open question that could change a finding or its severity. Delete this section
when there is none.>

- [[QUESTION:<id>]] <the question and the finding it can change>.

## Retest

<What the client sends for the retest (the fixing commit), what we rerun (the
reproductions, the scanners and the cited lines of every finding), and the retest date
in the proposal.>

## Sign-off

| Item | Value |
| --- | --- |
| Verifier | <name> |
| Date | <YYYY-MM-DD> |
| Report version | <version> |
| Audited commit | `<full commit>` |

## Embedded evidence

[[EVIDENCE-APPENDIX:OPEN]]

<a id="evidence-sec-e01"></a>

### [[EVIDENCE:SEC-E01]] [1] <short description of the record>

**Supports:** SEC-01

**Type and cut-off:** FACT; <how it was observed>, <YYYY-MM-DD>.

**Method or origin:** <repository and commit, file and lines, scanner and rule, or the
reproduction probe and its exit status>.

**Embedded record:** <the excerpt or output the reader needs, kept short; no secrets or
personal data>.

**Limits:** <what this record does not show>.
```

## Filling it from an audit run

- Take counts, coverage, scanner versions and reproduction outcomes from the run's
  private host record, never from memory.
- Take each finding from the verifier's signed claim ledger, not straight from the
  automated output.
- Put a reproduction probe's output in the evidence record only after the verifier's
  sensitive-material check.
- Run the structural linter and the release gate of the [report contract](report-contract.md)
  before the report leaves the team.
