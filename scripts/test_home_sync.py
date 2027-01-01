"""Unit tests for scripts/home_sync.py and ~/.house-rules home management."""

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import home_sync as hs  # noqa: E402
import house_rules as hr  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_skill(parent, name, body="---\nname: x\ndescription: x\n---\n# Skill\n"):
    folder = parent / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    return folder


class HomeSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hr-home-sync-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.hr_home = self.home / ".house-rules"
        self.hr_home.mkdir()

        # Build two immutable revisions to prove literal symlinks survive default advancing.
        self.rev_a = self.hr_home / "revisions" / ("a" * 40)
        self.rev_b = self.hr_home / "revisions" / ("b" * 40)
        for rev in (self.rev_a, self.rev_b):
            rev.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "INSTALL-AGENTS.md", rev / "INSTALL-AGENTS.md")
            shutil.copy2(REPO_ROOT / "INDEX.md", rev / "INDEX.md")
            shutil.copy2(REPO_ROOT / "ruleset.json", rev / "ruleset.json")
            shutil.copytree(REPO_ROOT / "rules", rev / "rules")
            (rev / "skills" / "operator-writing").mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "skills/operator-writing/SKILL.md", rev / "skills/operator-writing/SKILL.md")
            (rev / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "scripts" / "session_context.py", rev / "scripts" / "session_context.py")
            shutil.copy2(REPO_ROOT / "scripts" / "house_rules.py", rev / "scripts" / "house_rules.py")
            _make_skill(rev, "alpha")
            _make_skill(rev, "shared")
        _make_skill(self.rev_b, "beta")

        self.default_link = self.hr_home / "default"
        os.symlink(str(self.rev_a), str(self.default_link))

        # Private custom overlay linked at ~/.house-rules/custom
        self.custom_repo = self.tmp / "private-custom"
        self.custom_repo.mkdir()
        (self.custom_repo / "INDEX.md").write_text("# Custom index\n", encoding="utf-8")
        _make_skill(self.custom_repo, "local-only")
        _make_skill(self.custom_repo, "shared")  # overrides public `shared`
        self.custom_link = self.hr_home / "custom"
        os.symlink(str(self.custom_repo), str(self.custom_link))

        # Active agent homes: Claude, Codex, Kimi, Antigravity
        self.claude_dir = self.home / ".claude"
        self.claude_dir.mkdir()
        self.codex_dir = self.home / ".codex"
        self.codex_dir.mkdir()
        (self.codex_dir / "config.toml").write_text("model = \"gpt\"\n", encoding="utf-8")
        (self.codex_dir / "skills" / ".system").mkdir(parents=True)
        self.kimi_dir = self.home / ".kimi-code"
        self.kimi_dir.mkdir()
        (self.kimi_dir / "config.toml").write_text("telemetry = true\n", encoding="utf-8")
        self.agy_dir = self.home / ".gemini" / "config"
        self.agy_dir.mkdir(parents=True)
        (self.agy_dir / "GEMINI.md").write_text("# Local Routing\nKeep this line.\n", encoding="utf-8")

        self.cmd_path = self.home / ".local" / "bin" / "house-rules"
        self.cmd_path.parent.mkdir(parents=True, exist_ok=True)
        self.cmd_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.cmd_path.chmod(0o755)

        env_patch = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "HOUSE_RULES_HOME": str(self.hr_home),
            "CLAUDE_CONFIG_DIR": str(self.claude_dir),
            "CODEX_HOME": str(self.codex_dir),
            "KIMI_CODE_HOME": str(self.kimi_dir),
            "ANTIGRAVITY_CONFIG_DIR": str(self.agy_dir),
        }, clear=False)
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_default_home_is_dot_house_rules_and_honors_overrides(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True):
            self.assertEqual(hr.home_root(), self.home / ".house-rules")
            self.assertEqual(hr.cache_root(), self.home / ".house-rules" / "cache")
            self.assertEqual(hr.config_home(), self.home / ".house-rules")
        custom_home = self.tmp / "alt-hr"
        with mock.patch.dict(os.environ, {"HOUSE_RULES_HOME": str(custom_home)}, clear=True):
            self.assertEqual(hr.cache_root(), custom_home.resolve() / "cache")
            self.assertEqual(hr.config_home(), custom_home.resolve())
        xdg_cfg = self.tmp / "xdg-cfg"
        xdg_cache = self.tmp / "xdg-cache"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_cfg), "XDG_CACHE_HOME": str(xdg_cache)}, clear=True):
            self.assertEqual(hr.config_home(), xdg_cfg.resolve() / "house-rules")
            self.assertEqual(hr.cache_root(), xdg_cache.resolve() / "house-rules")

    def test_install_links_public_and_custom_literally_handles_override_and_survives_update(self):
        # Pre-seed an unrelated third-party skill and a Codex shadowing owned link
        third_party = self.home / ".agents" / "skills" / "alpha"
        third_party.mkdir(parents=True)
        (third_party / "SKILL.md").write_text("# Third party\n", encoding="utf-8")
        shadow_link = self.codex_dir / "skills" / "local-only"
        os.symlink(str(self.custom_repo / "skills" / "local-only"), str(shadow_link))

        # Dirty-home Kimi preflight with tomllib=None leaves pending edits untouched and sets refused=True
        with mock.patch.object(hs, "tomllib", None):
            blocked = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
            self.assertTrue(blocked.get("refused"))
            self.assertFalse((self.claude_dir / "CLAUDE.md").exists())
            self.assertFalse((self.claude_dir / "skills" / "alpha").is_symlink())
        report = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        first_trust_keys = report["hooks"]["trust_keys"]
        self.assertEqual(first_trust_keys, [f"{self.codex_dir / 'hooks.json'}:session_start:0:0", f"{self.codex_dir / 'hooks.json'}:session_start:0:1", f"{self.codex_dir / 'hooks.json'}:session_start:0:2", f"{self.codex_dir / 'hooks.json'}:pre_tool_use:0:0"])
        receipts = hs.write_install_receipts(self.hr_home, self.default_link, self.custom_link, report, user_home=self.home)
        self.assertEqual(len(receipts), 4)
        codex_rec = json.loads(next(p for p in receipts if p.name.startswith("codex_home-")).read_text(encoding="utf-8"))
        self.assertEqual((codex_rec["source_root"], codex_rec["source_revision"]), (str(self.default_link), "aaaaaaaaaaaa"))
        self.assertIn(str(self.codex_dir / "skills" / "local-only"), codex_rec["previous_skill_targets"])
        self.assertTrue(codex_rec["content_hashes"] and codex_rec["skills_inventory"])
        self.assertEqual(len(report["homes"]), 4)
        self.assertIn("shared", report["overrides"])
        self.assertTrue(any("same-name skill conflict" in f and "alpha" in f for f in report["findings"]))
        self.assertFalse(shadow_link.exists() or shadow_link.is_symlink())
        self.assertTrue((self.codex_dir / "skills" / ".system").is_dir())

        # Remove third-party conflict and re-run install -> 0 findings
        shutil.rmtree(third_party)
        report = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        self.assertEqual(report["findings"], [])

        # Links are literal (non-resolved), and custom wins on `shared`
        for folder in (self.claude_dir / "skills", self.home / ".agents" / "skills"):
            self.assertEqual(os.readlink(folder / "alpha"), str(self.default_link / "skills" / "alpha"))
            self.assertEqual(os.readlink(folder / "shared"), str(self.custom_link / "skills" / "shared"))
            self.assertEqual(os.readlink(folder / "local-only"), str(self.custom_link / "skills" / "local-only"))

        # Antigravity GEMINI.md preserves user rules and points custom index to ~/.house-rules/custom/INDEX.md
        gemini_text = (self.agy_dir / "GEMINI.md").read_text(encoding="utf-8")
        self.assertIn("Keep this line.", gemini_text)
        self.assertIn("<!-- house-rules:begin -->", gemini_text)
        self.assertIn(str(self.custom_link / "INDEX.md"), gemini_text)

        # Kimi config.toml has valid [[hooks]] preserving existing telemetry setting
        kimi_parsed = tomllib.loads((self.kimi_dir / "config.toml").read_text(encoding="utf-8"))
        self.assertTrue(kimi_parsed["telemetry"])
        self.assertEqual(len(kimi_parsed["hooks"]), 1)
        self.assertIn("house-rules exec --hook scripts/session_context.py kimi prompt", kimi_parsed["hooks"][0]["command"])

        # Hooked CLAUDE.md gates INDEX.md, STRUCTURE.md, rules/writing.md on session context; GEMINI.md uses direct paths
        claude_md = (self.claude_dir / "CLAUDE.md").read_text(encoding="utf-8")
        for rel in ("INDEX.md", "STRUCTURE.md", "rules/writing.md"):
            self.assertIn(f"when session context is absent", claude_md)
            self.assertIn(f"{self.default_link}/{rel}", gemini_text)
        self.assertIn("`STRUCTURE.md` via `house-rules path`", claude_md)
        self.assertIn("`rules/writing.md` via `house-rules path`", claude_md)
        self.assertNotIn("via `house-rules path`", gemini_text)
        # Converged reinstall with empty changes preserves created_files (no predecessor) and prior skill targets
        converged = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        self.assertEqual(converged["hooks"]["registered"], [])
        hs.write_install_receipts(self.hr_home, self.default_link, self.custom_link, converged, user_home=self.home)
        kept = json.loads(next(p for p in receipts if p.name.startswith("codex_home-")).read_text(encoding="utf-8"))
        self.assertIn(str(self.codex_dir / "skills" / "local-only"), kept["previous_skill_targets"])
        self.assertIn(str(self.codex_dir / "hooks.json"), kept["created_files"])
        (self.custom_repo / "sync.env").write_text("BUILD_HOOK=off\n", encoding="utf-8")
        off = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        self.assertTrue(any(b for _, b in off["hooks"]["registered"]))
        hs.write_install_receipts(self.hr_home, self.default_link, self.custom_link, off, user_home=self.home)
        after_off = json.loads(next(p for p in receipts if p.name.startswith("codex_home-")).read_text(encoding="utf-8"))
        self.assertIn(str(self.codex_dir / "hooks.json"), after_off["created_files"])
        self.assertTrue(after_off["backups"].get(str(self.codex_dir / "hooks.json")))

        # Advance default from rev_a -> rev_b (adding `beta`) and remove custom `shared` override
        os.unlink(self.default_link)
        os.symlink(str(self.rev_b), str(self.default_link))
        shutil.rmtree(self.custom_repo / "skills" / "shared")

        # Check-only detects drift without modifying links
        check = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, home=self.home,
                              refresh_only=True, check_only=True)
        self.assertTrue(any("beta" in f for f in check["findings"]))
        self.assertFalse((self.home / ".agents" / "skills" / "beta").exists())

        # Refresh updates skills cleanly without touching hooks
        refresh = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, home=self.home, refresh_only=True)
        self.assertEqual(refresh["findings"], [])
        self.assertEqual(refresh["hooks"]["registered"], [])
        self.assertEqual(os.readlink(self.home / ".agents" / "skills" / "beta"), str(self.default_link / "skills" / "beta"))
        self.assertEqual(os.readlink(self.home / ".agents" / "skills" / "shared"), str(self.default_link / "skills" / "shared"))

        # Second check-only reports zero findings; oversized custom index & missing context fail verification
        clean = hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home, refresh_only=True, check_only=True)
        self.assertEqual(clean["findings"], [])
        (self.custom_repo / "INDEX.md").write_text("# Custom\n" + ("x" * 12000) + "\n", encoding="utf-8")
        self.assertTrue(any("too long for one part" in f for f in hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home, refresh_only=True, check_only=True)["findings"]))
        (self.custom_repo / "INDEX.md").write_text("# Custom\n", encoding="utf-8")
        (self.rev_b / "rules" / "core.md").unlink()
        self.assertTrue(any("missing or unreadable required context file" in f for f in hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home, refresh_only=True, check_only=True)["findings"]))

    def test_kimi_toml_and_preview_source(self):
        cfg = self.kimi_dir / "config.toml"
        cfg.write_text('telemetry = true # don\'t change\n"\\u0068ooks" = [{ event = "Stop", command = """/bin/echo ]\n🚀\"""", tags = ["a", "b"], timeout = 5 }]\n', encoding="utf-8")
        hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        k_hooks = tomllib.loads(cfg.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(k_hooks[0], {"event": "Stop", "command": '/bin/echo ]\n🚀"', "tags": ["a", "b"], "timeout": 5})
        self.assertIn("house-rules exec --hook", k_hooks[1]["command"])
        # Empty current links.json (after unlink) must not revive a retired checkout from legacy links.json
        (self.hr_home / "house-rules.json").write_text('{"version": 1}\n', encoding="utf-8")
        self.assertEqual(hr._preview_public_source(self.default_link, REPO_ROOT, self.hr_home / "house-rules.json", include_legacy=True), (self.default_link, False))
        legacy_links = self.home / ".config/house-rules/links.json"
        legacy_links.parent.mkdir(parents=True, exist_ok=True)
        legacy_links.write_text(json.dumps({"version": 1, "links": [{"key": hr.DEFAULT_URL, "path": str(self.tmp / "removed-checkout")}]}), encoding="utf-8")
        (self.hr_home / "links.json").write_text('{"version": 1, "links": []}\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True):
            self.assertEqual(hr._preview_public_source(self.default_link, REPO_ROOT, self.hr_home / "house-rules.json", include_legacy=True), (self.default_link, False))
            self.assertEqual(hr._preview_public_source(self.default_link, REPO_ROOT, self.hr_home / "house-rules.json", include_legacy=False), (self.default_link, False))
            (self.hr_home / "links.json").unlink()
            self.assertEqual(hr._preview_public_source(self.default_link, REPO_ROOT, self.hr_home / "house-rules.json", include_legacy=False), (self.default_link, False))
        with mock.patch.dict(os.environ, {"HOUSE_RULES_LINK": str(REPO_ROOT), "HOUSE_RULES_REVISION": "a" * 40}):
            with self.assertRaises(hr.Failure):
                hr._preview_public_source(self.default_link, REPO_ROOT, self.hr_home / "house-rules.json")
        cfg.write_text(f'[[hooks]]\nevent = "UserPromptSubmit"\ncommand = "/usr/bin/python3 -I {self.default_link}/scripts/session_context.py kimi prompt"\ntimeout = 10\n', encoding="utf-8")
        hs.sync_homes(self.default_link, self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", home=self.home)
        k_migrated = tomllib.loads(cfg.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(len(k_migrated), 1)
        self.assertIn("house-rules exec --hook", k_migrated[0]["command"])
        alt_c = self.tmp / "preview-c"
        _make_skill(alt_c, "prev")
        self.assertIn((str(self.claude_dir / "skills/prev"), str(self.custom_link / "skills/prev")), hs.sync_homes(self.hr_home / "missing", self.custom_link, self.cmd_path, config_dir=self.hr_home, lib_dir=REPO_ROOT / "scripts", public_source=self.rev_a, custom_source=alt_c, home=self.home, dry_run=True)["skills"]["linked"])

    def test_migrate_legacy_xdg_config_copies_config_and_custom_link(self):
        legacy = self.home / ".config" / "house-rules"
        legacy.mkdir(parents=True)
        (legacy / "house-rules.json").write_text('{"version": 1}\n', encoding="utf-8")
        (legacy / "links.json").write_text('{"u": "/p"}\n', encoding="utf-8")
        lcache = self.home / ".cache" / "house-rules"
        (lcache / "revisions" / ("c" * 40)).mkdir(parents=True)
        os.symlink(str(lcache / "revisions" / ("c" * 40)), str(lcache / "default"))
        os.symlink(str(self.custom_repo), str(legacy / "custom"))
        fresh_home = self.home / ".house-rules"
        shutil.rmtree(fresh_home)
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_CACHE_HOME": str(self.tmp / "xc")}, clear=True):
            hr._migrate_legacy_config(dry_run=False)
            self.assertFalse((fresh_home / "links.json").exists())
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True):
            hr._migrate_legacy_config(dry_run=False)
            self.assertEqual((fresh_home / "house-rules.json").read_text(encoding="utf-8"), '{"version": 1}\n')
            self.assertEqual((fresh_home / "links.json").read_text(encoding="utf-8"), '{"u": "/p"}\n')
            self.assertEqual(os.readlink(fresh_home / "cache" / "default"), str(fresh_home / "cache" / "revisions" / ("c" * 40)))
            self.assertEqual(os.readlink(fresh_home / "custom"), str(self.custom_repo))
            # Compat link pointing at ~/.house-rules/custom must never self-import into ~/.house-rules/custom
            (fresh_home / "custom").unlink()
            (legacy / "custom").unlink()
            os.symlink(str(fresh_home / "custom"), str(legacy / "custom"))
            hr._migrate_legacy_config(dry_run=False)
            self.assertFalse((fresh_home / "custom").is_symlink())


if __name__ == "__main__":
    unittest.main()
