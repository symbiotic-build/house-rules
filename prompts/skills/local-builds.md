## Local builds and tests

### Release builds

- On owned repositories configured under the pinned release-profile policy (where builds,
  CI checks, Clippy, tests, and smoke artifacts standardize on `--release` so incremental
  caches are not split), use `--release` by default, and use the development/debugging
  profile only for active debugging (assertions, symbols, tight edit-compile loops) or a
  named debug-only invariant.
- On external repositories or workspaces whose active or cached target profile is debug,
  match the repository's existing or default build profile for Cargo builds, Clippy, and
  tests rather than forcing `--release` recompiles over a debug cache; use `--release`
  there only for benchmarks, release artifacts, or when requested/required by the
  repository's CI or an explicit release gate.

### Local scope

- Run locally only the smallest gate that proves the change.
  Use formatting, a compile check of the packages you changed, and named targeted tests for changed code and new regressions.
- Never run a whole crate's, package's or workspace's test suite locally, except for the no-PR-CI merge gate.
- Never lint a whole crate or workspace locally (for example crate-wide Clippy), except for the no-PR-CI merge gate.
- CI runs the full suite and lint on every push.
- A role may set a narrower scope.
- In a repository without PR CI, the full declared local gate on the pinned toolchain stands in for CI.
  Show that every failure also fails on the base under the same conditions.
- Report each command with pass/fail counts.

### Iteration scope

- During development, size each check to the change.
  Check a small change on the smallest input that shows it: a fixture, one package or a sample.
- Run a full-input run (a rebuild over a large real codebase, a whole-corpus pipeline run, any end-to-end job that takes minutes) only for an acceptance gate, or for a change whose effect shows only on the full input.
  Run it once per acceptance check.
  A substep checkpoint alone does not make a run an acceptance gate.
  Combine full-input checks when subsequent planned changes would invalidate the same evidence.
- After a failed full-input run, reproduce the failure on a small input before the next full run.
  If no small input reproduces it, the next full-input run tests a fix aimed at that failure and records what it checks.
- Keep incremental build and cache state between iteration runs.
  Start from empty state only when the check is about the cold path.
- For each expensive check, the worker brief names the concrete input, resolved workload
  size, question it answers and whether it is a full-input run.
  Before launch, verify that a selected subset remains small after dependency expansion;
  labels such as "slice" or "targeted" do not establish its size.
- Before authorized cleanup, check whether the next planned steps need the selected artifacts.
  Preserve required development inputs or rebuild valid replacements before work resumes.
  Confirm that workers can still use the cheap inputs named in their briefs.
  Rebuildability alone does not establish that an artifact is unused; deletion still needs
  the authorization the core security rules require.

### Shared build queue

- On a shared machine, run every build and test command through the machine's one build queue.
  Cargo and every other build tool share this queue.
  A shared machine runs several agents at once, or a person uses it while agents work.
  The queue covers cargo, cmake builds, make, ninja, ctest, benchmarks, and test binaries or scripts run on their own.
- Queue one command at a time.
  Never hold the queue while you edit, read output or wait for CI, a review or the operator.
- Stop waiting when the machine's configured queue wait limit expires, or after 10 minutes where none is set.
  Then report the change as not tested locally, with the exact command you would have run.
  Where the repository has PR CI, let CI test it.
  Without PR CI, report verification as blocked; the full local gate still runs before merge.
