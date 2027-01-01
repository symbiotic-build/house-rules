#!/usr/bin/env python3
"""Unit tests for pr_description.py."""
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_description  # noqa: E402

FATHOM_1155_OLD = """\
Refs #1150

## Summary

### Part A — Partial commit of proven-converged SCC summaries when another SCC hits `MAX_SUMMARY_ITERS`
- Track `unstable_scopes: FxHashSet<usize>` across fixed-point rounds in `adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/mod.rs`: whenever a round hits `MAX_SUMMARY_ITERS`, insert remaining `dirty_scopes` and their reverse closure over `dependents_of` into `unstable_scopes`.
- Pass `excluded_scopes: &FxHashSet<usize>` into `TaintSummaryCache::commit_to_cache` in `adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/summary_cache.rs`.
"""

FATHOM_1155_GOOD = """\
Refs #1150

Stops taint analysis from throwing away finished cache entries when one large function hits the step limit, and adds an opt-in time cap so `vesmir review-map` still returns the rest of the pull request map instead of timing out after 4 minutes.

## Problem on main
- On `symbiotic-memory#257`, one giant function hit the solver step limit during the first taint check, wiping cached results for about 4 095 unrelated functions that had already finished.
- Later taint checks had zero cache hits and repeated about 80 s of work from scratch until Warden killed the command at 240 s.

## Changes
- **Keep finished cache entries:** exclude only the unfinished function and callers that depended on it, saving results for all unrelated functions.
- **Add opt-in time limit (`--taint-budget-ms`):** off by default; when passed, stop taint analysis cleanly at the limit and still return the rest of the map.

## Technical details
- `unstable_scopes: FxHashSet<usize>` in `adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/mod.rs`
- `TaintSummaryCache::commit_to_cache` in `adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/summary_cache.rs`
"""

GITHUB_TEXT_EXAMPLE = """\
Title: fix(recovery): publish manifests atomically and fail closed on a damaged manifest

Publishes the manifest atomically and validates it on open, so a crash or a full disk can
no longer make recovery delete segment data. Addresses finding 2 of #789.

## Problem on main
- Version::Save writes manifest.N in place; the stream close is never checked.
- Decode accepts a file cut at any field boundary, including 0 bytes.

## Changes
- **Atomic publish:** write manifest.N.tmp, check every write, sync and close, rename, sync directory.
"""


class PrDescriptionTest(unittest.TestCase):
    def test_fathom_1155_old_body_fails(self):
        errs = pr_description.check_pr_description(FATHOM_1155_OLD)
        rules = {r for r, _ in errs}
        self.assertIn("plain_opening", rules)
        self.assertIn("required_sections", rules)

    def test_fathom_1155_good_body_passes(self):
        self.assertEqual(pr_description.check_pr_description(FATHOM_1155_GOOD), [])

    def test_github_text_example_passes(self):
        self.assertEqual(pr_description.check_pr_description(GITHUB_TEXT_EXAMPLE), [])

    def test_rejects_bullet_only_opening(self):
        body = "- Fixed stuff in the parser and stopped it from crashing on empty inputs.\n\n## What broke\n- It crashed.\n\n## What changed\n- Fixed it.\n"
        rules = {r for r, _ in pr_description.check_pr_description(body)}
        self.assertIn("plain_opening", rules)

    def test_rejects_generic_type_and_path_in_opening(self):
        body = (
            "Updates unstable_scopes: FxHashSet<usize> inside adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/mod.rs "
            "so callers keep their entries when a function hits the limit.\n\n"
            "## Problem on main\n- Slow.\n\n## Changes\n- Fast.\n"
        )
        errs = pr_description.check_pr_description(body)
        msgs = "\n".join(m for _, m in errs)
        self.assertIn("FxHashSet<usize>", msgs)
        self.assertIn("adapters/rust/vesmir-mirgraph/src/v2/taint/dataflow/mod.rs", msgs)

    def test_rejects_unexplained_acronym_and_allows_defined(self):
        bad = (
            "Improves caching for each SCC during pull request analysis so later checks stay fast "
            "and never discard finished work.\n\n## What broke\n- Slow.\n\n## What changed\n- Faster.\n"
        )
        self.assertIn("no_unexplained_acronyms_opening", {r for r, _ in pr_description.check_pr_description(bad)})
        good = (
            "Improves caching for each strongly connected component (SCC) during pull request analysis "
            "so later checks stay fast and never discard finished work.\n\n## What broke\n- Slow.\n\n## What changed\n- Faster.\n"
        )
        self.assertEqual(pr_description.check_pr_description(good), [])

    def test_rejects_jargon_dense_opening(self):
        body = (
            "Tracks `dirty_scopes`, `unstable_scopes`, `excluded_scopes`, `dependents_of`, "
            "`commit_to_cache`, and `run_summary_fixed_point` for callers.\n\n"
            "## Problem on main\n- Slow.\n\n## Changes\n- Fixed.\n"
        )
        self.assertIn("no_jargon_soup_opening", {r for r, _ in pr_description.check_pr_description(body)})

    def test_cli_exit_codes(self):
        script = Path(__file__).with_name("pr_description.py")
        r_bad = subprocess.run([sys.executable, str(script), "--stdin"], stdin=None, input=FATHOM_1155_OLD, text=True, capture_output=True)
        self.assertEqual(r_bad.returncode, 2)
        self.assertIn("pr_description: refused", r_bad.stderr)
        r_ok = subprocess.run([sys.executable, str(script), "--stdin"], stdin=None, input=FATHOM_1155_GOOD, text=True, capture_output=True)
        self.assertEqual(r_ok.returncode, 0)


if __name__ == "__main__":
    unittest.main()
