import subprocess
import tempfile
import unittest
from pathlib import Path

import check_skill_graph as guard


class CheckSkillGraphTests(unittest.TestCase):
    def write(self, root: Path, rel: str, text: str) -> None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_valid_acyclic_repo_and_script_call_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "rules/core.md", "# Core\n\nSee [git](git.md).\n")
            self.write(root, "rules/git.md", "# Git\n\nStage explicit files.\n")
            self.write(root, "skills/leaf/scripts/tool.sh", "#!/bin/sh\n")
            self.write(root, "skills/leaf/SKILL.md", "# Leaf\n\nRun `skills/top/scripts/helper.sh`.\n")
            self.write(root, "skills/top/scripts/helper.sh", "#!/bin/sh\n")
            self.write(
                root,
                "skills/top/SKILL.md",
                "# Top\n\nUse [leaf](../leaf/SKILL.md) and `python3 -B skills/leaf/scripts/tool.sh`.\n",
            )
            self.write(root, "prompts/role.md", "@rule house-rules:rules/git.md\n  @rule house-rules:missing.md\n")
            errors, stats = guard.check_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual((stats["skills"], stats["edges"], stats["cycles"]), (2, 1, 0))

    def test_detects_skill_cycle_broken_commands_fences_and_rule_includes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "rules/core.md", "# Core\n\n```sh\npython3 ~/house-rules/scripts/x.py\n```\n")
            self.write(
                root,
                "skills/alpha/SKILL.md",
                "# Alpha\n\nUse [beta](../beta/SKILL.md#missing) and `python3 -B scripts/nope.py`.\n",
            )
            self.write(root, "skills/beta/SKILL.md", "# Beta\n\nAlso follow skill `alpha`.\n")
            self.write(root, "prompts/bad.md", "See [alpha](../skills/alpha/SKILL.md).\n@rule house-rules:rules/nope.md\n")
            errors, stats = guard.check_repo(root)
            joined = "\n".join(errors)
            self.assertEqual(stats["cycles"], 1)
            self.assertIn("skill dependency cycle detected: alpha <-> beta", joined)
            self.assertIn("broken anchor `#missing` in `skills/beta/SKILL.md`", joined)
            self.assertIn("missing path in backticks `scripts/nope.py`", joined)
            self.assertIn("private home path `~/house-rules/scripts/x.py`", joined)
            self.assertIn("prompt must not link into skills", joined)
            self.assertIn("broken @rule target `house-rules:rules/nope.md`", joined)

    def test_git_inventory_includes_tracked_testdata_and_skips_untracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for cmd in (["init", "-q", "-b", "main"], ["config", "user.name", "Test"], ["config", "user.email", "t@example.com"]):
                subprocess.run(["git", *cmd], cwd=root, check=True, stdin=subprocess.DEVNULL)
            self.write(root, "skills/s/scripts/testdata/fixture.md", "# Tracked fixture\n\n[ok](../../../../README.md)\n")
            self.write(root, "README.md", "# Root\n")
            subprocess.run(["git", "add", "README.md", "skills/s/scripts/testdata/fixture.md"], cwd=root, check=True, stdin=subprocess.DEVNULL)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True, stdin=subprocess.DEVNULL)
            self.write(root, "scratch.md", "[broken](does-not-exist.md)\n")
            errors, stats = guard.check_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(stats["files"], 2)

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
