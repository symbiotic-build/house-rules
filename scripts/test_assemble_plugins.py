#!/usr/bin/env python3
"""Unit tests for Level-2 plugin assembly and custom/ overlay composition."""

import io
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assemble_plugins


REPO_ROOT = Path(__file__).resolve().parents[1]


class AssemblePluginsTest(unittest.TestCase):
    def setUp(self):
        self.config = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, XDG_CONFIG_HOME=self.config.name)
        self.addCleanup(self.env.stop)
        self.addCleanup(self.config.cleanup)
        self.env.start()

    def _build_fixture(self, root):
        for rel in ("INDEX.md", "PREFERENCES.md", "STRUCTURE.md", "INSTALL-AGENTS.md",
                    "CUSTOM.md", "CUSTOM-INDEX.example.md", "LICENSE"):
            (root / rel).write_text(f"# {rel}\n", encoding="utf-8")
        (root / "rules").mkdir()
        (root / "rules" / "core.md").write_text("# Core\n", encoding="utf-8")
        (root / "docs").mkdir()
        (root / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
        (root / "prompts" / "skills").mkdir(parents=True)
        (root / "prompts" / "skills" / "code-canon.md").write_text("# Code canon\n", encoding="utf-8")
        for skill in ("alpha", "beta"):
            skill_dir = root / "skills" / skill
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                f"---\nname: {skill}\ndescription: {skill} public\n---\n# {skill}\n",
                encoding="utf-8",
            )
        shutil.copytree(REPO_ROOT / "plugins", root / "plugins")

        custom = root / "custom"
        (custom / "rules").mkdir(parents=True)
        (custom / "INDEX.md").write_text("# Custom index\n", encoding="utf-8")
        (custom / "rules" / "local.md").write_text("# Local rule\n", encoding="utf-8")
        for skill, desc in (("beta", "beta overridden"), ("gamma", "gamma custom")):
            skill_dir = custom / "skills" / skill
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                f"---\nname: {skill}\ndescription: {desc}\n---\n# {skill}\n",
                encoding="utf-8",
            )

    def test_assembles_all_targets_with_custom_override_and_no_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            root.mkdir()
            self._build_fixture(root)
            machine = Path(self.config.name) / "house-rules" / "custom"
            shutil.copytree(root / "custom", machine)
            for unsafe in (root, root / "plugins", root / "skills", root / "custom"):
                with self.assertRaisesRegex(ValueError, "overlaps assembly input"):
                    assemble_plugins.main(["--source-root", str(root), "--out", str(unsafe), "--target", "agy"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = assemble_plugins.main([
                    "--source-root", str(root),
                    "--house-rules-root", str(root),
                    "--python", "/usr/bin/python3",
                    "--target", "all",
                    "--out", str(out),
                    "--include-custom",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual([item["target"] for item in payload["results"]],
                             ["agy", "claude-code", "codex"])
            for item in payload["results"]:
                self.assertEqual(item["skills"], ["alpha", "beta", "gamma"])

            # Custom skill overrides public same-named skill cleanly.
            for bundle_skills in (out / "agy" / "skills", out / "claude-code" / "skills"):
                beta_text = (bundle_skills / "beta" / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("beta overridden", beta_text)
                self.assertTrue((bundle_skills / "gamma" / "SKILL.md").is_file())

            # Templates render placeholders and preserve valid JSON.
            agy_rules = (out / "agy" / "rules" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertNotIn("<HOUSE_RULES_ROOT>", agy_rules)
            self.assertNotIn("<CUSTOM_INDEX>", agy_rules)
            self.assertIn(str(root / "custom" / "INDEX.md"), agy_rules)
            self.assertTrue((out / "agy" / "prompts" / "skills" / "code-canon.md").is_file())
            self.assertTrue((out / "claude-code" / "prompts" / "skills" / "code-canon.md").is_file())
            self.assertTrue((out / "claude-code" / "rules" / "custom-INDEX.md").is_file())
            self.assertTrue((out / "claude-code" / "rules" / "custom" / "local.md").is_file())
            for target in ("agy", "claude-code"):
                for rel in ("INDEX.md", "PREFERENCES.md", "STRUCTURE.md", "INSTALL-AGENTS.md",
                            "CUSTOM.md", "CUSTOM-INDEX.example.md", "rules/core.md", "docs/guide.md"):
                    self.assertTrue((out / target / rel).is_file(), (target, rel))

            for hooks_path in (
                out / "agy" / "hooks.json",
                out / "claude-code" / "hooks" / "hooks.json",
                out / "codex" / "hooks.json",
            ):
                raw = hooks_path.read_text(encoding="utf-8")
                self.assertNotIn("<PYTHON>", raw)
                self.assertNotIn("<HOUSE_RULES_ROOT>", raw)
                json.loads(raw)
            (machine / "rules").mkdir(parents=True, exist_ok=True)
            (machine / "INDEX.md").write_text("# Machine\n")
            (machine / "rules" / "machine.md").write_text("# Machine rule\n")
            assemble_plugins.main(["--source-root", str(root), "--out", str(out),
                                   "--target", "claude-code", "--include-custom"])
            self.assertEqual((out / "claude-code" / "rules" / "custom-INDEX.md").read_text(), "# Machine\n")
            self.assertTrue((out / "claude-code" / "rules" / "custom" / "machine.md").is_file())

    def test_custom_root_override_and_quoted_paths_render_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo "quoted"'
            custom = Path(tmp) / "external-custom"
            out = Path(tmp) / "out"
            root.mkdir()
            self._build_fixture(root)
            (custom / "skills" / "ext").mkdir(parents=True)
            (custom / "skills" / "ext" / "SKILL.md").write_text("---\nname: ext\ndescription: ext\n---\n", encoding="utf-8")
            (custom / "INDEX.md").write_text("# External\n", encoding="utf-8")

            argv = ["--source-root", str(root), "--python", '/usr/bin/python3 "x"',
                    "--target", "agy", "--out", str(out), "--include-custom",
                    "--custom-root", str(custom)]
            self.assertEqual(assemble_plugins.main(argv), 0)
            agy_rules = (out / "agy" / "rules" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn(str(custom / "INDEX.md"), agy_rules)
            self.assertTrue((out / "agy" / "skills" / "ext" / "SKILL.md").is_file())
            for target in ("claude-code", "codex"):
                with self.assertRaisesRegex(ValueError, "cannot be delivered"):
                    assemble_plugins.main([*argv[:argv.index("agy")], target, *argv[argv.index("agy") + 1:]])

    def test_codex_skill_linker_preserves_third_party_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            out = Path(tmp) / "out"
            agents_skills = Path(tmp) / "agents-skills"
            root.mkdir()
            self._build_fixture(root)

            # Pre-populate a mismatched-name House Rules link and an unrelated symlink.
            agents_skills.mkdir()
            (agents_skills / "alpha").symlink_to(root / "skills" / "beta")
            other_target = Path(tmp) / "external-skill"
            other_target.mkdir()
            (agents_skills / "gamma").symlink_to(other_target)
            stale = agents_skills / "stale"
            stale.symlink_to(root / "skills" / "stale")
            preview = assemble_plugins.link_codex_skills(
                assemble_plugins.discover_skills(root, include_custom=True), agents_skills,
                [root / "skills", root / "custom" / "skills"], dry_run=True)
            self.assertEqual(preview["planned_unlink"], ["stale"])
            self.assertTrue(stale.is_symlink())

            buf = io.StringIO()
            machine = Path(self.config.name) / "house-rules" / "custom"
            shutil.copytree(root / "custom", machine)
            with redirect_stdout(buf):
                rc = assemble_plugins.main([
                    "--source-root", str(root),
                    "--target", "codex",
                    "--out", str(out),
                    "--include-custom",
                    "--link-codex-skills", str(agents_skills),
                    "--json",
                ])
            self.assertEqual(rc, 0)
            link_res = json.loads(buf.getvalue())["results"][0]["link_result"]
            self.assertEqual(link_res["planned_link"], ["beta"])
            self.assertEqual([s["name"] for s in link_res["skipped"]], ["alpha", "gamma"])
            self.assertEqual((agents_skills / "alpha").resolve(), (root / "skills" / "beta").resolve())
            self.assertEqual((agents_skills / "beta").resolve(),
                             (machine / "skills" / "beta").resolve())
            self.assertFalse(stale.is_symlink())

    def test_codex_skill_linker_recognizes_symlinked_house_rules_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            real_root = Path(tmp) / "real-repo"
            link_root = Path(tmp) / "house-rules-main"
            out = Path(tmp) / "out"
            agents_skills = Path(tmp) / "agents-skills"
            real_root.mkdir()
            self._build_fixture(real_root)
            link_root.symlink_to(real_root)

            agents_skills.mkdir()
            (agents_skills / "alpha").symlink_to(link_root / "skills" / "alpha")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = assemble_plugins.main([
                    "--source-root", str(real_root),
                    "--house-rules-root", str(link_root),
                    "--target", "codex",
                    "--out", str(out),
                    "--link-codex-skills", str(agents_skills),
                    "--dry-run",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            link_res = json.loads(buf.getvalue())["results"][0]["link_result"]
            self.assertEqual(link_res["planned_link"], ["alpha", "beta"])
            self.assertEqual(link_res["unchanged"], [])
            self.assertTrue(link_res["dry_run"])
            self.assertEqual(link_res["skipped"], [])

    def test_generated_hooks_use_exec_and_build_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "repo", Path(tmp) / "out"
            root.mkdir()
            self._build_fixture(root)
            command = Path(tmp) / "house-rules"
            command.write_text("#!/bin/sh\nexit 0\n")
            command.chmod(0o755)
            (root / "custom" / "sync.env").write_text(f"BUILD_HOOK_LOG={tmp}/build.log\n")
            assemble_plugins.main(["--source-root", str(root), "--out", str(out),
                                   "--target", "all", "--command", str(command)])
            for target, hook in (("claude-code", out / "claude-code" / "hooks" / "hooks.json"),
                                 ("codex", out / "codex" / "hooks.json")):
                hooks = json.loads(hook.read_text())["hooks"]
                self.assertIn(f"{command} exec --hook scripts/session_context.py",
                              hooks["SessionStart"][0]["hooks"][0]["command"])
                self.assertIn(f"--log {tmp}/build.log", hooks["PreToolUse"][0]["hooks"][0]["command"])
                self.assertIn("scripts/checks/build_hook.py", hooks["PreToolUse"][0]["hooks"][0]["command"])
                self.assertNotIn("exec --hook", hooks["PreToolUse"][0]["hooks"][0]["command"])
            with patch.object(assemble_plugins.shutil, "which", return_value=None):
                assemble_plugins.main(["--source-root", str(root), "--python", "/usr/bin/python3",
                                       "--out", str(out), "--target", "claude-code"])
                pre_cmd = json.loads((out / "claude-code" / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
                self.assertEqual(shlex.split(pre_cmd)[:2], ["/usr/bin/python3", "-I"])
                self.assertTrue(shlex.split(pre_cmd)[2].endswith("scripts/checks/build_hook.py"))
                (root / "custom" / "sync.env").write_text("BUILD_HOOK=off\n")
                assemble_plugins.main(["--source-root", str(root), "--out", str(out),
                                       "--target", "all"])
            for hook in (out / "claude-code" / "hooks" / "hooks.json", out / "codex" / "hooks.json"):
                hooks = json.loads(hook.read_text())["hooks"]
                self.assertNotIn("PreToolUse", hooks)
                self.assertIn(" -I ", hooks["SessionStart"][0]["hooks"][0]["command"])
                self.assertIn("scripts/house_rules.py exec --hook scripts/session_context.py",
                              hooks["SessionStart"][0]["hooks"][0]["command"])
            self.assertNotIn("custom/INDEX.md", (out / "agy" / "rules" / "AGENTS.md").read_text())

    def test_runtime_checkout_guard_and_read_only_agy_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, runtime = Path(tmp) / "source", Path(tmp) / "runtime"
            root.mkdir()
            runtime.mkdir()
            self._build_fixture(root)
            (runtime / "skills").mkdir()
            (runtime / "custom").mkdir()
            for out in (runtime, runtime / "skills", runtime / "custom"):
                with self.assertRaisesRegex(ValueError, "overlaps assembly input"):
                    assemble_plugins.main(["--source-root", str(root), "--house-rules-root", str(runtime),
                                           "--target", "agy", "--out", str(out)])
            rule = root / "rules" / "core.md"
            rule.chmod(0o444)
            out = root / ".tmp" / "plugins"
            assemble_plugins.main(["--source-root", str(root), "--house-rules-root", str(runtime),
                                   "--target", "agy", "--out", str(out)])
            self.assertTrue((out / "agy" / "rules" / "core.md").read_text().startswith("---\ntrigger: manual\n---\n"))
            rule.chmod(0o644)

    def test_policy_overlay_requires_global_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "repo", Path(tmp) / "out"
            root.mkdir()
            self._build_fixture(root)
            for target in ("claude-code", "codex"):
                with self.assertRaisesRegex(ValueError, "make the complete overlay available"):
                    assemble_plugins.main(["--source-root", str(root), "--target", target,
                                           "--out", str(out), "--include-custom"])
            external = Path(tmp) / "external"
            (external / "skills" / "ext").mkdir(parents=True)
            (external / "skills" / "ext" / "SKILL.md").write_text("---\nname: ext\ndescription: ext\n---\n")
            assemble_plugins.main(["--source-root", str(root), "--target", "codex",
                                   "--out", str(out), "--include-custom", "--custom-root", str(external)])
            self.assertTrue((out / "codex" / "skills-manifest.json").is_file())
            global_custom = Path(self.config.name) / "house-rules" / "custom"
            (global_custom / "rules").mkdir(parents=True)
            (global_custom / "rules" / "local.md").write_text("# Incomplete\n")
            with self.assertRaisesRegex(ValueError, "make the complete overlay available"):
                assemble_plugins.main(["--source-root", str(root), "--target", "claude-code",
                                       "--out", str(out), "--include-custom"])
            (global_custom / "INDEX.md").write_text("# Global\n")
            assemble_plugins.main(["--source-root", str(root), "--target", "claude-code",
                                   "--out", str(out), "--include-custom"])
            self.assertEqual((out / "claude-code" / "rules" / "custom-INDEX.md").read_text(), "# Global\n")

    def test_codex_reconciles_deselected_external_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, external, out, links = (Path(tmp) / name for name in ("repo", "external", "out", "links"))
            root.mkdir()
            self._build_fixture(root)
            global_custom = Path(self.config.name) / "house-rules" / "custom"
            global_custom.mkdir(parents=True)
            (global_custom / "INDEX.md").write_text("# Global\n")
            (external / "skills" / "beta").mkdir(parents=True)
            (external / "skills" / "gamma").mkdir()
            for name in ("beta", "gamma"):
                (external / "skills" / name / "SKILL.md").write_text(f"# {name}\n")
            base = ["--source-root", str(root), "--target", "codex", "--out", str(out),
                    "--link-codex-skills", str(links)]
            assemble_plugins.main([*base, "--custom-root", str(external), "--include-custom"])
            receipt = Path(self.config.name) / "house-rules" / "codex-plugin-links.json"
            before = receipt.read_text()
            buf = io.StringIO()
            with redirect_stdout(buf):
                assemble_plugins.main([*base, "--dry-run"])
            self.assertIn("dry-run: planned_link=1 planned_unlink=1", buf.getvalue())
            self.assertEqual(receipt.read_text(), before)
            self.assertTrue((links / "gamma").is_symlink())
            with redirect_stdout(buf):
                assemble_plugins.main(base)
            self.assertFalse((links / "gamma").is_symlink())
            self.assertEqual((links / "beta").resolve(), (root / "skills" / "beta").resolve())


if __name__ == "__main__":
    unittest.main()
