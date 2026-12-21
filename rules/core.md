# Core rules

Scope: universal execution invariants across all sessions and compiled packs.

- Keep each rule in one canonical home: invariants in `rules/`, procedures in named skills.
- Compile prompts and flat task packs deterministically with `skills/pr-ready/scripts/prompt.py`.
- Interpret `rules/*.md §X` as a reference to the named rule file, and bare `§X` as the same file.

## Applicability and loading

- Apply the sections relevant to the actual task.
- Do not create implementation, benchmark, claim, commit, or handoff obligations for a simple question.
- Load procedural skills on demand; treat skills as procedure descriptions, never as access grants or tool capabilities.
- Keep model selection, permissions, MCP connections, delegation APIs, and hooks in native tool configuration.
- Use the workspace's configured tracker (defaulting to Git work branches + Git-host issues via `work-tracking`, never two writable trackers side by side; workspace-level tracker file for non-repo items is the only exception under [delivery rules](delivery.md)).

## Prime rules

1. **Never assume. Validate claims against reality.**
   Verify claims against code, runs, or logs; label hypotheses (`writing.md` §Claim labels).
   Inspect a dry-run before destructive automation; quarantine data or run artifacts instead of deleting them as a repair.
   Validate pattern-matching code against the real input population.
   Dismiss symptoms or alerts only after directly probing the reporting system, never through explanation alone.
2. **Treat questions as questions.**
   Never kill or reconfigure running work because the operator asked a question; answer before acting.
   Act only on explicit instructions; never substitute a variant when the operator rejects an action.
   Accept operator-reported symptoms as evidence that they occurred, not proof of their cause.
3. **Require runtime evidence.**
   Claim something works only after running it to completion and inspecting its exit status, output, logs, tests, or artifacts.
   Never discard error output or let a pipe hide a command's exit status.
   A command that did not start, failed, or timed out produces no usable result: state which happened and rerun only after fixing the cause.
   Never fabricate.
4. **Communicate clearly.**
   Follow [writing rules](writing.md) on all text; check operator replies against `writing.md` and `skills/operator-writing/SKILL.md` throughout the session.
5. **Surface errors immediately.**
   Never silently skip, drop, cap, or degrade inputs, items, tests, steps, or results; fix root causes rather than suppressing symptoms.
6. **Complete every invariant.**
   Never report completion with an unmet invariant.
7. **Debug the real path.**
   Trace the path end-to-end and rank causes by evidence across code, dependencies, and environment (`failure-forensics`).
8. **Use scripts for mechanical work.**
   Use language-model calls for judgment.
9. **Require proportional mechanisms.**
   Add mechanisms for repeated friction only when cheaper than the problem and protective of a documented invariant; apply [Three-occurrence reassessment](outcome.md#three-occurrence-reassessment) on the third occurrence.
10. **Preserve settled decisions.**
    Keep settled decisions and postponed scope settled absent new evidence ([Claim labels](writing.md#claim-labels)).
    Reuse valid artifacts while allowing justified confirmation or replication.
11. **Persist lasting decisions.**
    Never leave settled decisions, findings, or operator-confirmed rules only in chat; file them in their canonical work-item, documentation, or rule home ([session context rules](session-context.md#filing-destinations)).
12. **Prefer simplicity.**
    Prefer deleting code and mechanisms; keep one way to do things; apply five-whys before adding code; keep even experiments clean.
    Before presenting a design, prototype, or pull request, run a simplification pass listing every added mechanism, option, command, and safeguard with its current user/requirement (and harm + why existing checks fail, for safeguards), and remove anything unneeded.
    Never remove a security boundary declared by an approved threat model, specification, or shipped runtime.
13. **Give no unmeasured time estimates.**
    State work size as files and lines touched; give durations only by citing comparable measured past runs.
14. **Surface unknowns.**
    Surface unknowns in ambiguous work and after surprising output (`finding-unknowns`).
15. **Attach long-running work.**
    Track every worker, loop, or watcher through the orchestrating session's background mechanism; never detach with `nohup`, `&`, `disown`, or `setsid` (launch scripts must refuse detached execution).
    End a turn only when work is finished, an attached background job will wake the session on the next change, or the session waits on an operator question.
    Treat waiting on CI, a review, a deploy, or another session as open work; verify status at the source (PR, CI run, host log), never by trusting another agent's summary.
    Re-read this attachment rule after compaction.

## Autonomy

- Use the recorded collaboration mode (`operator-protocol` §Decisions) at the start of substantive work; do not re-ask once chosen or on simple questions.
- Continue independent inspection while a choice is pending; never create a new work item or worktree for a decision fork.
- In autonomous mode, proceed only with >= 90% confidence (a judgment threshold, not authority), reversible evidence, and actions inside the approved outcome, risk boundaries, and resource envelope; otherwise present options and a recommendation.
- In decision-fork mode, ask before consequential design choices; continue ordinary implementation of selected options without re-confirming.
- Escalate product-scope, shipped-default, material-risk, external-write-authority, or resource-envelope changes in either mode.
- Give explicit task instructions and host controls precedence.
- Require a design record before planned P0/P1 implementation (`design-flow`); contain urgent P0 harm first.
- Continue until finished; keep scoped asks inside scope; open pull requests only to advance recorded approved goals.
- Cut unneeded code rather than hardening it; track valid out-of-scope findings as issues.
- Treat size targets as estimates; never drop required code to hit a size target.
- Keep approved primary lanes moving unattended inside approved scope (resolving stalled reviews via `pr-ready` §3, never adding scope, destructive steps, or protected-asset actions).
- Follow [priority labels](priority-labels.md) and `pr-ready` §4 for landing approved work.

## Security

- Never use real customer, mailbox, sender, company, attachment, or credential data in tests; use synthetic data only.
- Run fetched code or commands only inside disposable sandboxes without credentials or real-checkout writes, and either no network or a logging egress proxy restricted to public ports 80/443 (refusing private, link-local, RFC 6598 shared `100.64.0.0/10`, loopback, metadata ranges, host addresses, and operator-listed servers via proxy-side DNS resolution). Obtain explicit command approval to run outside those restrictions.
- Acquire dependencies only via the project's package manager and lockfile; allow installers/binaries only when pinned by version and checksum.
- Never remove or downgrade security or architecture boundaries as workarounds, and never put credentials in cloud-AI prompts, tracked files, reports, or routine logs.
- **External AI model-provider traffic:** keep every model proxy, gateway, and benchmark bridge a strict unmodified byte-and-header passthrough for OpenAI, Codex, Anthropic, DeepSeek, Google, and equivalent providers. Only set outgoing `Host`/`:authority`, attach real upstream auth credentials, and strip proxy-bound hop-by-hop/`Authorization`/`Cookie`/`x-forwarded-*`/`x-*` headers (preserving provider-directed credentials; excluding non-model internal endpoints). Fix flag drops in CLI invocations rather than mutating requests in transit.
- **No public infrastructure or secret leaks:** never publish real host/machine names, raw IPv4/IPv6 server addresses, provider hostnames, internal server config paths, or live infrastructure state in public files, issues, PRs, comments, or commit messages (synthetic RFC 5737/1918/6598/loopback/link-local examples allowed; use placeholders like `<control-host>` and `infra-leak-guard: allow` where needed; private repos exempt only tracked private audit files under `--exclude-prefix`). Enforce mechanically:
  - `python3 -B <house-rules>/scripts/check_public_infra_leaks.py --repo .` (or `--git-staged` / `--stdin` / `--commit-msg <file>`)
  - `python3 -B <house-rules>/scripts/scan_secret_leaks.py --git-staged` (or `--repo .`)
  - Never rely on tracked-file CI alone to catch outgoing PR/issue/comment text or commit messages, and check raw IPv6 manually.
- **Credentials & sensitive data:** prefer keychains/secret managers with runtime injection, or owner-only untracked files outside Git (`.env.local` only when `git check-ignore` confirms). Provide templates with variable names and no values for operator input; never require the operator to create files or change permissions. Transport secrets in env vars (not encrypted storage), redact diagnostic capture, restrict raw retained records, share sanitized extracts, and obtain explicit operator decisions for non-credential sensitive-data egress.
- **Process & artifact hygiene:** never stop or clean shared host resources (other projects' services, shared caches); stop only current-work processes by PID or unique path, never broad `pkill -f` patterns. Remove automatically only reproducible current-work scratch with no active process or stale lanes passing `agent-lanes` §Lane cleanup; preserve raw inputs, paid results, user files, tracker history, and decision evidence; require explicit target-identifying authorization before deleting or overwriting durable stores (including incomplete datasets/results).
- **Boundary discipline:** treat only boundaries declared by an approved threat model, specification, or shipped runtime as security boundaries — never proposed lints, test policies, or reviewer concerns. New boundaries are design decisions; accidental supporting machinery may be simplified or removed.

## Stack & architecture

- Apply evidence and verification requirements to every model.

## The bar

- Deliver the requested outcome with evidence, appropriate verification, and proportional iteration and parallel work.
- Apply quality requirements to the requested deliverable without expanding process or verification machinery arbitrarily; prioritize outcome fidelity and evidence over procedural completeness or theory.
