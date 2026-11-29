# Verifier checklist for code-audit findings

The operator is the accountable human who verifies every candidate and signs the client
report. Use the private claim ledger to record the checks.

## Per finding

**Procedure: verify one candidate finding**

1. **Verify the source.**
   1. **Open the cited files** at the audited commit.
   2. **Check the cited ranges** for the claimed defect. If the source fails to support
      the defect, go to step 9 with the rejection reason.
2. **Resolve duplicates.**
   1. **Look for the same underlying defect** across files and sources.
   2. **Keep distinct defects separate** when a shared patch fixes defects with different
      consequences or retests.
   3. **Merge duplicates** into one finding and retain every source. For a merged
      candidate, go to step 9 with the surviving finding ID.
3. **Check dependency evidence** when the candidate concerns a dependency.
   1. **Confirm the resolved package and version** in the lockfile or equivalent
      dependency record.
   2. **Check the advisory and affected range** against the advisory record.
4. **Verify the real-use path.**
   1. **Trace the concrete trigger** from the real entry point to the defect. For a
      dependency, trace the call to the affected code. When a design finding concerns
      the mechanism itself, verify the claimed design from the source.
   2. **Verify external conditions** needed for reachability.
   3. **Reject unsupported triggers.** Go to step 9 with the rejection reason. Note the
      missing evidence in the scanner summary or a client question when relevant.
   4. **Record the security consequence.** For security findings, record the less-trusted
      party, controlled input, failed control, resource reached and concrete result.
5. **Review reproduction evidence.**
   1. **Inspect the probe and output** when a probe was attempted.
   2. **Confirm what ran and what it showed.** Mark the finding reproduced only if a
      preserved probe ran the audited code at the audited commit and showed the defect.
   3. **Record unsuccessful attempts.** Say whether setup failed or the probe ran
      without confirming the defect.
   4. **Reassess claims that the run contradicts.** If the claim fails reassessment,
      go to step 9 with the rejection reason.
   5. **Record a code-supported assessment** if the code supports the finding and no
      probe confirms it. Name the test that would confirm the impact.
6. **Verify the severity.**
   1. **Verify the rating basis.** For security findings, check the evidence behind the
      Common Vulnerability Scoring System (CVSS) 4.0 base vector. For correctness or
      design, check the audit rubric level and reason against the real-use consequence.
   2. **Record the rating.** For security, use the score and level computed from that
      vector. Record remaining impact assumptions and the reason for any rating change.
7. **Describe the fix and retest.**
   1. **State the smallest fix** that removes the defect.
   2. **Name the retest** that fails before the fix and passes after it.
8. **Review material for disclosure.** Remove secrets, tokens, personal data and internal
   host names. Quote only the lines the reader needs.
9. **Record the operator’s disposition.**
   1. **Record the decision.** Enter acceptance, the surviving finding ID for a merger,
      or the rejection reason.
   2. **Sign the ledger entry** with the operator’s name and date.

## Whole report

**Procedure: verify the report before release**

1. **Reconcile candidate counts.** Account for every accepted, merged and rejected
   candidate.
2. **Reconcile scanner counts.** Match each result to its finding or dismissal reason.
3. **Check the assurance notice.** Verify what ran, what was excluded and what validation
   the client still needs before relying on the conclusion.
4. **Run the report linter** from the report-set directory.
5. **Read the report as the client.** When findings remain, verify that the report
   explains what to fix first and how to confirm each fix. When none remain, verify that
   the report cites evidence for that outcome.
6. **Sign the report as operator.** Record the operator’s name, date, report version and
   audited commit.
