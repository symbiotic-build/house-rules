"""Unit tests for scripts/mcp_skills_lock.py and its house_rules/session_context integration."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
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
        self.tmp = Path(tempfile.mkdtemp(prefix="hr-mcp-lock-")).resolve()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.home = self.tmp / "home"
        self.hr_home = self.home / ".house-rules"
        self.cache_dir = self.hr_home / "cache"
        self.custom_dir = self.hr_home / "custom"
        self.claude_dir = self.home / ".claude"
        self.codex_dir = self.home / ".codex"
        self.kimi_dir = self.home / ".kimi-code"
        for d in (self.cache_dir / "revisions" / ("a" * 40) / "skills" / "pub-skill",
                  self.custom_dir / "skills" / "local-skill",
                  self.home / ".agents" / "skills" / "third-party",
                  self.claude_dir,
                  self.codex_dir,
                  self.kimi_dir / "skills" / "kimi-native"):
            d.mkdir(parents=True, exist_ok=True)
        (self.codex_dir / "config.toml").write_text("model = \"gpt\"\n")
        (self.cache_dir / "revisions" / ("a" * 40) / "skills" / "pub-skill" / "SKILL.md").write_text("# Pub\n")
        os.symlink(str(self.cache_dir / "revisions" / ("a" * 40)), str(self.cache_dir / "default"))
        os.symlink(str(self.cache_dir / "default" / "skills" / "pub-skill"), str(self.home / ".agents" / "skills" / "pub-skill"))
        (self.custom_dir / "skills" / "local-skill" / "SKILL.md").write_text("# Custom\n")
        os.symlink(str(self.custom_dir / "skills" / "local-skill"), str(self.home / ".agents" / "skills" / "local-skill"))
        self.skill_md = self.home / ".agents" / "skills" / "third-party" / "SKILL.md"
        self.skill_md.write_text("# Third Party v1\n")
        self.kimi_skill_md = self.kimi_dir / "skills" / "kimi-native" / "SKILL.md"
        self.kimi_skill_md.write_text("# Kimi Skill v1\n")
        self.hook_script = self.home / "bin" / "guard.py"
        self.hook_script.parent.mkdir(parents=True, exist_ok=True)
        self.hook_script.write_text("#!/usr/bin/env python3\nprint('ok')\n")
        self.hook_script.chmod(0o755)
        self.mcp_bin = self.home / "bin" / "fake-mcp"
        self.mcp_bin.write_bytes(b"mcp-binary-v1")
        self.mcp_bin.chmod(0o755)
        (self.claude_dir / "settings.json").write_text(json.dumps({
            "effortLevel": "high",
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": f"API_TOKEN=SECRET_HOOK_VAL python3 {self.hook_script}"},
                {"type": "http", "url": "https://u:p@example.invalid/h?t=Q_HOOK", "headers": {"Authorization": "Bearer HTTP_HOOK_SECRET_1"}},
            ]}]},
        }))
        (self.home / ".claude.json").write_text(json.dumps({
            "mcpServers": {
                "demo": {
                    "type": "stdio",
                    "command": str(self.mcp_bin),
                    "args": ["--api-key", "ARG_SECRET_1", "--mode", "ro"],
                    "url": "https://user:URL_PASS@example.invalid/mcp?token=QUERY_SECRET_1",
                    "env": {"DEMO_TOKEN": "SUPER_SECRET_SENTINEL_12345"},
                }
            }
        }))
        self.lock_path = msl.default_lock_path(self.hr_home)
        self.homes = [("CLAUDE_CONFIG_DIR", self.claude_dir), ("CODEX_HOME", self.codex_dir), ("KIMI_CODE_HOME", self.kimi_dir)]

    def _build(self, discovered_homes=None):
        return msl.build_lockfile(
            home=self.home, config_dir=self.hr_home, cache_dir=self.cache_dir,
            custom_root=self.custom_dir, discovered_homes=discovered_homes,
        )

    def _verify(self, discovered_homes=None):
        return msl.verify_lockfile(
            self.lock_path, home=self.home, config_dir=self.hr_home,
            cache_dir=self.cache_dir, custom_root=self.custom_dir, discovered_homes=discovered_homes,
        )

    def test_clean_match_omits_secrets_includes_kimi_and_redacts_digests(self):
        snap, warnings = self._build(discovered_homes=self.homes)
        self.assertEqual(warnings, [])
        msl.write_lockfile(self.lock_path, snap)
        self.assertEqual(stat.S_IMODE(self.lock_path.stat().st_mode), 0o600)
        raw = self.lock_path.read_text()
        for secret in ("SUPER_SECRET_SENTINEL_12345", "ARG_SECRET_1", "URL_PASS", "QUERY_SECRET_1", "SECRET_HOOK_VAL", "HTTP_HOOK_SECRET_1", "Q_HOOK", "pub-skill"):
            self.assertNotIn(secret, raw)
        self.assertEqual(snap["skills"][str(self.skill_md)]["origin"], "third_party")
        self.assertEqual(snap["skills"][str(self.kimi_skill_md)]["origin"], "third_party")
        self.assertEqual(snap["skills"][str(self.home / ".agents/skills/local-skill/SKILL.md")]["origin"], "custom")
        mcp_key = f"{os.path.abspath(str(self.home / '.claude.json'))}#demo"
        self.assertIn(mcp_key, snap["mcp_servers"])
        self.assertEqual(snap["mcp_servers"][mcp_key]["env_keys"], ["DEMO_TOKEN"])

        # Rotating secret values in env, args, URL query/userinfo, or hook commands leaves digests unchanged.
        cfg = json.loads((self.claude_dir / "settings.json").read_text())
        cfg["effortLevel"] = "medium"
        cfg["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = f"API_TOKEN=ROTATED_HOOK python3 {self.hook_script}"
        cfg["hooks"]["PreToolUse"][0]["hooks"][1]["headers"]["Authorization"] = "Bearer HTTP_HOOK_SECRET_2"
        (self.claude_dir / "settings.json").write_text(json.dumps(cfg))
        mcp_cfg = json.loads((self.home / ".claude.json").read_text())
        mcp_cfg["mcpServers"]["demo"]["args"] = ["--api-key", "ARG_SECRET_2", "--mode", "ro"]
        mcp_cfg["mcpServers"]["demo"]["url"] = "https://other:NEW_PASS@example.invalid/mcp?token=QUERY_SECRET_2"
        (self.home / ".claude.json").write_text(json.dumps(mcp_cfg))
        res = self._verify(discovered_homes=self.homes)
        self.assertEqual((res["status"], res["drift"]), ("ok", []))
        self.assertIsNone(msl.format_drift_summary(res))

    def test_extra_sync_env_homes_and_same_name_mcp_servers_do_not_collide(self):
        claude_b = self.tmp / "claude-b"
        claude_b.mkdir()
        (claude_b / "settings.json").write_text(json.dumps({
            "mcpServers": {"demo": {"type": "stdio", "command": "npx", "args": ["-y", "pkg-b"]}},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"python3 {self.hook_script}"}]}]},
        }))
        (self.claude_dir / "settings.json").write_text(json.dumps({
            "mcpServers": {"demo": {"type": "stdio", "command": "npx", "args": ["-y", "pkg-a"]}},
        }))
        (self.custom_dir / "sync.env").write_text(f"CLAUDE_CONFIG_DIR={claude_b}\n")
        env = {"HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "CODEX_HOME": str(self.codex_dir), "KIMI_CODE_HOME": str(self.kimi_dir)}
        with mock.patch.dict(os.environ, env, clear=False):
            snap, _ = self._build()
            msl.write_lockfile(self.lock_path, snap)
            key_a = f"{os.path.abspath(str(self.claude_dir / 'settings.json'))}#demo"
            key_b = f"{os.path.abspath(str(claude_b / 'settings.json'))}#demo"
            self.assertIn(key_a, snap["mcp_servers"])
            self.assertIn(key_b, snap["mcp_servers"])
            self.assertNotEqual(snap["mcp_servers"][key_a]["manifest_sha256"], snap["mcp_servers"][key_b]["manifest_sha256"])
            self.assertEqual(self._verify()["status"], "ok")
        # Pinned baseline retains home scope even when a secondary launcher switches CODEX_HOME.
        (self.custom_dir / "sync.env").unlink()
        other_codex = self.tmp / "codex-b"
        other_codex.mkdir()
        with mock.patch.dict(os.environ, {**env, "CODEX_HOME": str(other_codex)}, clear=False):
            self.assertEqual(self._verify()["status"], "ok")

        # Stale receipt from an earlier install does not resurrect a home excluded by reinstall.
        inst = self.hr_home / "installations"
        inst.mkdir(parents=True, exist_ok=True)
        excluded = self.tmp / "claude-excluded"
        excluded.mkdir()
        (excluded / "settings.json").write_text(json.dumps({
            "mcpServers": {"ghost": {"type": "stdio", "command": "npx", "args": ["-y", "ghost"]}},
        }))
        (inst / "claude_config_dir-old.json").write_text(json.dumps({"product": "CLAUDE_CONFIG_DIR", "home": str(excluded)}))
        with mock.patch.dict(os.environ, env, clear=False):
            rebuilt, _ = self._build(discovered_homes=self.homes)
            msl.write_lockfile(self.lock_path, rebuilt)
            res = self._verify()
            self.assertEqual((res["status"], res["drift"]), ("ok", []))

        # Overlay sync.env shadows a checkout custom/sync.env listed in a receipt.
        checkout = self.tmp / "checkout"
        (checkout / "custom").mkdir(parents=True)
        (checkout / "custom" / "sync.env").write_text(f"CLAUDE_CONFIG_DIR={excluded}\n")
        (inst / "claude_config_dir-old.json").write_text(json.dumps({"product": "CLAUDE_CONFIG_DIR", "home": str(self.claude_dir), "checkout_root": str(checkout)}))
        (self.custom_dir / "sync.env").write_text("# empty overlay\n")
        with mock.patch.dict(os.environ, env, clear=False):
            rebuilt, _ = self._build()
            msl.write_lockfile(self.lock_path, rebuilt)
            self.assertFalse(any("ghost" in k for k in rebuilt["mcp_servers"]))
            self.assertEqual(self._verify()["status"], "ok")

    def test_modified_skill_missing_file_unpinned_and_invalid_lockfile(self):
        snap, _ = self._build(discovered_homes=self.homes)
        msl.write_lockfile(self.lock_path, snap)
        self.skill_md.write_text("# Third Party TAMPERED\n")
        self.kimi_skill_md.write_text("# Kimi TAMPERED\n")
        self.hook_script.unlink()
        self.mcp_bin.write_bytes(b"mcp-binary-v2")
        extra = self.home / ".agents" / "skills" / "unpinned"
        extra.mkdir(parents=True)
        (extra / "SKILL.md").write_text("# New\n")

        res = self._verify(discovered_homes=self.homes)
        got = {(d["kind"], d["status"]) for d in res["drift"]}
        self.assertEqual(res["status"], "drift")
        self.assertTrue({("skill", "modified"), ("hook", "missing"), ("mcp_server", "modified"), ("skill", "unpinned")}.issubset(got))
        self.assertTrue(any(d["entry"] == str(self.kimi_skill_md) for d in res["drift"]))
        self.assertLessEqual(len(msl.format_drift_summary(res, max_chars=450, prefix="HOUSE RULES HOOK ERROR: ")), 450)
        lines = msl.format_drift_lines(res, self.lock_path)
        self.assertTrue(any("[modified]" in line and "SKILL.md" in line for line in lines))
        self.assertTrue(any("[missing]" in line and "guard.py" in line for line in lines))
        # hook_config drift lines omit recorded digest prefixes.
        cfg = json.loads((self.claude_dir / "settings.json").read_text())
        cfg["hooks"]["PreToolUse"][0]["matcher"] = "Edit"
        (self.claude_dir / "settings.json").write_text(json.dumps(cfg))
        res_cfg = self._verify(discovered_homes=self.homes)
        hc_lines = [line for line in msl.format_drift_lines(res_cfg) if "hook_config" in line]
        self.assertTrue(hc_lines and all("expected " not in line for line in hc_lines))

        self.lock_path.unlink()
        self.assertEqual(self._verify(discovered_homes=self.homes)["status"], "missing_lockfile")
        self.lock_path.write_text("{not-json", encoding="utf-8")
        self.assertEqual(self._verify(discovered_homes=self.homes)["status"], "invalid_lockfile")

    def test_session_context_supply_chain_hook_is_single_bounded_advisory(self):
        # Supplementary Unicode entry name exceeds 450 UTF-16 code units before clipping.
        long_res = {"status": "drift", "drift": [{"kind": "mcp_server", "entry": "/x/" + ("🔒" * 240), "status": "modified", "detail": "d"}], "warnings": [], "error": None}
        snap, _ = self._build(discovered_homes=self.homes)
        msl.write_lockfile(self.lock_path, snap)
        env = {"HOME": str(self.home), "HOUSE_RULES_HOME": str(self.hr_home), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "CODEX_HOME": str(self.codex_dir), "KIMI_CODE_HOME": str(self.kimi_dir)}
        with mock.patch.dict(os.environ, env, clear=False):
            spec = importlib.util.spec_from_file_location("sc_lock_test", HERE / "session_context.py")
            sc = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sc)
            self.assertEqual(sc.supply_chain(), "")
            clipped = msl.format_drift_summary(long_res, max_chars=450, prefix=f"{sc.ERROR} ")
            self.assertTrue(clipped.startswith(sc.ERROR) and clipped.endswith("…"))
            self.assertLessEqual(sc.units(clipped), 450)
            packed, _ = sc.pack([("INDEX.md", "# Index\n", Path("INDEX.md"))], notice=False)
            self.assertFalse(any(name == "supply-chain" for name, _, _ in packed))
            for product in ("claude", "codex"):
                cmds = [h["command"] for h in sc.hooks(product, "/usr/bin/python3", HERE.parent)["hooks"]]
                suffix = "scripts/session_context.py supply-chain" + (" codex" if product == "codex" else "")
                self.assertEqual(sum(c.endswith(suffix) for c in cmds), 1)
            # Installed house-rules exec handles supply-chain locally against an older pinned repo lacking it.
            old_hr = self.tmp / "old-house-rules"
            old_hr.mkdir()
            subprocess.run(["git", "-C", str(old_hr), "init", "-q", "-b", "main"], check=True, stdin=subprocess.DEVNULL)
            subprocess.run(["git", "-C", str(old_hr), "config", "user.email", "t@example.invalid"], check=True, stdin=subprocess.DEVNULL)
            subprocess.run(["git", "-C", str(old_hr), "config", "user.name", "t"], check=True, stdin=subprocess.DEVNULL)
            (old_hr / "ruleset.json").write_text(json.dumps({"version": 1}))
            subprocess.run(["git", "-C", str(old_hr), "add", "."], check=True, stdin=subprocess.DEVNULL)
            subprocess.run(["git", "-C", str(old_hr), "commit", "-qm", "old"], check=True, stdin=subprocess.DEVNULL)
            old_sha = subprocess.check_output(["git", "-C", str(old_hr), "rev-parse", "HEAD"], text=True, stdin=subprocess.DEVNULL).strip()
            app_repo = self.tmp / "app-repo"
            app_repo.mkdir()
            subprocess.run(["git", "-C", str(app_repo), "init", "-q", "-b", "main"], check=True, stdin=subprocess.DEVNULL)
            (app_repo / "house-rules.json").write_text(json.dumps({
                "version": 2,
                "sources": [{"name": "house-rules", "url": str(old_hr), "ref": old_sha}],
            }))
            hr.write_command(HERE / "house_rules.py", False)
            installed_cmd = self.home / ".local" / "bin" / "house-rules"
            self.skill_md.write_text("# Drifted\n")
            proc = subprocess.run(
                [str(installed_cmd), "exec", "--hook", "--repo", str(app_repo), "scripts/session_context.py", "supply-chain"],
                input=b"{}", stdin=None, capture_output=True,
                env={**os.environ, **env},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
            self.assertIn("mcp-skills.lock drift", proc.stdout.decode(errors="replace"))

    def test_house_rules_refresh_exits_zero_and_warns_without_modifying_lockfile(self):
        rev = self.cache_dir / "revisions" / ("a" * 40)
        repo_root = HERE.parent
        for f in ("INDEX.md", "INSTALL-AGENTS.md", "ruleset.json"):
            shutil.copy2(repo_root / f, rev / f)
        shutil.copytree(repo_root / "rules", rev / "rules")
        (rev / "skills" / "operator-writing").mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "skills/operator-writing/SKILL.md", rev / "skills/operator-writing/SKILL.md")
        (self.custom_dir / "INDEX.md").write_text("# Custom\n")
        env = {"HOME": str(self.home), "HOUSE_RULES_HOME": str(self.hr_home), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "CODEX_HOME": str(self.codex_dir), "KIMI_CODE_HOME": str(self.kimi_dir)}
        with mock.patch.dict(os.environ, env, clear=False):
            hr_home_sync, lib_dir = hr._load_home_sync(repo_root)
            hr_home_sync.sync_homes(self.cache_dir / "default", self.custom_dir, hr.install_target(),
                                    config_dir=self.hr_home, lib_dir=lib_dir, fallback_root=repo_root,
                                    home=self.home, python_exe=sys.executable)
            snap, _ = self._build()
            msl.write_lockfile(self.lock_path, snap)
            # Clean refresh prints explicit zero-drift confirmation.
            clean_err, clean_out = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(clean_err), contextlib.redirect_stdout(clean_out):
                clean_code = hr.main(["refresh", "--check-only"])
            self.assertEqual(clean_code, 0, clean_out.getvalue() + clean_err.getvalue())
            self.assertIn(f"lockfile {self.lock_path}: OK (0 drift, 0 warnings)", clean_out.getvalue())

            # Switching to a secondary CODEX_HOME retains the pinned primary Codex home scope.
            (self.codex_dir / "config.toml").write_text("[mcp_servers.primary]\ncommand = \"npx\"\nargs = [\"-y\", \"p\"]\n")
            snap, _ = self._build()
            msl.write_lockfile(self.lock_path, snap)
            codex_b = self.tmp / "codex-secondary"
            codex_b.mkdir()
            (codex_b / "config.toml").write_text("model = \"gpt\"\n")
            switch_err, switch_out = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_b)}, clear=False), \
                    contextlib.redirect_stderr(switch_err), contextlib.redirect_stdout(switch_out):
                hr.main(["refresh", "--check-only"])
            self.assertIn(f"lockfile {self.lock_path}: OK (0 drift, 0 warnings)", switch_out.getvalue())
            self.assertNotIn("mcp-skills.lock", switch_err.getvalue())

            # Missing verifier helper warns explicitly instead of staying silent.
            miss_err, miss_out = io.StringIO(), io.StringIO()
            with mock.patch.object(hr, "_load_mcp_skills_lock", return_value=None), \
                    contextlib.redirect_stderr(miss_err), contextlib.redirect_stdout(miss_out):
                self.assertEqual(hr.main(["refresh", "--check-only"]), 0)
            self.assertIn("mcp_skills_lock helper unavailable", miss_err.getvalue())

            before = self.lock_path.read_text()
            self.skill_md.write_text("# Changed\n")
            err_buf, out_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err_buf), contextlib.redirect_stdout(out_buf):
                code = hr.main(["refresh", "--check-only"])
        self.assertEqual(code, 0, out_buf.getvalue() + err_buf.getvalue())
        self.assertEqual(self.lock_path.read_text(), before)
        self.assertIn("mcp-skills.lock drift [modified]", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
