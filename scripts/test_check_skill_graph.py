import tempfile
import unittest
from pathlib import Path

import check_skill_graph as guard


class CheckSkillGraphTests(unittest.TestCase):
    def write(self, root: Path, rel: str, text: str) -> None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_valid_acyclic_repo_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "rules/core.md", "# Core\n\nSee [git](git.md).\n")
            self.write(root, "rules/git.md", "# Git\n\nStage explicit files.\n")
            self.write(root, "skills/leaf/SKILL.md", "# Leaf\n\nSelf-contained.\n")
            self.write(
                root,
                "skills/top/SKILL.md",
                "# Top\n\nUse [leaf](../leaf/SKILL.md) and `rules/git.md`.\n",
            )
            self.write(root, "prompts/role.md", "@rule house-rules:rules/git.md\n")
            errors, stats = guard.check_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual((stats["skills"], stats["edges"], stats["cycles"]), (2, 1, 0))

    def test_detects_skill_cycle_and_broken_links_and_prompt_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "rules/core.md", "# Core\n\nSee `~/house-rules/scripts/x.py`.\n")
            self.write(
                root,
                "skills/alpha/SKILL.md",
                "# Alpha\n\nUse [beta](../beta/SKILL.md#missing) and `scripts/nope.py`.\n",
            )
            self.write(root, "skills/beta/SKILL.md", "# Beta\n\nAlso follow skill `alpha`.\n")
            self.write(root, "prompts/bad.md", "See [alpha](../skills/alpha/SKILL.md).\n")
            errors, stats = guard.check_repo(root)
            joined = "\n".join(errors)
            self.assertEqual(stats["cycles"], 1)
            self.assertIn("skill dependency cycle detected: alpha <-> beta", joined)
            self.assertIn("broken anchor `#missing` in `skills/beta/SKILL.md`", joined)
            self.assertIn("missing path in backticks `scripts/nope.py`", joined)
            self.assertIn("private home path `~/house-rules/scripts/x.py`", joined)
            self.assertIn("prompt must not link into skills", joined)

    def test_ignores_blockquoted_fences_and_anchor_slug_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(
                root,
                "docs/tour.md",
                "# Tour\n\n## Decisions\n\nFollow [core](../rules/core.md), ``[`wrong`](#missing)``, and `#work-tracking--continuity`.\n\n"
                "> ```markdown\n> [example](#nonexistent)\n> ```\n",
            )
            self.write(root, "rules/core.md", "# Core\n\n## Security & sovereignty\n\nPlain.\n")
            self.write(root, "skills/work-tracking/SKILL.md", "# Work Tracking\n\nPlain.\n")
            self.write(
                root,
                "skills/other/SKILL.md",
                "# Other\n\nSee [core](../../rules/core.md#security--sovereignty) and `#work-tracking--continuity`.\n",
            )
            errors, stats = guard.check_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(stats["edges"], 0)


if __name__ == "__main__":
    unittest.main()
