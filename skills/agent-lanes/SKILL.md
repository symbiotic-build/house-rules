---
name: agent-lanes
description: Parallel multi-agent orchestration — lane ownership, non-colliding file sets, worktrees, build output inside worktrees, lane cleanup, the shared-machine build queue, GPU serialization, subagent git limits, cross-repo etiquette. Use when fanning out subagents, workflows, teammates, or background jobs, and before builds or test suites on a shared machine.
license: MIT
---

# Agent Lanes

Mechanics for the parallel-work invariants in rules/delivery.md §Parallel work. The main thread
stays interactive for the operator; heavy work goes to attached background agents/workflows with
explicit goals.
Who does what, and what each role receives: [orchestrator and worker roles](references/roles.md).

## Lane rules

- **Ownership.** Each lane's work item lists its explicit file set; before merging a
  lane's work, check its diff against that list.
- **Isolation.** Lanes work in worktrees/branches; the main repo checkout stays untouched.
  Build output lives inside the lane's own worktree (its `target/`, native build dirs under
  its `.tmp/`), so parallel builds never share a lock and removing the worktree removes its
  build output. Only a lane without a worktree uses `.tmp/cargo-target/<lane>` in a shared
  checkout, and it deletes that directory when the lane ends.
  Compiler-cache policy: [worker rules](../../prompts/roles/implementer.md).
- **Git limits.** Lanes push only their own work branches, within the delivery authority
  recorded in the bible (policy: rules/git.md). Commits follow the repo's canon; lanes
  report exactly which files they touched.
- **Multi-repo work (owned repos) is normal.** One work item, a branch per repo touched
  (named per `STRUCTURE.md` after the owning issue),
  and every repo+path in the item's lane declaration. Flag shared-kit impacts for owner
  review — flag, don't block.
- **Audits have round boundaries.** An audit-only request produces findings and proposed
  fixes. Repair and confirmation belong to the round when the operator requested them;
  do not infer mutation authority from a request to inspect or explain. What counts as a
  new round: rules/outcome.md §Resource envelopes.

## Resource budgets

- **Worker model.** Workers run on the model and tool the operator assigned for workers,
  recorded in the machine-local policy (`custom/`). The orchestrating session does not
  spawn subagents of its own model for worker tasks unless the operator approves. A
  custom agent type sets its model explicitly; it never inherits the orchestrator's.
- Respect global provider concurrency across ALL lanes combined (e.g. "provider A under
  500 total, provider B under 2000 in total") — budgets are fleet-wide, not per-lane.
  ⚒ Make one lane the budget owner when several hit the same provider.
- Record the intended concurrency and measurement conditions before launch (bounds and
  measured-run concurrency: [rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work)).
- Builds and targeted tests follow [Local builds](../../prompts/skills/local-builds.md) and use the lane's own target
  directory, never a shared tree where a paused run may depend on the existing binary.

## Shared machine

Commands for the build-queue rules in
[Local builds](../../prompts/skills/local-builds.md#shared-build-queue). The queue is
machine-local: the machine's build kit installs wrappers named `cargo`, `cmake`, `make`, `ninja`
and `ctest` ahead of the real tools on `PATH`, plus `build-queue` for anything else. All of
them share one lock and one budget, with hold limits for hung commands. Record the kit in the
machine's capability index (`custom/INDEX.md`, from [CUSTOM-INDEX.example.md](../../CUSTOM-INDEX.example.md)).

```bash
cargo test --release -p intake <test>     # queued automatically; <test> names the targeted test
cmake --build build --target all          # queued; --parallel above the budget is lowered
build-queue ./build/bin/collection_test   # a test binary or script: queue it by name
command -v cmake                          # check: the wrapper, not the real tool
```

- Queue each heavy command on its own. Never queue a shell, an editor, a watcher or a whole
  script of edits and waits.
- Call the tools by name. An absolute path such as `/opt/homebrew/bin/cmake` skips the queue.
- A tool started inside a queued command skips the queue, so a build script that runs cmake
  does not deadlock.
- On a machine without the kit, stop and tell the operator; do not start parallel builds.
- Review from a detached worktree at the reviewed head, so no build output sits beside the
  code: `git worktree add --detach <lane folder>/review <head>`.
  Remove it with the lane (§Lane cleanup).
- `skills/pr-ready/scripts/review-panel.sh` starts Codex reviewers with
  `--ignore-user-config --disable shell_snapshot`, so each reviewer is one process instead of
  the user's MCP servers, plugins and hooks.

**Before a measured run.** Select the environment and record load under
[rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work).
These commands collect shared-host measurement context; they do not gate launch.

```bash
getconf _NPROCESSORS_ONLN                         # online cores
sysctl -n vm.loadavg                              # macOS; Linux: cat /proc/loadavg
```

**Waiting for another job.** Wait on its process ID or on a file it writes when it ends,
with a deadline, and fail when the deadline passes. A `pgrep -f` pattern also matches the
waiting shell's own command line. Use one of these two waits.

By process ID:

```bash
deadline=$(( $(date +%s) + 3600 ))
while kill -0 "$pid" 2>/dev/null; do
  [ "$(date +%s)" -lt "$deadline" ] || { echo "timeout: $pid still running" >&2; exit 1; }
  sleep 10
done
```

By the file the job writes when it ends:

```bash
deadline=$(( $(date +%s) + 3600 ))
until [ -e "$done_file" ]; do
  [ "$(date +%s)" -lt "$deadline" ] || { echo "timeout: no $done_file" >&2; exit 1; }
  sleep 10
done
```

## Lane cleanup

Housekeeping is part of the workflow, not a later chore. Cleanup follows rules/core.md
§Security; these checks are what make a lane's leftovers removable.

- **At lane end.** When its PR merges or the work is abandoned, the lane owner removes its
  worktree and any build directory outside it in the same step as deleting the branch
  (for merged PRs, confirm CI and reviews are green and closeout records are mirrored first; for abandoned lanes, confirm the cleanup prerequisites above).
- **Not before.** A lane with an open PR keeps its worktree and build output while it waits
  for review or CI, however long it idles; later fix rounds rebuild incrementally from it.
  Under disk pressure, clear finished experiment and benchmark checkouts first, then ask
  the operator.
- **At session start, for every repo the session works in**, remove stale lanes left by
  any session: linked worktrees whose branch is merged (its PR merged at the same head, or
  its HEAD is on the default branch), and `.tmp/cargo-target/<lane>` directories whose lane
  no longer exists. Then run `git worktree prune`.
- **Removable only when all hold:** no uncommitted changes (`git status --porcelain` is
  empty); no commits missing from the remote (`git log HEAD --not --remotes` is empty, or
  its PR merged at this HEAD or a descendant of it — a squash merge deletes the branch);
  no evidence, run results or secret files to keep (`.debug-session/`, `runs/`,
  `.env.local`; move them to the main checkout first, without overwriting existing
  files); and no running process has its working directory or open files inside it.
  `git worktree remove` deletes ignored files, including build output.
- Anything failing a check stays. List it with the failing check in the session report;
  the owning lane or the operator decides.
- Shared caches (compiler cache, model caches) stay.

```bash
git worktree list --porcelain            # candidates: branch + HEAD per worktree
gh pr list --state merged --head <branch> --json headRefOid   # merged at this head?
git -C <wt> status --porcelain; git -C <wt> log --oneline HEAD --not --remotes
lsof +D <wt>                             # nothing may be using it
git worktree remove <wt> && git branch -D <branch>; git worktree prune
```

## Orchestration patterns

- **Recon sweep → design → build → proportional critique → gate → fix.** When to add an
  adversarial verifier: rules/delivery.md §Parallel work.
- **Decision handling.** Lanes decide and escalate per skill `operator-protocol`
  §Decisions.
- **Attached workers.** rules/core.md prime rule 15.
- **Noninteractive worker control.** A batch worker's brief names instruction reread points,
  the acknowledgement channel and how blockers reach the lead. Do not rely on editing a
  live brief without an acknowledgement or a defined reread point before affected work.
  For urgent corrections, halt affected work under rules/operator-assets.md §Operator correction
  and resume from preserved state with the correction acknowledged.
  Put unresolved questions in a lead-visible handoff; continue independent authorized work.
  Deliver completion, blocked state and unexpected exit to the lead through the attached harness.
- **Launch dependencies.** Before launching long-running work, check its control dependencies against
  [STRUCTURE.md §Temp storage](../../STRUCTURE.md#temp-storage--three-classes-one-rule).
  After a restart, verify which workers and monitors remain active before restoring them
  within existing authority.
- **Background monitors.** Separate evidence collection from lead notification.
  Use existing harness events to surface failures immediately; add a watcher only when
  those events cannot deliver them. Keep routine samples and
  unchanged status in logs or derived views. Wake the lead for completion, blockers,
  unexpected exits, regression stops or an agreed heartbeat, including requested frequent updates.
  Do not wake the lead merely to rearm an unchanged monitor.
  A display restart must not break worker-completion delivery.
  Feed each run's concrete counters into status lines.
  Prove work is running with its process name, output path or dashboard link.
  The [pull-request watcher](scripts/watch_prs.py) implements prime rule 15 for pull-request changes and periodic heartbeats.
  Use the harness's background-job mechanism, such as Claude Code's Bash `run_in_background`, as the supported attached launcher.
  Use `--bot-login <login>` to include a review bot's status comment; repeat `--pr` for more requests.

  **Procedure: arm the pull-request watcher before inspection**

  1. **Start or re-arm the watcher:** run `python3 <house-rules>/skills/agent-lanes/scripts/watch_prs.py run --session <id> --pr owner/repo#n --heartbeat 900` through the attached launcher after every wake.
  2. **Wait for the baseline:** wait for a line starting with `baseline recorded` and its snapshot for each pull request.
  3. **Inspect the pull requests:** check their current results after the baseline so changes before it remain visible.
- **Handoff on saturation.** A lane near context limits writes a handoff, gives it to a successor
  that is attached to its lead (a started session, or a background job in the lead's session),
  and ends only after the lead confirms the successor holds the work. A fresh agent with a
  handoff beats a saturated one (skill `handoff-continuity`).
