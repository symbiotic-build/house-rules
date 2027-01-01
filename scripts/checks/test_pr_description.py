#!/usr/bin/env python3
"""Synthetic unit tests for pr_description.py."""
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_description  # noqa: E402

BAD_PR = (
    "Refs #101\n\n## Summary\n"
    "- Track `unstable_items: FxHashSet<usize>` in `crates/analyzer/src/solver/mod.rs`.\n"
    "- Pass `excluded_items` into `SummaryCache::commit_all`.\n"
)
GOOD_PR = (
    "Refs #101\n\n"
    "Stops the analyzer from throwing away finished cache entries when one large function hits "
    "the step limit, and adds an opt-in time cap so the review command still returns the rest of the report.\n\n"
    "## Problem on main\n- One giant function wiped cached results for unrelated functions.\n\n"
    "## Changes\n- Save verified results for unrelated functions and add an opt-in time limit.\n\n"
    "## Technical details\n- `SummaryCache::commit_all` in `crates/analyzer/src/solver/cache.rs`.\n"
)


class PrDescriptionTest(unittest.TestCase):
    def test_pr_cases(self):
        cases = [
            ("bad_pr", BAD_PR, {"plain_opening", "required_sections"}),
            ("good_pr", GOOD_PR, set()),
            ("leading_bullets", "- Fixed `Vec<u8>` in `crates/a/b.rs`.\n\nReadable text below should not hide bullets from the check.\n\n## Problem on main\n- Broke.\n\n## Changes\n- Fixed.\n", {"plain_opening"}),
            ("fenced_template", "```markdown\nStops the analyzer from discarding finished work on large files when one function hits the limit.\n\n## Problem on main\n- Slow.\n\n## Changes\n- Fast.\n```\n", {"plain_opening", "required_sections"}),
            ("reordered_headings", "Stops the analyzer from discarding finished work on large files when one function hits the limit.\n\n## Changes\n- Fast.\n\n## Problem on main\n- Slow.\n", {"required_sections"}),
            ("extra_heading_words", "Stops the analyzer from discarding finished work on large files when one function hits the limit.\n\n## Problem\n- Slow.\n\n## Changes in dependencies\n- Fast.\n", {"required_sections"}),
            ("hyphenated_14_words", "Stops command-line flags from disappearing after an update so users can keep their settings.\n\n## Problem on main\n- Vanished.\n\n## Changes\n- Kept.\n", {"plain_opening"}),
            ("generic_and_path", "Updates unstable_items: FxHashSet<usize> inside crates/analyzer/src/solver/mod.rs so callers keep finished entries.\n\n## Problem on main\n- Slow.\n\n## Changes\n- Fast.\n", {"no_jargon_soup_opening"}),
            ("unexplained_acronym", "Improves caching for each SCC during pull request analysis so later checks stay fast and clean.\n\n## Problem on main\n- Slow.\n\n## Changes\n- Faster.\n", {"no_unexplained_acronyms_opening"}),
            ("defined_acronym", "Improves caching for each strongly connected component (SCC) during pull request analysis so checks stay fast.\n\n## Problem on main\n- Slow.\n\n## Changes\n- Faster.\n", set()),
            ("jargon_dense", "Tracks `dirty_scopes`, `unstable_scopes`, `excluded_scopes`, `dependents_of`, `commit_to_cache`, and `run_fixed_point` for callers.\n\n## Problem on main\n- Slow.\n\n## Changes\n- Fixed.\n", {"no_jargon_soup_opening"}),
        ]
        for name, body, expected in cases:
            with self.subTest(name=name):
                got = {r for r, _ in pr_description.check_pr_description(body)}
                self.assertTrue(expected <= got if expected else got == set(), f"{name}: got={got} expected={expected}")

    def test_issue_comment_and_title_modes(self):
        self.assertTrue({"no_jargon_soup_opening", "no_unexplained_acronyms_opening"} <= {r for r, _ in pr_description.check_github_text("Fixes `Vec<Foo>` inside `crates/core/src/flows.rs` during SCC evaluation.", mode="issue")})
        self.assertEqual(pr_description.check_github_text("The reviewer service cannot block pull requests with unreadable titles because the check runs locally.", mode="issue"), [])
        self.assertEqual(pr_description.check_github_text("/warden review --force", mode="comment"), [])
        self.assertEqual(pr_description.check_github_text("Fixed, thanks — pushed the follow-up commit.", mode="comment"), [])
        self.assertTrue(pr_description.check_github_text("Addressed R2: Moved `cache.commit_all(...)` after witness extraction, gating `SummaryCache::commit_all` in `crates/core/src/flows.rs`.", mode="comment"))
        self.assertTrue(pr_description.check_title("perf(solver): partial commit SCC summaries"))
        self.assertTrue(pr_description.check_title("fix(core): handle Vec<u8> overflow"))
        self.assertEqual(pr_description.check_title("perf(solver): save finished analysis groups and add time budget"), [])

    def test_cli_exit_codes(self):
        script = Path(__file__).with_name("pr_description.py")
        for args, inp, want in (
            (["--stdin"], BAD_PR, 2),
            (["--stdin"], GOOD_PR, 0),
            (["--stdn"], "", 1),
        ):
            self.assertEqual(subprocess.run([sys.executable, str(script), *args], stdin=None, input=inp, text=True, capture_output=True).returncode, want)


if __name__ == "__main__":
    unittest.main()
