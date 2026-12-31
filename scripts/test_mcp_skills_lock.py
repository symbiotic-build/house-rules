"""Unit tests for scripts/mcp_skills_lock.py and its house_rules/session_context integration."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import house_rules as hr  # noqa: E402
import mcp_skills_lock as msl  # noqa: E402


class McpSkillsLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hr-mcp-lock-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.home = self.tmp / "home"
        self.hr_home = self.home / ".house-rules"
        self.cache_dir = self.hr_home / "cache"
        self.custom_dir = self.hr_home / "custom"
        self.claude_dir = self.home / ".claude"
        self.codex_dir = self.home / ".codex"
        for d in (self.cache_dir / "revisions" / ("a" * 40) / "skills" / "pub-skill",
                  self.custom_dir / "skills" / "local-skill",
                  self.home / ".agents" / "skills" / "third-party",
                  self.claude_dir,
                  self.codex_dir):
            d.mkdir(parents=True, exist_ok=True)
        (self.codex_dir / "config.toml").write_text("model = \"gpt\"\n")
        # Public House Rules skill (symlinked from cache/default) must be skipped.
        (self.cache_dir / "revisions" / ("a" * 40) / "skills" / "pub-skill" / "SKILL.md").write_text("# Pub\n")
        os.symlink(str(self.cache_dir / "revisions" / ("a" * 40)), str(self.cache_dir / "default"))
        os.symlink(str(self.cache_dir / "default" / "skills" / "pub-skill"), str(self.home / ".agents" / "skills" / "pub-skill"))
        # Custom overlay skill and third-party skill.
        (self.custom_dir / "skills" / "local-skill" / "SKILL.md").write_text("# Custom\n")
        os.symlink(str(self.custom_dir / "skills" / "local-skill"), str(self.home / ".agents" / "skills" / "local-skill"))
        self.skill_md = self.home / ".agents" / "skills" / "third-party" / "SKILL.md"
        self.skill_md.write_text("# Third Party v1\n")
        # Hook script and Claude settings.json with a fake secret value that must never enter lockfile.
        self.hook_script = self.home / "bin" / "guard.py"
        self.hook_script.parent.mkdir(parents=True, exist_ok=True)
        self.hook_script.write_text("#!/usr/bin/env python3\nprint('ok')\n")
        self.hook_script.chmod(0o755)
        self.mcp_bin = self.home / "bin" / "fake-mcp"
        self.mcp_bin.write_bytes(b"mcp-binary-v1")
        self.mcp_bin.chmod(0o755)
        (self.claude_dir / "settings.json").write_text(json.dumps({
            "effortLevel": "high",
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"python3 {self.hook_script}"}]}]},
        }))
        (self.home / ".claude.json").write_text(json.dumps({
            "mcpServers": {
                "demo": {
                    "type": "stdio",
                    "command": str(self.mcp_bin),
                    "args": ["--mode", "ro"],
                    "env": {"DEMO_TOKEN": "SUPER_SECRET_SENTINEL_12345"},
                }
            }
        }))
        self.lock_path = msl.default_lock_path(self.hr_home)
        self.homes = [("CLAUDE_CONFIG_DIR", self.claude_dir), ("CODEX_HOME", self.codex_dir)]

    def _build(self):
        return msl.build_lockfile(
            home=self.home, config_dir=self.hr_home, cache_dir=self.cache_dir,
            custom_root=self.custom_dir, discovered_homes=self.homes,
        )

    def _verify(self):
        return msl.verify_lockfile(
            self.lock_path, home=self.home, config_dir=self.hr_home,
            cache_dir=self.cache_dir, custom_root=self.custom_dir, discovered_homes=self.homes,
        )

    def test_clean_match_omits_secrets_and_skips_public_skills(self):
        snap, warnings = self._build()
        self.assertEqual(warnings, [])
        msl.write_lockfile(self.lock_path, snap)
        self.assertEqual(stat.S_IMODE(self.lock_path.stat().st_mode), 0o600)
        raw = self.lock_path.read_text()
        self.assertNotIn("SUPER_SECRET_SENTINEL_12345", raw)
        self.assertNotIn("pub-skill", raw)
        self.assertEqual(snap["skills"][str(self.skill_md)]["origin"], "third-party")
        self.assertEqual(snap["skills"][str(self.home / ".agents/skills/local-skill/SKILL.md")]["origin"], "custom")
        self.assertIn(str(self.hook_script), snap["hooks"])
        self.assertIn("claude:.claude.json:demo", snap["mcp_servers"])
        self.assertEqual(snap["mcp_servers"]["claude:.claude.json:demo"]["env_keys"], ["DEMO_TOKEN"])

        # Unrelated setting change outside `hooks` stays clean.
        cfg = json.loads((self.claude_dir / "settings.json").read_text())
        cfg["effortLevel"] = "medium"
        (self.claude_dir / "settings.json").write_text(json.dumps(cfg))
        res = self._verify()
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["drift"], [])
        self.assertIsNone(msl.format_drift_summary(res))

    def test_modified_skill_missing_file_and_unpinned_drift(self):
        snap, _ = self._build()
        msl.write_lockfile(self.lock_path, snap)

        # Modify skill, delete hook script, mutate MCP binary, add unpinned skill.
        self.skill_md.write_text("# Third Party TAMPERED\n")
        self.hook_script.unlink()
        self.mcp_bin.write_bytes(b"mcp-binary-v2")
        extra = self.home / ".agents" / "skills" / "unpinned"
        extra.mkdir(parents=True)
        (extra / "SKILL.md").write_text("# New\n")

        res = self._verify()
        self.assertEqual(res["status"], "drift")
        got = {(d["kind"], d["status"]) for d in res["drift"]}
        self.assertIn(("skill", "modified"), got)
        self.assertIn(("hook", "missing"), got)
        self.assertIn(("mcp_server", "modified"), got)
        self.assertIn(("skill", "unpinned"), got)
        summary = msl.format_drift_summary(res)
        self.assertIsNotNone(summary)
        self.assertLessEqual(len(summary), 450)
        lines = msl.format_drift_lines(res, self.lock_path)
        self.assertTrue(any("[modified]" in line and "SKILL.md" in line for line in lines))
        self.assertTrue(any("[missing]" in line and "guard.py" in line for line in lines))

    def test_missing_and_invalid_lockfile_report_cleanly(self):
        missing = self._verify()
        self.assertEqual(missing["status"], "missing_lockfile")
        self.assertIsNone(msl.format_drift_summary(missing))
        self.assertTrue(any("missing" in line for line in msl.format_drift_lines(missing, self.lock_path)))

        self.lock_path.write_text("{not-json", encoding="utf-8")
        invalid = self._verify()
        self.assertEqual(invalid["status"], "invalid_lockfile")
        self.assertIn("invalid", msl.format_drift_summary(invalid))

    def test_session_context_emits_bounded_warning_only_on_drift(self):
        snap, _ = self._build()
        msl.write_lockfile(self.lock_path, snap)
        env = {"HOME": str(self.home), "HOUSE_RULES_HOME": str(self.hr_home), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "CODEX_HOME": str(self.codex_dir)}
        with mock.patch.dict(os.environ, env, clear=False):
            spec = importlib.util.spec_from_file_location("sc_lock_test", HERE / "session_context.py")
            sc = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sc)
            self.assertIsNone(sc.supply_chain_drift())
            sc.supply_chain_drift.cache_clear()
            self.skill_md.write_text("# Drifted\n")
            warn = sc.supply_chain_drift()
            self.assertIsNotNone(warn)
            self.assertIn("mcp-skills.lock drift", warn)
            self.assertLessEqual(sc.units(warn), 500)
            packed, _ = sc.pack([("INDEX.md", "# Index\n", Path("INDEX.md"))], notice=False)
            self.assertTrue(any(name == "supply-chain" for name, _, _ in packed))

    def test_house_rules_refresh_warns_without_modifying_lockfile(self):
        snap, _ = self._build()
        msl.write_lockfile(self.lock_path, snap)
        before = self.lock_path.read_text()
        self.skill_md.write_text("# Changed\n")
        # Minimal valid default tree so cmd_refresh completes its check-only pass.
        rev = self.cache_dir / "revisions" / ("a" * 40)
        repo_root = HERE.parent
        for f in ("INDEX.md", "INSTALL-AGENTS.md", "ruleset.json"):
            shutil.copy2(repo_root / f, rev / f)
        shutil.copytree(repo_root / "rules", rev / "rules")
        (rev / "skills" / "operator-writing").mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "skills/operator-writing/SKILL.md", rev / "skills/operator-writing/SKILL.md")
        (self.custom_dir / "INDEX.md").write_text("# Custom\n")
        env = {"HOME": str(self.home), "HOUSE_RULES_HOME": str(self.hr_home), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "CODEX_HOME": str(self.codex_dir)}
        err_buf = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stderr(err_buf), contextlib.redirect_stdout(io.StringIO()):
            code = hr.main(["refresh", "--check-only"])
        self.assertEqual(self.lock_path.read_text(), before)
        self.assertIn("mcp-skills.lock drift [modified]", err_buf.getvalue())
        self.assertIn(code, (0, 1))


if __name__ == "__main__":
    unittest.main()
