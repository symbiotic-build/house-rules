---
name: bench-discipline
description: Design and interpret controlled benchmarks, evaluations, A/B tests, and tuning sweeps with production-valid inputs, appropriate uncertainty, and bounded costs. Use for comparative experiments, not as a prerequisite for a simple bug reproduction.
license: MIT
---

# Bench Discipline

Plan each campaign's decision, arms, stopping boundaries, and metrics before running;
this skill executes and interprets controlled comparisons. If conditions change enough during
execution to invalidate the plan, stop relying on new results, revise and record the updated
plan as a new claim in the work item (preserving earlier claims in history) before continuing, and
label exploratory findings honestly.

Paid experiments run autonomously inside the approved envelope (rules/outcome.md §Resource envelopes); crossing it requires a proposed expansion, never a silent reduction of rigor.

**Waste is never answered by reducing rigor.** Making yourself less capable is not
hardening.

Retrieval evaluations also apply the [retrieval rules](references/retrieval-evals.md).

## Production-valid comparisons

- The evaluated system must use only information available at its intended production
  boundary. Keep held-out answers, labels, and test-only identifiers out of its prompts,
  training examples, routing, and heuristics. Keep evaluation access separate.
- Category routing, regex extraction, and other deterministic logic are valid when they
  implement a production requirement using production-available inputs. Document the
  requirement and evaluate generalization; never special-case held-out items to raise
  their scores.
- Use designated development data for tuning and independent evaluation data for the
  claimed generalization result. Record prior exposure and reuse limitations when an
  independent holdout is unavailable.
- Never tune to match broken gold — cross-check a "miss" against raw source first.
  Cross-check suspicious labels against the raw source and benchmark specification.
  Record label corrections separately so they do not masquerade as system improvement.
  An oracle or gold-assisted diagnostic may estimate a stage's headroom, but label it as
  diagnostic and keep its artifacts separate from production-valid comparisons.

## Controls and attribution

- State the hypothesis, intended decision, acceptance criterion, and independent variable
  before launch. Preserve other relevant conditions across arms: inputs, software,
  configuration, measurement process, hardware, and runtime conditions. A model, judge,
  concurrency level, or dataset can itself be the declared variable; explain what that
  comparison measures and what it cannot isolate.
- Choose an appropriate baseline or control. A feature-off arm is useful when it isolates
  the feature; a no-op or oracle is useful only when it answers the actual question.
  Before accepting a baseline or control, verify its resolved workload and effective
  configuration. Check a representative required path in the produced artifact.
  Record effective features, optimization and cache state when they affect the comparison.
  A successful command or requested flag alone proves none of these conditions.
- Prefer a single changed factor when attributing a mechanism. A planned factorial or
  bundled comparison is valid; attribute conclusions only as narrowly as the design
  supports and investigate interactions when they matter to the decision.
- Prove the change took effect through effective configuration, executed paths, or output
  artifacts. A large change with little effect warrants a wiring check, but may also be
  a valid null result or insufficient precision; distinguish them with evidence.
- The baseline run is the bare default run — zero tuning env vars; flags exist only
  for the lever under test. When a default flips, re-baseline — scores across a default
  change are not comparable; running the old value afterwards is a pinned, named test.
- Keep experiment settings explicit and reproducible. Name the baseline configuration;
  do not silently change shipped defaults to simplify a benchmark command (rules/core.md
  §Autonomy).
- When drift, setup failure, or a configuration error affects a run, identify the affected
  measurements, record their validity limits, and repeat only the comparisons whose evidence
  is no longer usable. Preserve the original artifacts and the correction. Never silently
  fall back from a failing experimental arm to a degraded or baseline arm and continue paid
  execution; abort the failed launch immediately, withhold unstarted queued launches for
  that arm, and handle any separate progressing paid work under
  [rules/delivery.md §Verification](../../rules/delivery.md#verification).

## Measurement and uncertainty

- Choose the metric, direction, aggregation, sampling unit, pairing, and uncertainty
  method for the workload and decision. Means, quantiles, ranks, and rates answer
  different questions; no single summary is universally preferred.
- Determine repeat counts from observed variability and the precision needed for the
  decision, within the approved budget. A deterministic check may need no replicates;
  one noisy observation usually supports exploration rather than a reliable comparison.
- Select timing precision and measurement environments under
  [rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work).
- For a multi-phase performance change, record time, peak resident memory, output size
  and dominant structures by phase. Name each structure's owner and last use.
  Release it after that use. When live payload and resident memory diverge materially,
  inspect allocator statistics to distinguish live allocation, retained pages and reservations.
  Explain changed item counts before comparing bytes per item.
  Do not tune structures scheduled for removal unless they block the current step.
- For evaluations and tuning of agent or model behavior, use the baseline's existing
  runs. Do not rerun a baseline or add replicates by default. Add one only when the
  decision turns on a difference no larger than the spread already seen between runs;
  name that reason and its cost before launching. Compare which items each arm gets
  right, not only totals: a lost or gained item shows without replicates. Measured
  performance runs (timing, throughput, memory) keep their own noise controls.
- Account for dependencies such as repeated requests for the same item or shared seeds.
  Pair comparable units when appropriate. Reusing stored stochastic outputs isolates
  downstream effects; resampling them measures a different source of uncertainty.
- Report sample size, relevant spread or uncertainty, effect size, and limitations beside
  the result. Overlapping or separated sample ranges alone do not establish a win or a
  null effect. If the evidence cannot resolve the decision, say so; propose a more
  informative design within the resource envelope rather than declaring a winner.
- Predefine any subgroup analysis used for a decision where feasible. Label exploratory
  slices as exploratory and avoid treating repeated searches for a favorable subset as
  independent confirmation.

## Cost ladder — cheapest useful evidence

- Start with existing artifacts, a single-item probe, or a small smoke workload when it
  can answer the question. Scale when the next run provides decision-relevant evidence,
  including confirmation of a null result or a correctness check.
- **Progressive ramp-up with mandatory post-pass physical inspection (benchmarks, evaluations, and tuning sweeps):**
  Whenever a campaign scales (paid or `$0`/local), design the harness to **reuse** valid
  prior-stage outputs so zero completed work is wasted, advance in order through the four
  gated stages—and stop once inspection confirms an earlier stage satisfies the planned
  decision or stopping criterion (keeping measured performance run concurrency/serialization
  rules in [rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work)):
  1. **Stage 0 — `$0` Pre-Flight Verification (`100%` of target fixtures) + Inspection:**
     Verify setup, tool/index health (exit `0` plus verified non-empty required artifacts such
     as repository indexes), offline dependencies, prompt/config hashes, and harness wiring
     across **every** target fixture at `$0` before spending any money, and physically inspect
     the `$0` outputs (never trust dataset or fixture names). Under the **hard fail-fast gate**,
     any setup, index, or tool failure in an experimental arm aborts the failed launch
     immediately and withholds unstarted queued launches for that arm (handling any separate
     progressing paid work under
     [rules/delivery.md §Verification](../../rules/delivery.md#verification))—never silently fall
     back to a degraded or baseline arm and keep burning paid API or subscription tokens.
     Enforce pre-flight invariants in runner code so any launch exits nonzero before a paid
     model call when: (a) a turn limit is configured below the default 250-turn floor on a real
     agent evaluation (leaving ceilings unconfigured while debugging inside an approved task under
     [rules/delivery.md §Verification](../../rules/delivery.md#verification) is not blocked, and
     an approved resource envelope under
     [rules/outcome.md §Resource envelopes](../../rules/outcome.md#resource-envelopes) may
     explicitly set a lower ceiling), (b) a required tool or MCP readiness gate fails on a
     tool-assisted arm (for example, a `--require-<tool>-mcp` check verifying binary presence and
     protocol handshake), or (c) a staged binary, compiled pack, or archive filename/digest
     diverges from its pinned target revision (for example, comparing the deployed binary
     SHA-256 against the expected digest or archive entries against a pin manifest). An explicit
     smoke-test override flag (for example, `--allow-short-turns-smoke`) relaxes only the
     250-turn floor for intentional short smoke tests; tool/MCP handshake verification and
     binary/archive digest-pin checks remain required for those runs. Any evaluated agent run
     with a configured turn limit that exhausts its turns must record a structured exhaustion
     flag and error code (for example, `max_turns_exhausted: true` and
     `error_code: "max_turns_exhausted"`) and emit an explicit error or alert in telemetry instead
     of treating turn exhaustion as a clean completion. For these added Stage 0 pre-flight rules:
     the digest-pin gate applies before any paid benchmark or evaluation run that stages binaries,
     packs, or archives (excluding `$0` local unit tests and un-staged `$0` microbenchmarks);
     the configured turn-limit floor and exhaustion-telemetry rules apply to multi-step agent
     evaluation harnesses (excluding single-prompt probes without a turn loop and `$0` unit
     tests); and the tool/MCP readiness gate applies to tool-assisted evaluation arms.
  2. **Stage 1 — Tiny Trial Pass (`1–2` items) + Mandatory Post-Pass Physical Inspection:**
     Run only `1–2` items end-to-end (reusing valid trial outputs), then **stop and physically
     inspect** raw outputs, tool traces, timings, spend, error logs, and actual model writings
     or diffs—never relying on regex checks or aggregate pass counts alone.
  3. **Stage 2 — Small Chunk (`~4–6` items) + Post-Pass Inspection:** Only after Stage 1 passes
     physical inspection, run a small chunk (`~4–6` items, reusing Stage 1 results) and
     re-inspect anomalies, setup error rate, variance, and actual raw outputs. Any unexpected
     failure or suspicious pattern triggers a **hard stop** (withholding unstarted queued
     launches and handling progressing paid work under
     [rules/delivery.md §Verification](../../rules/delivery.md#verification)) before scaling.
  4. **Stage 3 — Progressive Parallelization (Chunked Ramp-Up):** Increase batch size and
     parallelism progressively across chunks with physical inspection checkpoints between
     chunks (reusing valid prior results)—never launch a full fan-out cold.
- Reuse valid compatible artifacts and resume completed stages. A planned independent
  replicate is new evidence, not redundant work. Inspect in-flight work before launching
  duplicates; obey the approved concurrency and stop conditions. Paid runs may run in
  parallel inside the approved envelope. Before a new run of the same experiment starts,
  finish or cancel its in-flight run. The agent chooses which, by best judgment.
  Paid-run parallelism does not cover benchmarks or measured performance runs: [rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work).
- Validate a judge or grader against its specification and representative source-backed
  examples before trusting it. Inspect relevant raw traces when aggregate results are
  surprising; use `failure-forensics` for an unexplained failure or regression.
- **No regex or keyword-matching gates on unstructured model outputs:** Regexes, substring
  scans, and keyword or tag counts (such as `"I think"` matches or `` `FACT` `` counts) are
  **forbidden** as validation or acceptance gates on unstructured model outputs (prose
  quality, factualization, hedging, reasoning quality, hallucination claims, or review
  thoroughness). Every automated evaluation gate must use either:
  1. **Structured validated output:** an explicit machine-readable contract (such as JSON
     schema validation, compiler/test exit codes, or strict parser headers), **or**
  2. **Model-based judge or pairwise ranking:** including cheap or `$0` local tiny judge
     models, calibrated against representative source-backed examples—always paired with
     direct physical inspection of exported raw model outputs, diffs, and traces during
     Stage 1 and Stage 2 trials.
- Use current provider units and pricing for estimates, and distinguish estimated cost
  from billed cost.

## Execution and record

- Label resource numbers as acceptance targets, regression stops or safety limits.
  An acceptance target defines success; missing it alone does not stop measurement.
  A regression stop names its comparable accepted baseline, measurement boundary,
  threshold and minimum useful run size. Safety limits may require immediate stops.
  Paid-run stop authority remains in [rules/delivery.md §Verification](../../rules/delivery.md#verification).
- Compare each candidate with the preceding accepted step and the campaign baseline.
  Declare expected cost increases and their reasons before launch.
  Record who stopped a run and why.
- Match the build profile, workload, and concurrency to the deployment or study question.
  Define expected resource behavior before diagnosing serialization or low utilization.
  Measured-run concurrency and overlap: [rules/delivery.md §Parallel work](../../rules/delivery.md#parallel-work). This skill does not
  relax stronger shared-host, provider, or hardware restrictions.
- Checkpoint expensive or non-reproducible stages according to the continuity policy.
  Record with each run: revision, effective configuration, dataset version, seed when
  applicable, model/provider settings, measurement environment, output paths, actual
  usage and cost, deviations from the plan, and the next decision.
- Keep each run's tried → result → verdict record in the work item, and in the campaign
  ledger for sustained iteration. Store large or sensitive run
  artifacts under the project's retention policy and link the evidence.
