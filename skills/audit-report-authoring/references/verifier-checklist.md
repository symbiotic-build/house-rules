# Verifier checklist for code-audit findings

The operator is the accountable human who verifies every candidate and signs the client
report. Use the private claim ledger to record the checks.

## Per finding

**Procedure: verify one candidate finding**

Apply the steps in order. When a step ends a candidate or all checks are complete,
record and sign the decision before starting the next candidate.

1. **Verify the source.** Open the cited files at the audited commit. Check what each
   cited range establishes. Check that each cited scanner result supports the candidate.
   Remove unsupported scanner attributions and record why.
2. **Check dependency evidence.** For a dependency candidate, confirm the resolved package
   and version in the lockfile or equivalent record. Check any cited advisory and its
   affected range. Remove unsupported advisory attributions and record why.
3. **Verify the real-use path.** Trace the concrete trigger from the real entry point to
   the defect. Verify any external conditions needed for reachability. For a dependency,
   trace the call to the affected code. For a finding about the design itself, verify
   the claimed design from the source.

   If the remaining evidence fails to support the defect or a required trigger, record
   the reason and end the candidate as rejected.

   For security findings, record the less-trusted party, controlled input, failed control,
   resource reached and concrete result.
4. **Resolve duplicates.** Look for the same underlying defect across files and sources.
   Keep distinct defects separate when a shared patch fixes defects with different
   consequences or retests. If a candidate duplicates an accepted finding, retain every
   source and apply the remaining checks to the survivor with the combined evidence.
   A unique candidate continues through the remaining checks on its own evidence.
5. **Review reproduction evidence.**
   1. **Inspect each attempted probe** and any recorded output.
   2. **Confirm what ran and what it showed.** Mark the finding reproduced only if a
      preserved probe ran the audited code at the audited commit and showed the defect.
   3. **Record unsuccessful attempts.** Say whether setup failed or the probe ran
      without confirming the defect.
   4. **Reassess claims that a run contradicts.** If the finding fails reassessment,
      record the reason and end its checks with a rejection.
   5. **Record a code-supported assessment** if the code supports the finding and no
      probe confirms it. If execution can confirm the impact, name the test. Otherwise,
      name the source review and its pass condition.
6. **Verify the severity.**
   1. **Verify the rating basis.** For security findings, check the evidence behind the
      Common Vulnerability Scoring System (CVSS) 4.0 base vector. For correctness or
      design, check the audit rubric level and reason against the real-use consequence.
   2. **Record the rating.** For security, obtain the audit host’s score and level for
      the final vector. Record remaining impact assumptions and reasons for rating changes.
7. **Describe the fix and retest.**
   1. **State the smallest fix** that removes the defect.
   2. **Name the retest.** If execution can confirm the fix, name the test that fails
      before the fix and passes after it. Otherwise, name the source review and its
      pass condition.
8. **Review material for disclosure.** Remove secrets, tokens, personal data and internal
   host names. For a hard-coded credential, cite the file, line and symbol and omit the
   entire source line. Quote only the other lines the reader needs.

### Record the decision

Record the outcome in the private claim ledger. Record a merger with the surviving
finding ID, a rejection with the reason, or acceptance when a unique candidate passes.
If merged evidence changes the survivor’s status, support or limits, update its decision.
Before signing a rejection, create canonical client questions for material unknowns.
Record their IDs and any scanner dismissal reason in the ledger. The operator signs each
new or updated decision with their name and date.

## Whole report

**Procedure: verify the report before release**

1. **Reconcile candidate counts.** Account for every accepted, merged and rejected
   candidate. If zero findings were accepted, record the scoped zero-findings outcome
   in the private audit run record. Sign the outcome with the operator’s name and date
   before the author cites it.
2. **Reconcile scanner counts.** Match each result to its finding or dismissal reason.
3. **Check the assurance notice.** Verify what ran, what was excluded and what validation
   the client still needs before relying on the conclusion.
4. **Run the [report linter](../SKILL.md#verify-and-release-separately)** from the report-set directory.
5. **Read the report as the client.** Verify that it opens with the scoped conclusion
   and its consequence for the client’s decision. Check that the disclosure review covers
   sources retained from mergers. When findings remain, verify that
   it explains what to fix first and how to confirm each fix. When none remain, verify
   that it cites embedded evidence of the operator’s signed zero-findings outcome.
6. **Sign the report as operator.** Record the operator’s name, date, report version and
   audited commit.
