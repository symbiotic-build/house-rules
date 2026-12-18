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
3. **Resolve duplicates.** Match the underlying defect against earlier decisions, including
   rejections. Keep distinct defects separate when a shared patch fixes defects with different
   consequences or retests. Retain evidence links from each match in the ledger. Use the
   combined evidence in the remaining checks. Reuse signed checks for unchanged evidence
   and reassess conclusions that new evidence can affect.
4. **Verify the real-use path.** Trace the concrete trigger from the real entry point to
   the defect. Verify any external conditions needed for reachability. For a dependency,
   trace the call to the affected code. For a finding about the design itself, verify
   the claimed design from the source.

   If the evidence fails to support the defect or a required trigger, record the reason
   and end the checks with a rejection.

   For security findings, record the less-trusted party, controlled input, failed control,
   resource reached and concrete result.
5. **Review reproduction evidence.**
   1. **Inspect each unchecked reproduction attempt,** its recorded outcome and any available
      output.
   2. **Confirm what ran and what it showed.** Record whether a probe ran the audited code.
      Mark the finding reproduced only if a preserved probe ran that code at the audited
      commit and showed the defect.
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
   2. **Record the rating.** If you correct a security vector, privately send the run ID,
      finding ID, corrected vector and reasons to the person who runs the audit host for
      rescoring. Keep the security decision unsigned until the host supplies the score and
      level for the final vector. Record the rating, remaining impact assumptions and reasons
      for changes.
7. **Describe the fix and retest.**
   1. **State the smallest fix** that removes the defect.
   2. **Name the retest.** If execution can confirm the fix, name the test that fails
      before the fix and passes after it. Otherwise, name the source review and its
      pass condition.
8. **Review material for disclosure.** Remove secrets, tokens, personal data and internal
   host names. For a hard-coded credential, cite the file, line and symbol and omit the
   entire source line. Quote only the other lines the reader needs.

### Record the decision

Record the outcome in the private claim ledger. If the claim passes, merge into an accepted
survivor by finding ID or accept the incoming candidate if there is no accepted survivor.
If the claim fails, reject the incoming candidate, any accepted survivor, and every
candidate previously merged into that survivor. Record a current signed rejection, the
reason, preserved decision history and evidence links, and any applicable scanner
dismissals for each rejected candidate. Update the survivor’s decision
when the checks change its status, rating, support or limits.
Before signing a rejection, create canonical client questions for material unknowns.
Record their IDs and any scanner dismissal reason in the ledger. The operator signs each
new or updated decision with their name and date.

## Before drafting

Verify that every input candidate has a signed final disposition (accepted, merged into
an accepted survivor, or rejected), with none left unsigned or awaiting a host rating, and
account for every accepted, merged, and rejected candidate. If all input candidates have
signed final dispositions and zero findings were accepted, record the scoped zero-findings
outcome in the private audit run record. Sign it with the operator’s name and date before
drafting.

## Whole report

**Procedure: verify the report before release**

1. **Reconcile scanner counts.** Match each result to its finding or dismissal reason.
2. **Check the assurance notice.** Verify what ran, what was excluded and what validation
   the client still needs before relying on the conclusion.
3. **Run the [report linter](../SKILL.md#verify-and-release-separately)** from the report-set directory.
4. **Read the report as the client.** Verify that it opens with the scoped conclusion
   and its consequence for the client’s decision. Check that the disclosure review covers
   sources retained from mergers. When findings remain, verify that
   it explains what to fix first and how to confirm each fix. When none remain, verify
   that the Result cites embedded evidence of the signed zero-findings outcome for that scope.
5. **Sign the report as operator.** Record the operator’s name, date, report version and
   audited commit.
