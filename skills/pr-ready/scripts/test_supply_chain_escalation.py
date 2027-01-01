"""Tests for skills/pr-ready/scripts/supply_chain_escalation.py."""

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


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, stdin=subprocess.DEVNULL, capture_output=True)


class SupplyChainEscalationTests(unittest.TestCase):
    def _init_repo(self):
        tmp = Path(tempfile.mkdtemp(prefix="hr-sce-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        _git(tmp, "init", "-q", "-b", "main")
        _git(tmp, "config", "user.email", "t@example.invalid")
        _git(tmp, "config", "user.name", "t")
        return tmp

    def test_clean_diff_has_no_findings(self):
        diff = (
            "diff --git a/src/lib.rs b/src/lib.rs\n+++ b/src/lib.rs\n@@ -1 +1 @@\n+pub fn ok() -> u8 { 1 }\n"
            "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,2 +1,3 @@\n [package]\n name = \"demo\"\n+readme = \"README.md\"\n"
            "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -5,2 +5,2 @@ [dependencies]\n-serde = \"1.0.100\"\n+serde = \"1.0.101\"\n"
        )
        self.assertEqual(sce.check_diff(diff), [])

    def test_diff_triggers_cover_every_rule_renames_native_configs_and_override_edits(self):
        cases = [
            ("build_script", "diff --git a/crates/a/build.rs b/crates/a/build.rs\n+++ b/crates/a/build.rs\n+fn main() {}\n"),
            ("proc_macro", "diff --git a/crates/m/Cargo.toml b/crates/m/Cargo.toml\n+++ b/crates/m/Cargo.toml\n+[lib]\n+proc-macro = true\n"),
            ("workflow", "diff --git a/.github/workflows/ci.yml b/docs/ci.yml.bak\nrename from .github/workflows/ci.yml\nrename to docs/ci.yml.bak\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n@@ -1,2 +1,2 @@ [dependencies]\n-foo = { path = \"../foo\" }\n+foo = \"1.0\"\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n@@ -1,3 +1,3 @@ [dependencies.bar]\n git = \"https://example.invalid/bar\"\n-rev = \"1111\"\n+rev = \"2222\"\n"),
            ("cargo_override", "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n+[patch.crates-io]\n+baz = { path = \"../baz\" }\n"),
            ("skill_file", "diff --git a/skills/demo/SKILL.md b/skills/demo/SKILL.md\n+++ b/skills/demo/SKILL.md\n+# demo\n"),
            ("mcp_config", "diff --git a/.claude/settings.json b/.claude/settings.json\n+++ b/.claude/settings.json\n+{}\n"),
            ("mcp_config", "diff --git a/.codex/config.toml b/.codex/config.toml\n+++ b/.codex/config.toml\n+[mcp_servers.x]\n"),
            ("mcp_config", "diff --git a/.kimi-code/config.toml b/.kimi-code/config.toml\n+++ b/.kimi-code/config.toml\n+[[hooks]]\n"),
            ("mcp_config", "diff --git a/mcp-skills.lock b/mcp-skills.lock\n+++ b/mcp-skills.lock\n+{}\n"),
        ]
        for expected_rule, diff in cases:
            with self.subTest(expected_rule=expected_rule, header=diff.splitlines()[0]):
                found = sce.check_diff(diff)
                self.assertEqual([item["rule"] for item in found], [expected_rule])
                self.assertEqual(found[0]["escalation"], "human_security_review")

    def test_repo_mode_uses_git_trees_for_deleted_proc_macro_rename_and_override_rev(self):
        tmp = self._init_repo()
        pm = tmp / "crates" / "pm"
        (pm / "src").mkdir(parents=True)
        (pm / "Cargo.toml").write_text("[package]\nname = \"pm\"\n[lib]\nproc-macro = true\n")
        (pm / "src" / "lib.rs").write_text("// base\n")
        wf = tmp / ".github" / "workflows" / "ci.yml"
        wf.parent.mkdir(parents=True)
        wf.write_text("name: ci\n")
        (tmp / "Cargo.toml").write_text("[package]\nname = \"root\"\n[dependencies.dep]\ngit = \"https://example.invalid/dep\"\nrev = \"aaa\"\n")
        _git(tmp, "add", ".")
        _git(tmp, "commit", "-qm", "base")

        # Delete proc-macro crate, move workflow out of .github/workflows/, and bump git override rev.
        _git(tmp, "checkout", "-q", "-b", "change")
        shutil.rmtree(pm)
        (tmp / "docs").mkdir()
        _git(tmp, "mv", ".github/workflows/ci.yml", "docs/ci.yml.bak")
        (tmp / "Cargo.toml").write_text("[package]\nname = \"root\"\n[dependencies.dep]\ngit = \"https://example.invalid/dep\"\nrev = \"bbb\"\n")
        _git(tmp, "add", "-u")
        _git(tmp, "commit", "-qm", "change")
        change_sha = subprocess.check_output(["git", "-C", str(tmp), "rev-parse", "HEAD"], text=True, stdin=subprocess.DEVNULL).strip()

        # Check non-checked-out --head from main checkout.
        _git(tmp, "checkout", "-q", "main")
        fail_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", "main", "--head", change_sha],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(fail_proc.returncode, 2, fail_proc.stderr)
        rules = {json.loads(line)["rule"] for line in fail_proc.stdout.splitlines()}
        self.assertEqual(rules, {"proc_macro", "workflow", "cargo_override"})

        warn_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", "main", "--head", change_sha, "--warn-only"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(warn_proc.returncode, 0, warn_proc.stderr)

        # Repo mode preserves literal `a/` directories in Cargo paths.
        lit_a = tmp / "a" / "pkg"
        lit_a.mkdir(parents=True)
        (lit_a / "Cargo.toml").write_text("[package]\nname = \"lit\"\n[dependencies.dep]\ngit = \"https://example.invalid/dep\"\nrev = \"111\"\n")
        _git(tmp, "checkout", "-q", "-b", "lit-a")
        _git(tmp, "add", "a/pkg/Cargo.toml")
        _git(tmp, "commit", "-qm", "add a/pkg")
        lit_base = subprocess.check_output(["git", "-C", str(tmp), "rev-parse", "HEAD"], text=True, stdin=subprocess.DEVNULL).strip()
        (lit_a / "Cargo.toml").write_text("[package]\nname = \"lit\"\n[dependencies.dep]\ngit = \"https://example.invalid/dep\"\nrev = \"222\"\n")
        _git(tmp, "add", "a/pkg/Cargo.toml")
        _git(tmp, "commit", "-qm", "bump a/pkg rev")
        lit_head = subprocess.check_output(["git", "-C", str(tmp), "rev-parse", "HEAD"], text=True, stdin=subprocess.DEVNULL).strip()
        lit_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", lit_base, "--head", lit_head],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(lit_proc.returncode, 2, lit_proc.stderr)
        lit_records = [json.loads(line) for line in lit_proc.stdout.splitlines()]
        self.assertEqual([(r["rule"], r["path"]) for r in lit_records], [("cargo_override", "a/pkg/Cargo.toml")])

        # Exits 1 when tomllib is unavailable or a changed Cargo.toml is malformed.
        from unittest import mock
        with mock.patch.object(sce, "tomllib", None):
            self.assertEqual(sce.main(["--repo", str(tmp), "--base", lit_base, "--head", lit_head]), sce.INPUT_ERROR)
        (lit_a / "Cargo.toml").write_text("[broken = \n")
        _git(tmp, "add", "a/pkg/Cargo.toml")
        _git(tmp, "commit", "-qm", "malformed manifest")
        bad_head = subprocess.check_output(["git", "-C", str(tmp), "rev-parse", "HEAD"], text=True, stdin=subprocess.DEVNULL).strip()
        bad_proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "supply_chain_escalation.py"), "--repo", str(tmp), "--base", lit_base, "--head", bad_head],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(bad_proc.returncode, 1, bad_proc.stderr)


if __name__ == "__main__":
    unittest.main()
