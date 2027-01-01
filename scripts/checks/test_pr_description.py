#!/usr/bin/env python3
"""Synthetic unit tests for pr_description.py."""
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_description  # noqa: E402

GOOD_OPENING = "Stops the analyzer from discarding finished work on large files when one function hits the limit."
GOOD_PR = f"Refs #101\n\n{GOOD_OPENING}\n\n## Problem on main\n- Wiped cache.\n\n## Changes\n- Saved cache.\n"


class PrDescriptionTest(unittest.TestCase):
    def test_pr_cases(self):
        cases = [
            ("good_pr", GOOD_PR, set()),
            ("leading_bullet", f"- {GOOD_OPENING}\n\n{GOOD_OPENING}\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"plain_opening"}, "starts with a list"),
            ("leading_numbered_paren", f"1) {GOOD_OPENING}\n\n{GOOD_OPENING}\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"plain_opening"}, "starts with a list"),
            ("leading_h3", f"### {GOOD_OPENING}\n\n{GOOD_OPENING}\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"plain_opening"}, "starts with a heading"),
            ("fenced_template", f"```markdown\n{GOOD_OPENING}\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n```\n", {"plain_opening", "required_sections"}),
            ("reordered_headings", f"{GOOD_OPENING}\n\n## Changes\n- F.\n\n## Problem on main\n- B.\n", {"required_sections"}),
            ("alt_what_broke", f"{GOOD_OPENING}\n\n## What broke\n- B.\n\n## Changes\n- F.\n", {"required_sections"}),
            ("extra_changes_words", f"{GOOD_OPENING}\n\n## Problem on main\n- B.\n\n## Changes in dependencies\n- F.\n", {"required_sections"}),
            ("hyphenated_14_words", "Stops command-line flags from disappearing after an update so users can keep their settings.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"plain_opening"}),
            ("generic_only", "Updates FxHashSet<usize> so callers keep finished entries when a function hits the limit.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"no_jargon_soup_opening"}),
            ("path_only", "Updates crates/analyzer/src/solver/mod.rs so callers keep finished entries when a function hits the limit.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"no_jargon_soup_opening"}),
            ("unexplained_acronym", "Improves caching for each SCC during pull request analysis so later checks stay fast and clean.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"no_unexplained_acronyms_opening"}),
            ("defined_acronym", "Improves caching for each strongly connected component (SCC) during pull request analysis so checks stay fast.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", set()),
            ("jargon_dense", "Tracks `dirty_scopes`, `unstable_scopes`, `excluded_scopes`, `dependents_of`, `commit_to_cache`, and `run_fixed_point` for callers.\n\n## Problem on main\n- B.\n\n## Changes\n- F.\n", {"no_jargon_soup_opening"}),
        ]
        for item in cases:
            name, body, expected = item[0], item[1], item[2]
            want_msg = item[3] if len(item) > 3 else None
            with self.subTest(name=name):
                res = pr_description.check_pr_description(body)
                got = {r for r, _ in res}
                self.assertTrue(expected <= got if expected else got == set(), f"{name}: got={got} expected={expected}")
                if want_msg:
                    self.assertTrue(any(want_msg in m for _, m in res), f"{name}: missing {want_msg!r} in {res}")

    def test_issue_comment_and_title_modes(self):
        self.assertIn("no_jargon_soup_opening", {r for r, _ in pr_description.check_github_text("Fixes Vec<Foo> inside the request handler during processing.", mode="issue")})
        self.assertEqual(pr_description.check_github_text("The reviewer service cannot block pull requests with unreadable titles because the check runs locally.", mode="issue"), [])
        self.assertEqual(pr_description.check_github_text("/warden review --force", mode="comment"), [])
        self.assertEqual(pr_description.check_github_text("Fixed, thanks — pushed the follow-up commit.", mode="comment"), [])
        self.assertIn("plain_opening", {r for r, _ in pr_description.check_github_text("```md\nFixed bug with enough words inside the fence.\n```\n\nShort note.", mode="comment")})
        self.assertIn("plain_opening", {r for r, _ in pr_description.check_github_text("```md\n" + GOOD_OPENING + "\n```\n", mode="comment")})
        self.assertTrue(pr_description.check_github_text("Addressed R2: Moved `cache.commit_all(...)` after witness extraction in `crates/core/src/flows.rs`.", mode="comment"))
        for bad_t in ("perf(solver): partial commit SCC summaries", "fix(core): handle Vec<u8> overflow", "fix(checks): scripts/checks/pr_description.py handles empty drafts"):
            self.assertTrue(pr_description.check_title(bad_t), bad_t)
        self.assertEqual(pr_description.check_title("perf(solver): save finished analysis groups and add time budget"), [])

    def test_cli_exit_codes(self):
        script = Path(__file__).with_name("pr_description.py")
        for args, inp, want in (
            (["-"], GOOD_PR, 0),
            (["--stdin"], "Short.\n", 2),
            (["--stdn"], "", 1),
            (["--title-only"], "", 1),
            (["--title-only", "--title", "   "], "", 1),
            (["--title-only", "--title", "ok", "--stdin"], "x", 1),
            (["--title-only", "--mode", "issue", "--title", "fix: Vec<u8>"], "", 2),
        ):
            r = subprocess.run([sys.executable, str(script), *args], stdin=None, input=inp, text=True, capture_output=True)
            self.assertEqual(r.returncode, want, f"{args}: rc={r.returncode} stderr={r.stderr}")
            if args == ["--title-only", "--mode", "issue", "--title", "fix: Vec<u8>"]:
                self.assertIn("<area>: <observable wrong behavior>", r.stderr)


if __name__ == "__main__":
    unittest.main()
