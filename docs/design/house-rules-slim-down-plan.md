# House Rules Slim-Down Plan (Draft)

Status: draft architectural proposal (target branch stays unmerged while release-freeze pins remain active).

## Problem

`house-rules` is consumed in three distinct ways:
1. Interactive coding sessions and benchmark runs load concise rules (`rules/`), standalone skills (`skills/`), and flat task-matched compiled packs (`prompts/packs.json` + `skills/pr-ready/scripts/prompt.py`).
2. Repository syncing and host hygiene run small self-contained scripts (`scripts/sync.py`, `scripts/session_context.py`, `scripts/check_skill_graph.py`, `scripts/scan_secret_leaks.py`, `scripts/check_public_infra_leaks.py`).
3. Automated PR review and spec/check tooling live in four large multi-purpose Python modules under `scripts/` and `skills/*/scripts/`.

Measured line counts in this checkout (after removing superseded CLI panel wrappers and host-specific doctors):
- Total Python under `scripts/` and `skills/`: `33,045` lines (`14,226` implementation + `18,819` tests). *(Pre-removal baseline included `review-panel.sh`, `quick-review.sh`, `grok_final.py`, `review-panel-models.py`, `rust_local_build_doctor.py`, and their dedicated test suites.)*
- Four largest Python frameworks (`7,589` implementation lines alone):
  1. `skills/spec-writing/scripts/spec_docs.py`: `2,355` lines
  2. `skills/pr-ready/scripts/prepare.py`: `2,115` lines
  3. `scripts/house_rules.py`: `1,697` lines
  4. `skills/repository-checks/scripts/checks.py`: `1,422` lines
- Core markdown compiler, sync, session, and leak/graph guardrails (`3,714` implementation lines total):
  - `skills/pr-ready/scripts/prompt.py`: `934` lines
  - `scripts/sync.py`: `956` lines
  - `scripts/session_context.py`: `701` lines
  - `scripts/scan_secret_leaks.py`: `565` lines
  - `scripts/check_skill_graph.py`: `297` lines
  - `scripts/check_public_infra_leaks.py`: `261` lines

## What This Draft Removes Immediately

1. **Superseded local panel launchers and host-only doctor scripts:**
   - `skills/pr-ready/scripts/review-panel.sh`
   - `skills/pr-ready/scripts/quick-review.sh`
   - `skills/pr-ready/scripts/grok_final.py` (+ `test_grok_final.py`)
   - `skills/pr-ready/scripts/review-panel-models.py`
   - `skills/pr-ready/scripts/test_prepare_panel.py`
   - `scripts/rust_local_build_doctor.py` (+ `scripts/test_rust_local_build_doctor.py`)
2. **Stale CI setting:** removed unused `fathom_preload = false` from `.spaceport/pipeline.toml`.
3. **Updated skill/spec/CI references:** cleaned dead relative links and removed `test_rust_local_build_doctor.py` from `.github/workflows/checks.yml`.

> **Pre-merge requirement for local-only doctor scripts:** before merging this branch, copy `scripts/rust_local_build_doctor.py` into the untracked local overlay directory (`custom/scripts/rust_local_build_doctor.py`) and update the matching local skill path there so local developer installations continue working with zero breakage.

## Phased Modular Separation Plan (Next PRs)

Any follow-up extraction MUST preserve **100% interface compatibility** for existing automated review and benchmark callers:
- `skills/pr-ready/scripts/prepare.py` (CLI + `review`, `base`, `rule-lenses`, `check-prompt`)
- `skills/pr-ready/scripts/prompt.py` (`--profile`, `--tier`, `--include`, `--exclude`, `--role`, `--lens`, `--assignment`, `--out`)
- `skills/pr-ready/scripts/review-panel.lenses` and `prompts/packs.json`
- `scripts/sync.py` and `scripts/check_review_staging.py`

Recommended extraction order:

1. **Phase 1 — Extract `spec_docs` (`2,355` L) + spec-system test suite into standalone `symbiotic-build/spec-docs` (or internal `tooling/spec_docs`):**
   - Keep `skills/spec-writing/scripts/spec_docs.py` as a minimal CLI shim (or pinned `uv`/`pip` invocation) if external repos still call that path directly, and keep `prepare.py`'s existing fallback when `REVIEW_PYTHON` / checker deps are absent.
   - Moves `~2,355` impl lines + spec-checker unit tests out of the core rules repo.
2. **Phase 2 — Extract `checks.py` (`1,422` L) and Git/agent hook installers into `repository-checks` tooling:**
   - Separate rule/skill prose (`skills/repository-checks/SKILL.md`, `rules/`) from the hook/check engine; keep only fast generic repository safety gates (`check_skill_graph.py`, `scan_secret_leaks.py`, `check_public_infra_leaks.py`) directly in `scripts/`.
3. **Phase 3 — Separate `house_rules.py` (`1,697` L) vs `sync.py` (`956` L) + `session_context.py` (`701` L):**
   - Split layered external-repo cache/sync CLI out of `house-rules` once pinned `session_context.py` callers migrate, keeping `sync.py` lean (`install`/`sync` of `rules/`, `skills/`, and `custom/`).
4. **Phase 4 — Slim `prepare.py` (`2,115` L) into pure review-context extractor + shared library for automated review callers:**
   - Keep `prepare.py` + `prompt.py` + `packs.json` + `review-panel.lenses` at a stable CLI contract, or install `prepare.py` cleanly as the automated review caller's own helper library once `prompt.py` (pack compilation) stays the sole rule-compiler entrypoint in `house-rules`.

## Compatibility & Verification Invariants

Every modularization step must keep passing:
- `scripts/check_skill_graph.py --repo .` (`0` broken links, `0` skill cycles)
- `scripts/scan_secret_leaks.py --repo .` (`0` findings)
- `scripts/check_public_infra_leaks.py --repo .` (`0` findings)
- `scripts/check_review_staging.py` (compatibility smoke check for automated review role/lens preparation)
- `skills/pr-ready/scripts/prompt.py --profile <profile> --tier <tier>` deterministic pack compilation tests
