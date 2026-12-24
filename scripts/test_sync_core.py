from sync_test_support import (
    contextlib,
    importlib,
    io,
    json,
    os,
    Path,
    re,
    shlex,
    shutil,
    stat,
    subprocess,
    sys,
    tempfile,
    time,
    unittest,
    mock,
    REPO,
    SCRIPT,
    SPEC,
    sync,
    context,
    RULES,
    NEEDS_TOML,
    SyncFixture,
)

class SyncTests(SyncFixture, unittest.TestCase):
    def test_removed_fix_option_is_rejected_without_installation_writes(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                sync.main(["--root", str(self.root), "--fix"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertFalse((self.claude / "CLAUDE.md").exists())
        self.assertFalse((self.root / "custom").exists())

    def test_default_run_updates_then_reports_new_skill_without_installing(self):
        self.install_fixture()
        self.write(self.origin / "skills/new/SKILL.md", "# New\n")
        self.commit(self.origin, ["skills/new/SKILL.md"])
        with mock.patch.object(sync, "git", wraps=sync.git) as calls:
            code, out, err = self.invoke()
        revision = self.git(self.origin, "rev-parse", "HEAD")
        self.assertTrue(any(call.args[1:] == ("merge", "--ff-only", "--no-overwrite-ignore", revision)
                            for call in calls.call_args_list))
        self.assertEqual(sum("fetch" in call.args for call in calls.call_args_list), 1)
        self.assertFalse(any("pull" in call.args for call in calls.call_args_list))
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"),
                         self.git(self.origin, "rev-parse", "HEAD"))
        for folder in (self.claude / "skills", self.home / ".agents/skills"):
            self.assertIn(str(folder / "new"), out)
            self.assertFalse((folder / "new").exists())
        self.assertFalse((self.root / "custom").exists())

    def test_missing_rule_files_are_reported_without_installation_writes(self):
        self.install_fixture()
        for name in RULES:
            with self.subTest(name=name):
                path = self.root / f"rules/{name}.md"
                text = path.read_text()
                path.unlink()
                code, out, err = self.invoke()
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"missing rule file: {path}", out)
                self.assertFalse(path.exists())
                self.assertEqual(err, "")
                path.write_text(text)

    def test_compaction_wording_is_the_authoritative_template(self):
        self.assertIn("At session start and after every context compaction or reset, read "
                      f"`{self.root}/INDEX.md`.", sync.template(self.root))

    def test_renamed_index_is_required_without_old_index_fallback(self):
        index = self.root / 'INDEX.md'
        self.write(self.root / 'AGENTS.md', index.read_text())
        findings = []
        self.assertEqual(sync.always_load(self.root, findings),
                         [self.root / f'rules/{name}.md' for name in RULES])
        self.assertEqual(findings, [])
        index.unlink()
        self.assertEqual(sync.always_load(self.root, findings), [])
        self.assertEqual(findings, [f'missing index: {index}'])

    def test_later_verification_errors_preserve_earlier_findings(self):
        real_read, real_scan = Path.read_bytes, os.scandir
        for operation in ("read", "scan"):
            with self.subTest(operation=operation):
                def read(path):
                    if operation == "read" and path == self.codex / "AGENTS.md":
                        raise PermissionError("fixture instruction read denied")
                    return real_read(path)

                def scan(path):
                    if operation == "scan" and Path(path) == self.claude / "skills":
                        raise PermissionError("fixture skill scan denied")
                    return real_scan(path)

                self.write(self.codex / "AGENTS.md", "Local rules\n")
                (self.claude / "skills").mkdir(exist_ok=True)
                with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=read), \
                        mock.patch.object(os, "scandir", side_effect=scan):
                    code, out, err = self.invoke()
                self.assertEqual(code, 2, out + err)
                self.assertIn(f"REPORT: missing block: {self.claude / 'CLAUDE.md'}", out)
                self.assertIn("verification incomplete", out)
                self.assertIn("3 homes selected", out)
                self.assertNotIn("homes checked", out)
                self.assertIn(f"{1 if operation == 'read' else 5} findings", out)
                failure = "instruction read" if operation == "read" else "skill scan"
                self.assertIn(f"fixture {failure} denied", err)

    def test_documented_sync_command_quotes_source_paths_with_spaces(self):
        text = (REPO / "INSTALL-AGENTS.md").read_text(encoding="utf-8")
        command = re.search(r"^python3 .*scripts/sync\.py.*$", text, re.M).group()
        root = "/opt/House Rules"
        self.assertEqual(shlex.split(command.replace("<HOUSE_RULES_ROOT>", root), comments=True),
                         ["python3", f"{root}/scripts/sync.py"])


class SyncHomeTests(SyncFixture, unittest.TestCase):
    def test_old_index_blocks_are_stale_in_every_known_home(self):
        self.install_fixture()
        old_block = sync.template(self.root).replace('/INDEX.md', '/AGENTS.md')
        paths = [self.claude / 'CLAUDE.md', self.codex / 'AGENTS.md',
                 self.kimi / 'AGENTS.md', self.codex / 'AGENTS.override.md']
        for path in paths:
            with self.subTest(path=path):
                self.write(path, old_block)
                findings, selected = [], []
                sync.verify(self.root, self.home, findings, selected)
                self.assertEqual(findings, [f'stale block: {path}'])
                self.assertEqual(path.read_text(), old_block)
                if path.name == 'AGENTS.override.md':
                    path.unlink()
                else:
                    self.write(path, sync.template(self.root))

    def test_an_installation_through_a_stable_link_to_the_checkout_is_current(self):
        alias = self.base / "current"
        alias.symlink_to(self.root, target_is_directory=True)
        self.install_fixture()
        for path in (self.claude / "CLAUDE.md", self.codex / "AGENTS.md", self.kimi / "AGENTS.md"):
            self.write(path, path.read_text().replace(str(self.root), str(alias)))
        for folder in (self.claude / "skills", self.home / ".agents/skills"):
            for link in list(folder.iterdir()):
                link.unlink()
                link.symlink_to(alias / "skills" / link.name)
        findings = []
        sync.verify(self.root, self.home, findings, [], alias)
        self.assertEqual([f for f in findings if "hook" not in f], [])
        unrelated = self.claude / "skills/sample"
        unrelated.unlink()
        unrelated.symlink_to(self.base / "elsewhere/skills/sample")
        findings = []
        sync.verify(self.root, self.home, findings, [], alias)
        self.assertEqual([f for f in findings if "hook" not in f], [f"same-name skill conflict: {unrelated}"])

    def test_antigravity_home_needs_the_block_once_and_no_shadowing_skill(self):
        self.install_fixture()
        config = self.home / ".gemini/config"
        config.mkdir(parents=True)

        def reported():
            findings = []
            sync.verify(self.root, self.home, findings, [])
            return findings

        self.assertEqual(reported(), [f"missing block: {config / 'AGENTS.md'}"])
        self.write(config / "AGENTS.md", sync.template(self.root))
        self.assertEqual(reported(), [])
        self.write(config / "GEMINI.md", sync.template(self.root))
        (config / "plugins/house-rules").mkdir(parents=True)
        self.link(config / "skills/sample", self.root / "skills/sample")
        self.assertEqual(reported(), [
            f"duplicate managed block: {config / 'GEMINI.md'}",
            f"House Rules plugin loads beside the managed block: {config / 'plugins/house-rules'}",
            f"shadowing skill: {config / 'skills/sample'}"])

    def test_documented_windows_homes_preserve_backslashes(self):
        text = (REPO / "INSTALL-AGENTS.md").read_text(encoding="utf-8")
        values = [r"C:\Users\example\.codex-extra", r"\\server\share\.codex-extra"]
        for value in values:
            with self.subTest(value=value):
                line = f"CODEX_HOME='{value}'"
                self.assertTrue(line in text, f"missing quoted example: {line}")
                self.assertEqual(shlex.split(line, comments=True), [f"CODEX_HOME={value}"])

    def test_bad_configuration_and_invalid_codex_home_fail_visibly(self):
        for text in ("UNKNOWN=/example\n", 'CODEX_HOME="relative"\n', "CODEX_HOME=$(false)\n"):
            with self.subTest(text=text):
                self.write(self.root / "custom/sync.env", text)
                code, _, err = self.invoke()
                self.assertEqual(code, 2)
                self.assertIn("ERROR:", err)
        (self.root / "custom/sync.env").unlink()
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home / "absent")}):
            code, _, err = self.invoke()
            self.assertEqual(code, 2)
            self.assertIn("CODEX_HOME", err)
        (self.codex / "config.toml").unlink()
        self.assertIn("not a Codex home", self.invoke()[2])

    def test_malformed_duplicate_reversed_and_mixed_markers_are_not_changed(self):
        path = self.claude / "CLAUDE.md"
        cases = ["<!-- forge:begin -->", "<!-- forge:end --><!-- forge:begin -->",
                 "<!-- forge:begin --><!-- house-rules:end -->",
                 sync.template(self.root) + sync.template(self.root)]
        for text in cases:
            with self.subTest(text=text):
                self.write(path, text)
                code, out, err = self.invoke()
                self.assertNotEqual(code, 0)
                self.assertIn("malformed or multiple", out)
                self.assertEqual(path.read_text(), text)

    def test_unrelated_files_directories_and_symlinks_are_never_overwritten(self):
        entries = [self.claude / "skills/sample", self.home / ".agents/skills/sample",
                   self.codex / "skills/sample", self.kimi / "skills/sample"]
        self.write(entries[0], "Foreign file\n")
        self.write(entries[1] / "SKILL.md", "Foreign directory\n")
        self.link(entries[2], self.home / "unrelated")
        self.link(entries[3], self.root / "skills/different-name")
        self.assert_conflicts(entries)
        self.assertEqual(entries[0].read_text(), "Foreign file\n")
        self.assertEqual((entries[1] / "SKILL.md").read_text(), "Foreign directory\n")
        self.assertEqual(os.readlink(entries[2]), str(self.home / "unrelated"))
        self.assertEqual(os.readlink(entries[3]), str(self.root / "skills/different-name"))

    def test_written_link_target_determines_ownership(self):
        path = self.claude / "skills/sample"
        target = self.root / "skills/sample"
        self.link(path, os.path.relpath(target, path.parent))
        self.assertEqual(path.resolve(), target)
        self.assertFalse(sync.owned_link(path, {str(self.root)}))
        self.assert_conflicts([path])

    def test_skill_folder_alias_into_codex_system_is_rejected(self):
        self.install_fixture()
        system = self.codex / "skills/.system"
        self.write(system / "marker", "Protected\n")
        folder = self.claude / "skills"
        folder.rename(self.claude / "original-skills")
        folder.symlink_to(system, target_is_directory=True)
        code, _, err = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("protected", err)
        self.assertFalse(sync.present(system / "sample"))
        self.assertEqual((system / "marker").read_text(), "Protected\n")

    def test_named_home_instruction_duplicates_are_reported(self):
        self.install_fixture()
        for name in ("AGENTS.md", "CLAUDE.md"):
            with self.subTest(name=name):
                path = self.home / name
                self.write(path, "Local rules\n<!-- forge:begin -->old<!-- forge:end -->")
                before = path.read_bytes()
                code, out, err = self.invoke()
                self.assertEqual(code, 1, out + err)
                self.assertIn("duplicate", out)
                self.assertIn(str(path), out)
                self.assertEqual(path.read_bytes(), before)
                path.unlink()

    def test_broken_default_homes_are_visible(self):
        self.claude.rmdir()
        for dangling in (False, True):
            with self.subTest(dangling=dangling):
                if dangling:
                    self.link(self.claude, self.home / "absent")
                else:
                    self.write(self.claude, "not a directory")
                try:
                    code, _, err = self.invoke()
                    self.assertEqual(code, 2, err)
                    self.assertIn(str(self.claude), err)
                finally:
                    self.claude.unlink()

    def test_missing_links_stale_and_missing_blocks_are_reported_without_writes(self):
        original = "Operator rules\n<!-- house-rules:begin -->\nstale\n<!-- house-rules:end -->\nTail\n"
        self.write(self.claude / "CLAUDE.md", original)
        self.write(self.codex / "AGENTS.md", "Codex rules\n")
        before = sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*"))
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        for reason in ("stale block", "missing block", "missing or stale skill link"):
            self.assertIn(reason, out)
        self.assertFalse((self.root / "custom").exists())
        self.assertEqual(before, sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*")))
        self.assertEqual((self.claude / "CLAUDE.md").read_text(), original)
        self.assertEqual((self.codex / "AGENTS.md").read_text(), "Codex rules\n")

    def test_manual_installation_is_clean_on_repeated_runs_without_receipts(self):
        self.install_fixture()
        for _ in range(2):
            code, out, err = self.invoke()
            self.assertEqual(code, 0, out + err)
            self.assertIn("3 homes checked; 0 findings", out)
            self.assertFalse((self.root / "custom").exists())

    def test_extra_homes_are_only_checked_when_configured(self):
        self.install_fixture()
        extra = self.home / "extra codex"
        self.write(extra / "config.toml", "# fixture\n")
        self.assertEqual(self.invoke()[0], 0)
        self.write(self.root / "custom/sync.env", f'CODEX_HOME="{extra}" # extra\n')
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(str(extra / "AGENTS.md"), out)
        self.assertIn("4 homes checked", out)
        self.assertIn(f"missing session context hook: {extra / 'hooks.json'}", out)
        self.assertFalse((extra / "AGENTS.md").exists())
        self.write(extra / "AGENTS.md", sync.template(self.root))
        self.register_hook(extra / "hooks.json", "codex")
        self.assertEqual(self.invoke()[0], 0)

    def test_extra_claude_and_kimi_homes_and_environment_defaults(self):
        extra_claude, extra_kimi = self.home / "claude extra", self.home / "kimi extra"
        extra_claude.mkdir()
        extra_kimi.mkdir()
        self.write(self.root / "custom/sync.env",
                   f'CLAUDE_CONFIG_DIR="{extra_claude}"\nKIMI_CODE_HOME="{extra_kimi}"\n')
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(extra_claude)}):
            code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        for path in (extra_claude / "CLAUDE.md", extra_claude / "skills/sample",
                     extra_kimi / "AGENTS.md"):
            self.assertIn(str(path), out)
            self.assertFalse(path.exists())
        self.assertNotIn(str(self.claude), out)

    def test_override_and_instruction_symlink_are_checked_without_writes(self):
        self.install_fixture()
        target = self.home / "instructions.md"
        self.write(target, "Local rules\n")
        (self.codex / "AGENTS.override.md").symlink_to(target)
        self.write(self.codex / "AGENTS.md", "Inactive rules\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(str(self.codex / "AGENTS.override.md"), out)
        self.assertNotIn(str(self.codex / "AGENTS.md"), out)
        self.assertTrue((self.codex / "AGENTS.override.md").is_symlink())
        self.assertEqual(target.read_text(), "Local rules\n")
        self.assertEqual((self.codex / "AGENTS.md").read_text(), "Inactive rules\n")
        self.write(target, "Local rules\n" + sync.template(self.root))
        self.assertEqual(self.invoke()[0], 0)

    def test_shared_instruction_target_is_reported_for_every_home(self):
        self.install_fixture()
        target, alias = self.codex / "AGENTS.md", self.kimi / "AGENTS.md"
        alias.unlink()
        alias.symlink_to(target)
        self.write(target, "Shared rules\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        for path in (target, alias):
            self.assertIn(f"missing block: {path}", out)
        self.assertEqual(target.read_text(), "Shared rules\n")
        self.assertTrue(alias.is_symlink())

    def test_legacy_markers_are_reported_without_changing_surrounding_bytes(self):
        for family in ("forge", "groundwork"):
            with self.subTest(family=family):
                path = self.claude / "CLAUDE.md"
                original = f"Before\r\n<!-- {family}:begin -->\r\nold\r\n<!-- {family}:end -->\r\nAfter\r\n"
                path.write_bytes(original.encode())
                path.chmod(0o640)
                code, out, err = self.invoke()
                self.assertEqual(code, 1, err)
                self.assertIn(f"stale block: {path}", out)
                self.assertEqual(path.read_bytes(), original.encode())
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_owned_removed_and_shadowing_links_are_reported_and_system_is_excluded(self):
        self.install_fixture()
        removed = self.home / ".agents/skills/removed"
        shadow = self.codex / "skills/sample"
        kimi_shadow = self.kimi / "skills/sample"
        self.link(removed, self.root / "skills/removed")
        self.link(shadow, self.root / "skills/sample")
        self.link(kimi_shadow, self.root / "skills/sample")
        system = self.codex / "skills/.system"
        self.write(system / "sample/SKILL.md", "Protected\n")
        self.link(system / "removed", self.root / "skills/removed")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(f"removed skill: {removed}", out)
        for path in (shadow, kimi_shadow):
            self.assertIn(f"shadowing skill: {path}", out)
        for path in (removed, shadow, kimi_shadow, system / "removed"):
            self.assertTrue(path.is_symlink())
        self.assertEqual((system / "sample/SKILL.md").read_text(), "Protected\n")
        self.assertNotIn(str(system), out)

    def test_prior_receipt_roots_identify_owned_stale_and_removed_links(self):
        old = self.base / "previous-source"
        stale, removed = self.claude / "skills/sample", self.claude / "skills/removed"
        self.link(stale, old / "skills/sample")
        self.link(removed, old / "skills/removed")
        self.receipt({"source_root": str(old)})
        receipt = self.root / "custom/installations/fixture.json"
        before = receipt.read_bytes()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(f"missing or stale skill link: {stale}", out)
        self.assertIn(f"removed skill: {removed}", out)
        self.assertEqual(os.readlink(stale), str(old / "skills/sample"))
        self.assertEqual(receipt.read_bytes(), before)
        self.assertFalse((self.root / "custom/backups").exists())

    def test_alias_skill_folders_are_checked_for_both_scan_roles(self):
        self.install_fixture()
        folder = self.codex / "skills"
        folder.symlink_to(self.home / ".agents/skills", target_is_directory=True)
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(f"shadowing skill: {folder / 'sample'}", out)
        self.assertTrue((self.home / ".agents/skills/sample").is_symlink())

    def test_stale_written_link_through_source_alias_is_reported(self):
        self.install_fixture()
        old = self.base / "old-source"
        self.link(old, self.root)
        path = self.claude / "skills/sample"
        path.unlink()
        self.link(path, old / "skills/sample")
        self.receipt({"previous_roots": [str(old)]})
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(f"missing or stale skill link: {path}", out)
        self.assertEqual(os.readlink(path), str(old / "skills/sample"))

    def test_receipt_and_skill_scan_errors_reach_caller(self):
        directory = self.root / "custom/installations"
        directory.mkdir(parents=True)
        real_scan = os.scandir
        for denied in (directory, self.root / "skills", self.claude / "skills"):
            denied.mkdir(exist_ok=True)
            with self.subTest(denied=denied):
                def scan(path):
                    if Path(path) == denied:
                        raise PermissionError("fixture scan denied")
                    return real_scan(path)
                with mock.patch.object(os, "scandir", side_effect=scan):
                    code, _, err = self.invoke()
                self.assertEqual(code, 2, err)
                self.assertIn("fixture scan denied", err)

    def test_malformed_receipt_roots_fail_visibly(self):
        for data in ([], {"previous_roots": None}, {"previous_roots": "not a list"},
                     {"source_root": "relative"}, {"previous_roots": [1]}):
            with self.subTest(data=data):
                self.receipt(data)
                code, _, err = self.invoke()
                self.assertEqual(code, 2, err)
                self.assertIn("fixture.json", err)

    def test_dangling_instruction_link_is_reported_without_replacing_it(self):
        path = self.codex / "AGENTS.override.md"
        self.link(path, self.home / "missing-target")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn(f"instruction symlink has no regular target: {path}", out)
        self.assertTrue(path.is_symlink())




class DriftTests(SyncFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("HERMES_HOME", None)
        self.imports = self.home / ".hermes/skills/imports"
        self.write(self.imports / "sample/SKILL.md", "# Sample\nA local edit.\n")
        self.write(self.imports / "sample/notes.md", "added by the host\n")
        self.write(self.imports / "sample/__pycache__/x.pyc", "byproduct")
        self.write(self.imports / "operator-writing/SKILL.md", "# Operator writing\n")
        self.write(self.imports / "nested/sample/SKILL.md", "# Sample")
        self.write(self.imports / ".archive/sample/SKILL.md", "archived\n")
        self.link(self.claude / "skills/sample", self.root / "skills/sample")

    def snapshot(self):
        return {path: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in sorted(self.base.rglob("*")) if path.is_file() and not path.is_symlink()}

    def test_check_drift_reports_each_drifted_copy_with_its_diff_size_and_changes_nothing(self):
        self.write(self.origin / "later", "fixture")
        self.commit(self.origin, ["later"])
        head, before = self.git(self.root, "rev-parse", "HEAD"), self.snapshot()
        code, out, err = self.invoke("--check-drift")
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"DRIFT: {self.imports / 'sample'} (skills/sample at {head[:12]}): 2 files differ, +2 -0 lines",
                      out)
        self.assertIn("  changed: SKILL.md +1 -0\n  only in copy: notes.md +1 -0\n", out)
        self.assertIn(f"DRIFT: {self.imports / 'nested/sample'} (skills/sample at {head[:12]}): 1 file differs, "
                      "+1 -1 lines\n  changed: SKILL.md +1 -1\n", out)
        self.assertNotIn("operator-writing", out)
        self.assertNotIn(".archive", out)
        self.assertIn(f"3 copies checked against {head[:12]}; 2 drifted", out)
        self.assertEqual((self.git(self.root, "rev-parse", "HEAD"), self.snapshot()), (head, before))

    def test_check_drift_in_a_named_folder_with_only_unchanged_copies_reports_none(self):
        (self.imports / "sample").rename(self.base / "moved")
        (self.imports / "nested").rename(self.base / "moved-nested")
        code, out, err = self.invoke("--check-drift", str(self.imports))
        head = self.git(self.root, "rev-parse", "HEAD")
        self.assertEqual((code, out), (0, f"1 copies checked against {head[:12]}; 0 drifted\n"), err)


class SyncSourceTests(SyncFixture, unittest.TestCase):
    def test_update_preserves_ignored_files_colliding_with_incoming_paths(self):
        path = "custom/INDEX.md"
        self.write(self.root / path, "Machine-local index\n")
        self.write(self.origin / path, "Incoming tracked file\n")
        self.git(self.origin, "add", "--force", "--", path)
        self.git(self.origin, "commit", "-m", "Add colliding path")
        head = self.git(self.root, "rev-parse", "HEAD")
        code, out, err = self.invoke()
        self.assertEqual((self.root / path).read_text(), "Machine-local index\n")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(code, 2, out + err)
        self.assertIn("ERROR:", err)
        self.assertIn("missing block", out)
        self.assertIn("3 homes checked", out)

    def test_feature_branch_and_detached_head_are_not_pulled(self):
        self.git(self.root, "checkout", "-b", "work")
        self.assertIn("not main", self.invoke()[1])
        self.git(self.root, "checkout", "--detach")
        self.assertIn("detached HEAD", self.invoke()[1])

    def test_git_failure_reaches_caller(self):
        self.git(self.root, "remote", "set-url", "origin", str(self.base / "absent"))
        code, out, err = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("ERROR:", err)
        self.assertIn("missing block", out)
        self.assertIn("3 homes checked", out)
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_hidden_untracked_files_prevent_pull(self):
        self.git(self.root, "config", "status.showUntrackedFiles", "no")
        self.write(self.root / "hidden-untracked", "fixture")
        with mock.patch.object(sync, "git", wraps=sync.git) as calls:
            code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn("dirty", out)
        self.assertFalse(any(call.args[1] in ("pull", "merge") for call in calls.call_args_list))

    def test_rechecks_cleanliness_after_fetch(self):
        self.changed_during_fetch("dirty")

    def test_rechecks_branch_after_fetch(self):
        self.changed_during_fetch("branch")

    def test_rechecks_revision_after_fetch(self):
        self.changed_during_fetch("revision")

    def test_rechecks_before_pull(self):
        self.write(self.origin / "remote", "fixture")
        self.commit(self.origin, ["remote"])
        real_git = sync.git

        def git(root, *args):
            result = real_git(root, *args)
            if "rev-list" in args:
                self.write(self.root / "concurrent-untracked", "fixture")
            return result

        with mock.patch.object(sync, "git", side_effect=git) as calls:
            code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertFalse(any(call.args[1] in ("pull", "merge") for call in calls.call_args_list))

    def test_source_status_errors_preserve_installed_links(self):
        self.install_fixture()
        real_stat = Path.stat
        real_is_dir, real_is_file = Path.is_dir, Path.is_file
        for denied in (self.root / "skills/sample", self.root / "skills/sample/SKILL.md"):
            with self.subTest(denied=denied):
                def stat(path, *args, **kwargs):
                    if path == denied:
                        raise PermissionError("source status unavailable")
                    return real_stat(path, *args, **kwargs)

                # Model Python 3.14's error-suppressing predicates on older Python too.
                def predicate(method):
                    return lambda path: False if path == denied else method(path)

                with mock.patch.object(Path, "stat", autospec=True, side_effect=stat), \
                        mock.patch.object(Path, "is_dir", autospec=True,
                                          side_effect=predicate(real_is_dir)), \
                        mock.patch.object(Path, "is_file", autospec=True,
                                          side_effect=predicate(real_is_file)):
                    code, _, err = self.invoke()
                self.assertEqual(code, 2, err)
                self.assertIn("source status unavailable", err)
                self.assertTrue((self.claude / "skills/sample").is_symlink())

    def test_report_disables_optional_git_locks(self):
        real_run = subprocess.run

        def run(command, **kwargs):
            if command[0] == "git":
                self.assertTrue("--no-optional-locks" in command or
                                kwargs.get("env", {}).get("GIT_OPTIONAL_LOCKS") == "0")
            return real_run(command, **kwargs)

        with mock.patch.object(subprocess, "run", side_effect=run):
            sync.update(self.root)

    def test_dirty_checkout_is_reported_and_never_pulled(self):
        self.write(self.root / "untracked", "dirty\n")
        with mock.patch.object(sync, "git", wraps=sync.git) as calls:
            code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn("dirty", out)
        self.assertFalse(any(call.args[1] in ("pull", "merge") for call in calls.call_args_list))
        self.assertIn("3 homes checked", out)

    def test_diverged_and_ahead_checkouts_are_reported_and_never_pulled(self):
        self.write(self.root / "local", "local\n")
        self.commit(self.root, ["local"])
        self.assertIn("ahead", self.invoke()[1])
        self.write(self.origin / "remote", "remote\n")
        self.commit(self.origin, ["remote"])
        with mock.patch.object(sync, "git", wraps=sync.git) as calls:
            code, out, err = self.invoke()
        self.assertEqual(code, 1, err)
        self.assertIn("diverged", out)
        self.assertFalse(any(call.args[1] in ("pull", "merge") for call in calls.call_args_list))





def load_tests(loader, tests, pattern):
    SyncTests.setUpClass()
    return tests


if __name__ == "__main__":
    unittest.main()
