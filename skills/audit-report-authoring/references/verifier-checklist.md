# Verifier checklist for code-audit findings

A verifier is the named person who checks every finding before a client sees it and signs
the report. Automated auditors, scanners and reproductions propose findings. Only the
verifier decides what the client receives.

Use this checklist once per candidate finding, then once for the whole report. Record each
answer in the private claim ledger, not in the report.

## Terms

- **Candidate finding:** one defect proposed by an auditor agent, a scanner or a person.
- **Duplicate:** a candidate whose fix is the same change as another candidate's fix.
- **Reproduced:** a preserved probe ran against the audited revision and showed the defect.
- **Code-supported assessment:** the code shows the defect, but nothing ran to confirm the
  impact.

## Per finding

**Procedure: verify one candidate finding**

1. **Open the cited lines at the audited revision.**
   - Confirm that each cited file and line range exists at that exact commit.
   - Confirm that the lines say what the finding claims.
   - Reject the candidate when the cited code does not show the defect.
2. **Merge duplicates.**
   - Search the other candidates for the same file and the same fix.
   - Keep one finding and list the merged candidates in the claim ledger.
   - Keep two findings only when they need two different fixes.
3. **Trace the attack path.**
   - Name the less-trusted party, the input it controls, the control that should stop it
     and what it reaches.
   - When part of the path is outside the audited code, state that part as an assumption.
4. **Check the reproduction.**
   - For a reproduced finding, read the probe and its output.
   - Confirm that the probe calls the audited code rather than a copy of it.
   - Confirm that the expected exit status means the defect, not a setup failure.
   - Label every other finding a code-supported assessment and name the test that would
     confirm it.
5. **Check the severity.**
   - Recompute the CVSS vector from the attack path in step 3.
   - Lower the severity when an assumption from step 3 carries the impact.
   - Record the reason for every change to the proposed rating.
6. **Cross-check scanner results.**
   - For a dependency finding, confirm the package, version and advisory in the scanner
     output and in the lockfile.
   - Confirm that the vulnerable function is reachable from the client's code, or say that
     reachability is not established.
7. **Write the fix and the retest.**
   - State the smallest change that removes the defect.
   - State the test that fails before the fix and passes after it.
8. **Remove client-sensitive material.**
   - Remove secrets, tokens, personal data and internal host names from the finding text
     and evidence.
   - Quote only the lines the reader needs.
9. **Sign the finding.**
   - Record verifier name, date and decision: accepted, merged into another finding, or
     rejected with a reason.

## Whole report

**Procedure: verify the report before release**

1. **Account for every candidate.** Each candidate is accepted, merged or rejected, and
   the counts add up.
2. **Account for every scanner result.** Each scanner result is a finding, part of a
   finding, or dismissed with a reason in the claim ledger.
3. **Check the assurance notice.** It names what ran and what did not run.
4. **Run the report linter** from the report-set directory.
5. **Read the report as the client.** A reader with only the report can tell what to fix
   first and how to confirm each fix.
6. **Sign the report.** Record verifier name, date, report version and commit audited.
