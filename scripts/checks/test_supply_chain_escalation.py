"""Tests for scripts/checks/supply_chain_escalation.py."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import supply_chain_escalation as sce  # noqa: E402


class SupplyChainEscalationTests(unittest.TestCase):
    def test_clean_diff_has_no_findings(self):
        diff = (
            "diff --git a/src/lib.rs b/src/lib.rs\n"
            "+++ b/src/lib.rs\n"
            "@@ -1 +1 @@\n"
            "+pub fn ok() -> u8 { 1 }\n"
            "diff --git a/Cargo.toml b/Cargo.toml\n"
            "+++ b/Cargo.toml\n"
            "@@ -1,2 +1,3 @@\n"
            " [package]\n"
            " name = \"demo\"\n"
            "+readme = \"README.md\"\n"
        )
        self.assertEqual(sce.check_diff(diff), [])

    def test_diff_triggers_cover_every_escalation_rule(self):
        cases = [
            ("build_script", "diff --git a/crates/a/build.rs b/crates/a/build.rs\n+++ b/crates/a/build.rs\n+fn main() {}\n"),
            ("proc_macro", "diff --git a/crates/m/Cargo.toml b/crates/m/Cargo.toml\n+++ b/crates/m/Cargo.toml\n+[lib]\n+proc-macro = true\n"),
            ("workflow", "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n+name: ci\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n+[dependencies]\n+foo = { git = \"https://example.invalid/foo\" }\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n+[patch.crates-io]\n+bar = { path = \"../bar\" }\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n@@ -10,2 +10,3 @@ [dependencies]\n+baz = { path = \"../baz\" }\n"),
            ("skill_file", "diff --git a/skills/demo/SKILL.md b/skills/demo/SKILL.md\n+++ b/skills/demo/SKILL.md\n+# demo\n"),
            ("mcp_config", "diff --git a/.mcp.json b/.mcp.json\n+++ b/.mcp.json\n+{}\n"),
            ("mcp_config", "diff --git a/mcp_config.json b/mcp_config.json\n+++ b/mcp_config.json\n+{}\n"),
            ("mcp_config", "diff --git a/mcp-skills.lock b/mcp-skills.lock\n+++ b/mcp-skills.lock\n+{}\n"),
            ("mcp_config", "diff --git a/hooks.json b/hooks.json\n+++ b/hooks.json\n+{}\n"),
        ]
        for expected_rule, diff in cases:
            with self.subTest(expected_rule=expected_rule, diff=diff.splitlines()[0]):
                found = sce.check_diff(diff)
                self.assertEqual([item["rule"] for item in found], [expected_rule])
                self.assertEqual(found[0]["escalation"], "human_security_review")

    def test_repo_mode_detects_edits_inside_proc_macro_crate_and_warn_only(self):
        tmp = Path(tempfile.mkdtemp(prefix="hr-sce-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        crate = tmp / "crates" / "pm"
        (crate / "src").mkdir(parents=True)
        (crate / "Cargo.toml").write_text("[package]\nname = \"pm\"\n[lib]\nproc-macro = true\n")
        (crate / "src" / "lib.rs").write_text("// base\n")
        for args in (["git", "init", "-q", "-b", "main"],
                     ["git", "config", "user.email", "t@example.invalid"],
                     ["git", "config", "user.name", "t"],
                     ["git", "add", "."],
                     ["git", "commit", "-qm", "base"],
                     ["git", "checkout", "-q", "-b", "change"]):
            subprocess.run(args, cwd=tmp, check=True, stdin=subprocess.DEVNULL)
        (crate / "src" / "lib.rs").write_text("// edited\n")
        subprocess.run(["git", "commit", "-qam", "edit"], cwd=tmp, check=True, stdin=subprocess.DEVNULL)

        fail_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", "main"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(fail_proc.returncode, 2, fail_proc.stderr)
        records = [json.loads(line) for line in fail_proc.stdout.splitlines()]
        self.assertEqual(records[0]["rule"], "proc_macro")

        warn_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", "main", "--warn-only"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(warn_proc.returncode, 0, warn_proc.stderr)
        self.assertEqual(json.loads(warn_proc.stdout)["escalation"], "human_security_review")


if __name__ == "__main__":
    unittest.main()
