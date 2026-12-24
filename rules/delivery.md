# Delivery rules

## Verification

- Include verification and diagnostic tools in the workload's memory design for large artifacts.
- Before expanding a compact artifact, account for decoded copies and parent and child process memory.
- Prefer direct typed views or record streaming; serialize heavy readers until their combined memory use is verified.
- Measure checker peaks before increasing input size or concurrency.
- Add behavior-named red-to-green regression tests for product defects and documented invariants.
- Prove harness repairs with only the smallest evidence that restores trust.
- Prefer direct product-behavior evidence.
- Simplify or delete nonessential harnesses that cost more than the invariants they protect.
- Re-run reproductions to confirm fixes.
- Include test output with results.
- Reserve end-to-end claims for the real stack.
- Classify mocked-stack tests as integration tests.
- Before claiming a build, configuration, or change is live in a deployed or packaged environment, verify the SHA-256 digest of the running binary, container image, or compiled pack against the target revision (reporting deployed vs. target digest); mark any cached status or metric whose digest was not freshly verified as stale with its age (for example, `STALE (<age>)` alongside the observed digest). Applies to deployed services, images, and distributed packs; excludes read-only local repository work.
- Attach an auto-reverting time-to-live (TTL) timer (such as `systemd-run --on-active=<duration>`, where `<duration>` is a bounded interval like `15m`) to every temporary symlink, proxy bridge, diagnostic toggle, or runtime override so no manual override persists unbounded. Applies to live hosts, gateways, and shared services; excludes normal committed configuration changes.
- Run the complete required gate on the resulting candidate or whenever changes invalidate prior full-gate evidence.
- Where CI owns the full suite, use CI’s run on the pushed head.
- Do not repeat the full matrix after changes that cannot affect it.
- Let CI own the full suite.
- On private repositories with configured dedicated or self-hosted CI, do not introduce billed hosted CI runners or conditional hosted fallbacks.
- `scripts/checks/build_command.py` refuses a local whole-suite or crate-wide run and a debug build outside the debugging profile (applying its release-profile check to the standing rule; workers using [Local builds](../prompts/skills/local-builds.md)'s external debug-cache exception run scope checks through `scripts/checks/build_hook.py`, which blocks workspace-wide scope findings and logs non-workspace scope and `debug_build` findings as warnings).
- Follow [Local builds](../prompts/skills/local-builds.md) and the [reviewer role](../prompts/roles/reviewer.md) for local scope during iteration.
- Follow `pr-ready` §4 for the no-PR-CI exception.
- Fail long-running checks on lack of progress, rather than elapsed time.
- Allow generous overall test ceilings only as runaway guards.
- Never use overall ceilings as the primary failure mode.
- Define a standard CI time for each repository.
- Investigate runs more than 20% over that time.
- Allow an expected long run once, including a rebuilt dependency cache.
- Have Warden review CI runs.
- Send failing jobs to a CI-repair investigator.
- Require a specialized agent to verify UI work visually with screenshots.
- Do not rely only on programmatic assertions.
- Follow `../prompts/skills/test-discipline.md` §Test discipline for what each test must prove, which browser automated tests and UI checks may start, tests for systems that keep durable state, duration, hanging-test removal, build-queue hold limits, and scale-test replacement.
- Follow `../skills/pr-ready/references/guards.md` for guard/test upkeep and daily whole-system audits; for House Rules authoring, keep each rule in one home, state invariants in `rules/` files, keep procedure in named skills, do not restate rules, reference rules from prompts, interpret `rules/*.md §X` (and bare `§X` within a file) as section pointers, and resolve references at build time through §Guard upkeep.
- Make the cost, token and runtime ceilings of external or paid runs configurable.
- Leave those ceilings off while testing or debugging inside an approved task; the run's progress decides when it stops.
- In all other cases, set the ceilings the approved envelope names before launch.
- Apply these ceiling requirements only to external or paid work.
- Exempt routine short, cheap, reproducible commands from these expensive-work requirements.
- Keep paid, long-running, or non-reproducible external runs primary or proportionally supporting within approved envelopes.
- Examples include agents, model command-line interfaces, remote jobs, benchmarks, and crawls.
- Require a durable transcript or checkpoint before the first substantive call for those runs.
- Require a recorded session ID before that call.
- Before an external or paid run whose input a script builds, such as prompts, request packets, maps or fixtures, dry-run the builder.
- List the conditions that make the run answer its intended question before checking input format.
- Verify those conditions against source evidence in the reading check below.
- Use scripts for mechanical input checks; they never replace semantic inspection.
- Run a small proof batch when the reading check cannot establish that the run tests its intended claim.
- The check confirms that each item has its required parts.
- The check confirms that the targets are the intended ones, with no duplicates and no wrong kinds.
- The check confirms that quoted source matches the source at its stated location.
- Report how many items and source passages the check actually examined; reject success when required content went unexamined.
- The check measures the size distribution (minimum, median, 90th percentile, maximum, total) against the agreed shape and the model's context.
- Repeat the complete input check, including the reading check, after any change to the builder or its sources.
- The input check includes a reading check: read sample requests end to end the way the model will, at least the largest, a median one, and one per kind of target.
- For each sampled request, list what a correct answer depends on, and confirm that each item is in the request.
- State why each section of the request is there and its share of the tokens; remove what no question needs.
- Put the check's output, the reading check included, in the run's launch report.
- Single hand-written prompts and routine cheap, reproducible commands need no input check.
- Record spend at milestones.
- Report each paid run's start, failure and finish to the operator at once.
- Include the run's identifier, its target and its spend so far in each report.
- Report retries and test runs the same way; no failed or new paid run goes unreported.
- Inspect process state before stopping runs because of silence or wrapper timeouts.
- Do not stop a paid run on your own while it progresses at a reasonable pace, unless a configured ceiling is reached or a safety requirement applies.
- Investigate a paid run that stops progressing, stop it early when it has stalled, and report the stop at once.
- Obtain operator approval before stopping progressing, materially paid work, except when a configured ceiling is reached or under rules/operator-assets.md §Operator correction or safety requirements.
- Follow `handoff-continuity` §Authorized, bounded, and durable external runs for procedure.

<a id="git"></a>
## Git

- Follow [Git rules](git.md).

## Parallel work

- Parallelize independent primary and supporting work when delegation is available and useful.
- Parallelize autonomously inside the resource envelope.
- The orchestrator finds parallel work itself; the operator should not have to ask for it.
- At the start of a task, after each worker handoff, and whenever a worker or the orchestrator waits, list the work
  that remains toward the approved outcome. Include research and preparation for later approved steps.
- Mark a piece independent when it needs no other piece's result, its files are disjoint from theirs, and it need not
  land in one change with another piece.
- Start every independent piece the resource envelope allows, each in its own worktree or lane.
- Serialize a piece only when it shares files, results or a scarce resource with another, such as the build queue,
  the measured-run slot or memory. Name the shared item.
- Each status report says which pieces run in parallel, which wait, and what each waiting piece waits on.
- Never broaden the campaign through parallelism.
- Keep lane ownership disjoint.
- Keep rules and policy in their home file.
- Use messages between sessions for tasks, status, or questions.
- To change a rule, edit its home file and tell running sessions which section to re-read.
- Before sending a correction, read what the receiver already did.
- Never send a second instruction on a subject while the first is still queued.
- Assign one lead to decide for each work item.
- Verify lane diffs stay within ownership.
- Keep shared spine files append-only.
- Measured runs must be repeatable; record inputs, effective configuration and measurement conditions.
- A critical benchmark is one whose result is acceptance evidence, a regression stop or a published claim; run it in a repeatable CI or benchmark environment, never on a shared workstation.
- A measurement used only to choose the next diagnostic or optimization step is non-critical.
- A non-critical measurement may run under ordinary machine load; judge observed differences against the recorded load.
- Label exploratory timings and their limits; repeat with greater precision only when the intended decision needs it.
- Use the project's benchmark environment: by default a Linux container from Apple's `container` tool, with a fixed core count, memory size and recorded image.
- Use a macOS virtual machine with the same fixed setup only for a benchmark that measures macOS-specific behaviour.
- Run a benchmark's arms interleaved, one run of each arm per round in rotating order, and compare them by round.
  A valid stored baseline is reused instead of rerun, as `bench-discipline` allows; interleave only the arms that run.
- Run one benchmark or measured performance run at a time per machine, across all agents, lanes and sessions.
- Start no build or test suite of your own while your measured run is active.
- Record the machine load with each run.
- Mark a critical benchmark taken under overlap with another benchmark, measured run, build or test suite invalid, and rerun it.
- Record any such overlap with a non-critical measurement, and judge its differences against the overlap and the recorded load.
- The one exception: contention is the declared study and resource policy permits it.
- Hold the machine's build queue during a measurement on a shared host, outside the benchmark environment.
- Build and test commands need no load check. The build queue limits them.
- Follow [Local builds](../prompts/skills/local-builds.md) for the queue every build and test command uses on a shared machine.
- The queue gives each command the build budget as its thread limit: total cores minus efficiency cores minus 2, unless the operator sets another budget.
- Builds and agents run at normal priority. Never use nice, renice or background quality-of-service classes.
- Review panels and other read-only agents do not take the build queue.
- Start reviewer command-line tools without the user's own tool configuration, so a reviewer starts no plugin or hook, and no MCP server except the one read-only code-intelligence server its dispatcher names. Reviewers need only read access.
- Point reviewers at a checkout without build output. A reviewer that searches a build tree loads the machine and finds nothing.
- Wait for a job your shell did not start by its process ID or by a file the job writes when it ends. Give that wait a deadline, and fail visibly when it passes.
- Never wait with `pgrep -f` on a pattern that your own command line contains. The pattern matches the waiting shell itself, so the wait never ends.
- Bound memory-heavy concurrency by verified host capacity and the approved resource envelope.
- Declare every touched repository in the work item.
- Flag shared kit or application programming interface impacts on other consumers in the handoff.
- Require one adversarial verification pass per deliverable.
- Count CI review, including Warden, as that pass when it covers the deliverable.
- Do not add a separate local pass when CI covers the deliverable.
- Follow `agent-lanes` for mechanics, and `agent-lanes` §Shared machine for the build queue commands.

## Work tracking & continuity

- Use the workspace's configured tracker, defaulting to Git work-branch records with Git-host issues on a project board through `work-tracking`; use another tracker only when explicitly selected, and never maintain two writable trackers (apart from the single-file workspace tracker below for items without a repository).
- Apply these invariants with any tracker.
- Follow `work-tracking` for default mechanics.
- Assign one owner per work item.
- Claim work before touching it.
- Treat a claim conflict as a signal to stop and coordinate.
- Assign one writer for state.
- Allow everyone else only to read state.
- Continue through immutable handoff records.
- Follow `handoff-continuity` for contents, triggers, resuming, and §Filing cleanup or supersession cross-checks against active work records; follow `agent-lanes` §Lane cleanup for stale lane removal in operator sessions.
- Derive boards and status views from tracker items.
- Never maintain status files by hand.
- The workspace tracker file under "Track every deferred item" is the one exception.

**Track every deferred item.**

- Make a work item in the same turn when you defer a requested outcome, an accepted finding or a promise to the operator.
- Use the workspace's tracker. By default, that is an issue in the GitHub repository that owns the change.
- If no repository exists for the item, add one entry to the workspace tracker file. The entry holds one item and its status.
- That file is the one exception to the status-file and two-tracker rules.
- Link the work item where you defer the work.
- Do not write "later", "I will file" or "a follow-up covers" without that link.
- Plans, documents, chat, reports, logs and unmerged branches record intent. They do not track work.
- When the operator repeats a request, search the tracker first. State whether the request was tracked.
- Ideas the operator did not request are proposals, not work items (rules/outcome.md §Outcome and resource contract).

- A requested outcome or accepted finding that the session does not finish becomes a work item in the tracker chosen above, before the session ends, linked from wherever it was set aside.
- That covers work that is deferred, "saved as a task", scoped out of another item, left as an audit gap, a plan or migration step, or said to "belong to the other repository's side".
- Track real out-of-scope findings as issues in the owning tracker, subject to external-write authority; accepted findings (findings the operator or a review accepted) follow the same-turn work-item rule above.

## Layout

- Use repository-relative paths in documentation and instructions.
- Derive script repository roots from script locations.
- Never use private paths in documentation or instructions.
- Follow the installed House Rules `STRUCTURE.md` for canonical paths, naming, and temp-storage classes.
- Default to regenerating derived views from source.
- Never hand-edit derived views.
- Keep generated files out of the repository's top-level directory.
- Default to keeping large artifacts untracked.
- Default to working from the repository root.
- Prefer path arguments over directory changes.
- Never change directories inside compound commands.
- Use `git -C` and absolute arguments.
- Re-anchor before relative-path writes.
- Verify no nested duplicate directories after bulk file creation.
- Always use absolute paths for file-tool reads, edits, writes, and searches.
