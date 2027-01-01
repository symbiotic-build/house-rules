---
name: pr-ready
description: The repeated change loop — local fast gate, push, CI as the full gate, review rounds, merge and cleanup. Use before pushing or marking a PR ready, when writing or running a review round (human or agent reviewer), when fixing review findings, and when merging a PR.
license: MIT
---

# PR Ready

One loop per change: local gate → push → CI → review round → fix → … → merge → cleanup.
Verification invariant: rules/delivery.md §Verification. Local build and test scope follows
[Local builds](../../prompts/skills/local-builds.md); reviewer test scope is in
[`prompts/roles/reviewer.md`](../../prompts/roles/reviewer.md).

## 1. Local gate (implementer or fixer)

- Dispatch each worker through one named-commit pack call:
  `/usr/bin/python3 skills/pr-ready/scripts/prompt.py --rev <commit> --repo <clone> --role <role> --target <checkout> --task <task-file> --task-source <logical-id> --out <new-run-directory>`.
  The task file contains the work item's Decisions and Pre-flight sections.
  Use `--no-target` only when there is no target. Add lenses and extra rules through
  `--lens` and `--include`; add resume notes through another `--task`.
  Use `--session` for normal lane sessions that load the live foundation.
  Retain the complete pack and manifest and send the pack bytes unchanged.
  The [compiler contract](../../prompts/README.md#one-call-pack-assembly) covers
  Git object reads, matching compiler extraction, repository loaders and failures.
- For document work, identify the reader and document kind in the task. Include the
  specification-authoring skill for design/specification authors only. Give reviewers,
  triagers and document checkers `--lens naming-readability` (or `design-spec`, which
  includes it); the review service stages only `prompts/`, `rules/` and `skills/pr-ready/`.
  Include the applicable writing rules through the selected loading path. Supply one
  representative approved passage when available. Make the task's acceptance criterion
  the naming and reader requirements, not a count of definitions, headings or retained
  expressions. Exact schema names in an input document are not a naming exception.
  Give document triagers the same acceptance requirements as reviewers. For a document
  readability repair, give its checker the complete rewritten section and worked example,
  so it can verify meaning and newly added explanations as well as preservation.
  Keep acceptance checks inside the authorized document scope and review resources.

- Prompts are lists of whole files from the [prompt collection](../../prompts/README.md).
  Expand an implementer, fixer, reviewer, triager or checker role with
  `/usr/bin/python3 skills/pr-ready/scripts/prompt.py prompts/roles/<role>.md`
  from a pinned checkout, or pass a list of `@rule house-rules:<path>` lines on stdin.
  Includes are recursive whole files; missing files, paths outside the checkout,
  section references and cycles fail the build. `--list` prints included paths.
  Dispatchers generate prompts from these source files; never maintain local copies.
- In a task part, list settled decisions with their source. List a decision that new
  evidence reopened (rules/writing.md §Claim labels) separately as open, with that evidence.
  Never override the [triage classes](../../prompts/util/triage-classes.md) for findings
  against decisions. Give a design review the measured consumer counts its premise check
  needs, or a first step that collects them.
- Run `scripts/prepare.py fix <checkout> --reviews <files...>` before fixing, or
  `scripts/prepare.py pr <checkout>` before preparing a PR (Python 3.9+). It fetches the base and
  checks ownership with `../upstream-contribution/scripts/repo-ownership.sh`. For external
  repositories or unknown ownership it reports the ownership status and how many commits
  the branch is behind, and leaves the update method to the operator; `--update` forces
  a base merge. Only confirmed owned repositories merge by default, never rebase, and
  stop on conflicts. It prints
  context and changed files grouped as source/test/docs, pointing to the repository's
  declared gates; it neither derives nor runs stack-specific test commands. `--base REF`
  overrides remote default detection. An explicit local base requires no fetch. Failed remote discovery
  uses the cached remote-tracking default branch; a failed fetch keeps the selected
  cached base. Both report stale context and skip merging even with `--update`.
  `--no-fetch --base REF` uses an already resolved base without fetching and still merges
  on owned repositories or with `--update`. Git and gh run non-interactively.
- Use the repository's declared gates (its `AGENTS.md` and the rules file it points to,
  or the CI workflow when none are declared) in CI's build profile. Rust: skill `rust-canon` §Gates.
  When using Rust Forge locally, seed fresh worktrees with `forge worktree seed` and keep
  `FORGE_STORE_VERIFY=1`, while letting release/final CI gates verify LLVM parity (`ci-build-optimization`).
  Where automated reviews use a compiler-MIR indexer that supports persistent caching and `--source-only` fallback, persist its documented cache directory across rounds and
  fall back cleanly to `--source-only` if MIR indexing is unavailable.
- Apply the local test scope in [Local builds](../../prompts/skills/local-builds.md).
  Widen targeted checks to dependents when a shared type, trait, schema or public contract
  changes; toolchain, lockfile and build-script matrices belong to CI.
- Run `python3 <installed-pr-ready-skill>/scripts/pr_hygiene.py --repo <project-checkout> --base <base> [--since <prev-head>] --fail-on-red-flag`
  (resolving `<installed-pr-ready-skill>` inside the installed `pr-ready` skill directory—e.g.,
  `~/.claude/skills/pr-ready` for Claude Code, `~/.agents/skills/pr-ready` for Codex/Kimi, or
  `skills/pr-ready` inside a House Rules checkout) as a mandatory pre-push local gate before opening
  a PR or pushing any fix round. If it exits `2`
  (`TEST_VOLUME_BLOAT`, `TEST_MONOLITH`, `PR_SIZE_BLOAT`, `FIX_ROUND_EXPANSION`,
  `FORBIDDEN_TEST_PATTERN`, or an invalidated `--since` comparison after the default branch advanced),
  do NOT push bloat upstream: replay `--since` from the post-merge/rebased commit if invalidated, or
  run a **Simplifier & Test-De-bloat specialist** pass to delete speculative defensive branches,
  extract shared fixture builders, collapse duplicate harnesses into compact table-driven unit tests,
  or split unrelated changes until it exits `0`.
- Report the exact commands, filters and pass/fail counts.

- Follow rules/delivery.md §Verification for iteration gates and renewal of invalidated verification evidence.

<a id="push-and-ci"></a>
## 2. Push and CI

- Write the PR body, review comments, replies and commit messages in the forms of skill
  `operator-writing` §GitHub text. A review-round commit states each fixed finding as
  before → now and cites no file outside the repository.
- Open every PR description with a plain-English paragraph (`>= 15` whitespace-separated
  words, no leading bullet or numbered list, heading, or copied Markdown fence) before
  any raw generic types, nested `::` module paths, repository file paths, or unexplained
  internal acronyms, followed by exact `## Problem on <base branch>` and then
  `## Changes`. This excerpt shows only the opening; put exact test commands and results
  under `## Tests`, House Rules file paths under `## Rule changes`, and optional
  implementation notes under `## Technical details`:
  ```markdown
  <Plain-English paragraph: what broke or what this adds for the user or caller,
  why it matters, and what changes.>

  ## Problem on main
  - <what went wrong, in plain words>

  ## Changes
  - <what changed, in plain words>
  ```
  Verify the body (and optional `--title` or `--mode issue|comment`, or `-` for stdin)
  locally before opening or updating a PR:
  `python3 <house-rules>/scripts/checks/pr_description.py - < body.md` (exits `0` on
  pass, `2` on failed check, `1` on argument/read error). Mechanical limits: checks
  `crates/`/`adapters/`/`src/`/`scripts/`/`docs/`/`tests/`/`apps/`/`packages/`/`skills/`/`prompts/`
  paths (not root files like `README.md` or `.github/`), angle-bracket generics (not
  Python `list[str]`), listed internal acronyms (exempting `(AC)` or `AC (phrase)`),
  and 30% code/identifier density on openings of >= 8 tokens (35% for comments; comment
  mode exempts slash commands and bodies of <= 8 words). Reviewers still judge whether
  the opening explains the change clearly and defines unfamiliar terms.
- Before publishing from a public or private repository, follow rules/core.md §Security and
  rules/opsec.md §Automated secret, infrastructure, and trace scanning to scan outgoing text
  and commit messages with `<house-rules>/scripts/check_public_infra_leaks.py`.
- Open PRs as drafts (`gh pr create --draft`) while work is in progress; mark them ready
  (`gh pr ready`) once CI passes on the exact head. Local runs give feedback while working;
  they do not gate readiness. Ready means "review this": a server-side
  review gate reviews each new head of a ready PR and ignores drafts. Draft status does
  not change the complete-fix push rule in rules/git.md.
- Push; wait for CI to finish green on the exact head commit.
- On a CI failure, reproduce only the failing tests locally. Before attributing a failure
  to the change, compare it against the default branch under the same conditions.

- Follow rules/delivery.md §Verification for CI review, failure routing and the expected-long-run exception.

## 3. Review rounds

**Where reviews run.** If the repository has a server-side review gate (a review app
running in CI), pushing triggers the review. Otherwise the agent runs the panel locally.
Required reviews are defined only in §4. Adversarial verification scope and the single-pass
rule: rules/delivery.md §Parallel work.
For externally owned repositories, always run local review rounds against the target bar and keep nothing pushed, opened, or commented upstream until the operator says ready.

**Review bar.** [`prompts/util/review-bar.md`](../../prompts/util/review-bar.md) holds the bar;
the [reviewer role](../../prompts/roles/reviewer.md) includes the review
canon: correctness and security, cost and design, code quality, waste as a blocking class, and
the House Rules a reviewer enforces. Default reviewer packs include the shared rules.
Packs compiled with `--session` receive shared rules through the live House Rules index.
Specialist dispatch follows
[Optional lenses](references/review-lenses.md#optional-lenses).

- Give the reviewer the spec sections, previous review and round task as needed
  ([review template](references/review-prompt.md)). `scripts/review-panel.sh` builds each
  reviewer's prompt with `scripts/prepare.py review`. The structured format places shared
  panel rules in part 1, byte-identical for reviewers and the triager. Both roles start
  with the same includes, beginning with the [loading paragraph](../../prompts/util/panel-loading.md).
  PR and issue context and requirements precede the change, which shows each changed
  text file whole with
  numbered lines up to a size cap. Part 7 holds the role's own instructions, then the lens.
  `--role triager` prepares the triager without a lens.
  Pack and diff retain their existing layouts. A reviewer without a verdict, a preparation
  failure or a CLI failure fails the panel. The panel requires `--rev <commit>`
  or `REVIEW_HOUSE_RULES_REV`; `--repo <clone>` or `REVIEW_HOUSE_RULES_REPO`
  selects the clone. It extracts the matching compiler and lens configuration with
  replacement refs disabled. `prepare.py review --context-only` emits task context;
  the compiler assembles role, lens, target rules and that task in one pack call.
  `--session` selects the normal-session loading path. Exact behaviour, limits and safety rules:
  [preparer reference](references/preparer.md).
- **Quick review** (`scripts/quick-review.sh`): one reviewer from family a, for small,
  well-understood changes: fix-diff check-backs after a full round, docs and configuration
  edits, CI and build fixes, small refactors. Never for a first review of a feature, access
  control, confidentiality, durability, storage, security-sensitive paths or new mechanisms.
  It refuses changes above 300 changed lines by default; a blocker or spec issue it raises
  sends the change back to the full panel after the fix. For an eligible change its approval
  completes review under §4; check-backs verify fixes under that section's merge
  exception.
- Run the targeted panel: one reviewer per target lens, spread over the model families,
  adding specialist lenses where warranted ([review panels](references/review-lenses.md)).
  Except for eligible quick reviews, the
  full panel reviews the first and final heads, and fixes to shared mechanisms or large
  diffs, subject to the own-blocker merge exception in §4; check-backs in between may be
  quick reviews. The project may require two clean rounds for security-critical changes.
  Test scope:
  [`prompts/roles/reviewer.md`](../../prompts/roles/reviewer.md).
- The fixer follows the [fixer role](../../prompts/roles/fixer.md) for accepted scope and
  the [worker pack](../../prompts/roles/implementer.md) for implementation, with commit
  cadence from rules/git.md.
  The next review names that commit or those commits and marks each prior blocker RESOLVED
  or NOT. A fixer never approves its own fix.
- Finding disposition follows the [shared review bar](../../prompts/util/review-bar.md).
  Unsettled implementation choices follow the [worker pack](../../prompts/roles/implementer.md).
- **Hosted review bots.** Review threads from bots the host runs on the PR (for example
  GitHub Copilot) are reviewer input for the next fix round, judged by the same bar. Before
  merging, the lead replies to each with the fix or the reason it is not one, and resolves it.
- **Review reassessment.** Round counting is unified here on completed review verdicts: each completed review round that produces a verdict advances the PR round counter by 1 (errored or aborted runs that produce no verdict do not consume a round). Because Round 1 reviews the initial head before any fix push, Round 3 finishes after at most two fix pushes: after three completed review rounds on one PR or design record — before pushing any fix that would start review round 4 — stop for a lead decision to simplify or split; first rerun the [premise check](../../prompts/util/premise-check.md) and record why; at most three review rounds run per PR automatically without explicit lead or operator authorization. Follow-up tracking follows the [shared review bar](../../prompts/util/review-bar.md); qualifying follow-ups are tracked before merging and never hold the merge. A slower reviewer's findings on an older head feed the next fix round; its fixer never pushes onto a head that moved. Merge eligibility has one home: §4.
- **Extra rounds and 6-round hard cap.** Only after that Round 3 reassessment may a lead or operator explicitly authorize up to three extra focused review rounds (rounds 4–6 hard cap) strictly for unresolved Critical or High defects or explicit scope blockers—never loop indefinitely on Medium or Low items, documentation wording, `#L` link drift, or test-shape nits. Without explicit authorization after Round 3, or once Round 6 finishes (whichever comes first), stop pushing PR fixes: file qualifying follow-ups as tracked GitHub issues (`Issues to file`), record settled design decisions in a PR description `## Decisions` section so future reviews do not re-open them, and conclude or escalate under §4. Do not spam `/warden review --force` or `/warden re-review --force` to bypass round caps or trigger full-PR re-audits, and reject reviewer demands for fortification theater (`#L` traceability matrices, README anchors, README-script test runners, or speculative guard wrappers; [No fortification](../../prompts/skills/no-fortification.md)).
- **Automated resolution ladder (call the operator ONLY in extreme circumstances).** Resolve every technical, bloat, and triage edge case autonomously through specialist passes and automated checks:
  1. *Local hygiene red flag (`pr_hygiene.py` exits `2`):* run a **Simplifier & Test-De-bloat specialist** pass automatically before pushing (or replay `--since` if the default branch advanced) until `pr_hygiene.py --fail-on-red-flag` exits `0`.
  2. *Round 3 circuit breaker:* automatically dispatch a fresh-context **Premise-Check & Simplification Specialist** to audit Rounds 2–3 against `no-fortification` and `test-discipline`, strip speculative branches and test bloat, split non-critical follow-ups into tracked GitHub issues, and record settled boundaries in PR `## Decisions`.
  3. *Technical `Blocking lead decisions` & conflicting findings:* resolve routine technical choices not governed by a reopened operator decision autonomously via lead/specialist adjudication and record the ruling in PR `## Decisions`; never escalate routine implementation, performance, or test-structure trade-offs to the operator.
  4. *Extreme-circumstance-only operator escalation:* interrupt the operator ONLY for (a) an unstated product/business/security-risk policy decision with no settled precedent, (b) an unresolved Critical/High defect at the Round 6 hard cap, (c) an external infrastructure/branch-protection deadlock requiring `--admin`, (d) an unavailable required reviewer model family (§4), (e) a goal resource-envelope bound or three-occurrence stop (`rules/outcome.md`), or (f) qualifying new evidence that reopens a settled operator decision (`rules/writing.md` §Claim labels).
- **Repeat defects.** Use the repair order in
  [No fortification](../../prompts/skills/no-fortification.md); the general third-occurrence checkpoint
  remains rules/outcome.md §Three-occurrence reassessment.
- **No idle gaps.** A fix run pushes and starts its review in the same job; a review that
  needs a fix starts the fix in the same job. The lead intervenes only for decisions.
- **Conflicting findings: analyze before fixing.** When reviewers' findings pull against
  each other (fixing one reopens or contradicts another), stop patching. Dispatch a
  read-only analyzer with both reports, the code, the spec and the settled decisions. It
  starts from first principles: what the mechanism is for, what the spec actually
  requires (quoted), and which findings are requirements versus a reviewer's assumption.
  Only then does it compare mechanisms and recommend one. The next fix implements that
  recommendation; a genuine spec gap goes to the operator.
- **One fixer per branch; every review feeds it.** A branch never has two fixers at once
  (parallel fixers duplicate builds and conflict). Every finished review, from any
  reviewer at any speed, joins the branch's fix queue. When the fixer is idle, the
  queued reports start the next fix round at once (a follow-up trigger). A report that
  arrives while the fixer is still early in its round (before its first full build)
  restarts that round from its working tree with every report; later ones wait for the
  next round. The fixer verifies each queued finding against the
  current head and reports which no longer hold.
- **Slow reviewers never block.** The fix round starts as soon as the reports in hand
  need one; a slower reviewer keeps reviewing its snapshot in the background, and its
  report becomes queued input. At the final head the slow reviewer still reviews, but
  only the diff since its last reviewed head. Merge eligibility: §4.

- **Current base before the final round.** Merge the default branch into the PR branch
  before its final review, so the reviewed head is what CI and the merge see.

- **Supply-chain escalation check.** Any pull request that touches `build.rs`, a
  `proc-macro` crate, `.github/workflows/`, `Cargo.toml` `git`/`path` overrides, `SKILL.md`,
  or MCP/hook configs and lockfiles requires mandatory human/security review escalation.
  Check with `python3 <installed-pr-ready-skill>/scripts/supply_chain_escalation.py --repo <checkout> --base <base>` (requires Python 3.11+).

## 4. Merge and cleanup

- **Supply-chain escalation clearance.** When
  `python3 <installed-pr-ready-skill>/scripts/supply_chain_escalation.py --repo <checkout> --base <base>`
  exits `2` on the exact head commit, merging requires recorded human or security-reviewer
  approval for that exact head commit SHA (a GitHub approval or explicit clearance comment
  citing that commit; automated bot approval alone does not clear escalation). When the
  checker exits `1`, fix the checker failure before merging rather than treating it as clean.
- **Required reviews** are the configured server-side review (Warden where used) when
  it covers the deliverable; otherwise, the lane's review. Additional reviews explicitly
  required by the project's approved review plan remain required, including both the lane
  and server-side reviews for the recorded comparison trial.
- Merge only when the required reviews approve the exact head with no Blocking items;
  an earlier approved head whose later commits only fix those reviewers' own blockers
  and pass a quick check-back may merge. CI must be green on the final head, and the
  closeout checklist must hold (`design-flow` §6).
  The no-PR-CI exception follows [Local builds](../../prompts/skills/local-builds.md).
  When a required reviewer model family is unavailable, the operator decides how to
  proceed; the missed review runs after that family returns. Pin the head
  (`gh pr merge <n> --match-head-commit <sha>`) in the repository's merge style. No
  auto-merge unless the operator asked.
- **Rule changes travel in the merge commit (House Rules repository).** A House Rules pull
  request that changes rule text merges with its Rule changes section as the merge commit
  body. Run the steps in order and stop at the first failure:
  1. **Make a folder for this landing:** `d=$(mktemp -d)`.
  2. **Fetch the body:** `gh pr view <n> --json body --jq .body > "$d/body.md"`.
  3. **Extract the section:** `python3 skills/pr-ready/scripts/rules_changelog.py --section < "$d/body.md" > "$d/section.md"`.
     It exits 1 when the body has no Rule changes section.
  4. **Merge:** `gh pr merge <n> --merge --match-head-commit <sha> --body-file "$d/section.md"`.

  [rules_changelog.py](scripts/rules_changelog.py) prints the rules changelog from those merge
  commits; `--check` lists rule-changing merges that lack the section. Other repositories keep
  their own merge style.
- Then update the tracking item, delete the branch, and remove the lane (skill
  `agent-lanes` §Lane cleanup).

- When all reviewer families approve, CI passes, and deployment is documented routine procedure, finish landing.
- Merge within rules/git.md delivery authority, deploy, verify after deployment, then report changes.
- Do not hand routine landing steps to the operator.
