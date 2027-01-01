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


class SyncHookTests(SyncFixture, unittest.TestCase):
    @NEEDS_TOML
    def test_missing_session_hooks_are_reported_for_claude_codex_and_kimi(self):
        self.install_fixture()
        before = [self.claude / "settings.json", self.codex / "hooks.json", self.kimi / "config.toml"]
        for path in before:
            path.unlink()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        for path in before:
            self.assertIn(f"REPORT: missing session context hook: {path}", out)
            self.assertFalse(path.exists())

    @NEEDS_TOML
    def test_kimi_config_without_our_hooks_is_a_missing_hook_and_stays_unchanged(self):
        self.install_fixture()
        path = self.kimi / "config.toml"
        original = ('[[hooks]]\nevent = "UserPromptSubmit"\n'
                    'command = "python3 /elsewhere/house-rules-context.py prompt"\n')
        self.write(path, original)
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: missing session context hook: {path}", out)
        self.assertEqual(path.read_text(), original)

    @NEEDS_TOML
    def test_stale_kimi_hooks_are_reported_without_writes(self):
        path = self.kimi / "config.toml"
        prompt = context.kimi_toml(sys.executable, self.root)
        cases = {
            "matcher added": prompt.replace("timeout", 'matcher = "x"\ntimeout'),
            "other event": prompt.replace("UserPromptSubmit", "SessionStart"),
            "interpreter missing": context.kimi_toml(str(self.base / "no-python"), self.root),
            "relative interpreter": context.kimi_toml("python3", self.root),
            "non-Python program": context.kimi_toml("/usr/bin/true", self.root),
            "registered twice": prompt + "\n" + prompt,
            "second table with another mode": prompt + "\n" + prompt.replace("UserPromptSubmit", "PreCompact")
                                                                   .replace("kimi prompt", "kimi compact"),
        }
        for name, hooks in cases.items():
            with self.subTest(name=name):
                self.install_fixture()
                self.write(path, hooks)
                code, out, err = self.invoke()
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"REPORT: stale session context hook: {path}", out)
                self.assertEqual(path.read_text(), hooks)

    @NEEDS_TOML
    def test_unreadable_kimi_config_is_reported_and_other_homes_are_still_checked(self):
        self.install_fixture()
        path = self.kimi / "config.toml"
        self.write(path, "[[hooks]\nbroken")
        (self.claude / "settings.json").unlink()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, rf"REPORT: unreadable Kimi config, session context hook not checked: {re.escape(str(path))}: ")
        self.assertIn(f"REPORT: missing session context hook: {self.claude / 'settings.json'}", out)

    def test_kimi_check_without_a_toml_reader_is_a_visible_finding(self):
        self.install_fixture()
        with mock.patch.object(sync, "tomllib", None), \
                mock.patch.dict(sync.KIMI_HOOK_FILES, {"KIMI_CODE_HOME": "config.toml"}):
            code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: Kimi session context hook not checked: Python {sys.version_info[0]}."
                      f"{sys.version_info[1]} has no TOML reader; run sync with Python 3.11 or later: "
                      f"{self.kimi / 'config.toml'}", out)

    def test_other_hooks_without_ours_are_a_missing_hook_and_stay_unchanged(self):
        self.install_fixture()
        path = self.claude / "settings.json"
        original = json.dumps({"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": "python3 /elsewhere/house-rules-context.py session 1"}]}]}})
        self.write(path, original)
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"missing session context hook: {path}", out)
        self.assertEqual(path.read_text(), original)

    def test_stale_session_hooks_are_reported_without_writes(self):
        script = str(self.root / "scripts/session_context.py")
        fewer = context.hooks("claude", sys.executable, self.root)
        fewer["hooks"].pop()
        moved = {"matcher": "startup", **context.hooks("claude", sys.executable, self.root)}
        cases = {
            "fewer parts than slots": (self.claude / "settings.json", "claude", {"entry": fewer}),
            "matcher added": (self.claude / "settings.json", "claude", {"entry": moved}),
            "interpreter missing": (self.codex / "hooks.json", "codex", {"python": str(self.base / "missing/python3")}),
            "relative interpreter": (self.codex / "hooks.json", "codex", {"python": "python3"}),
            "registered twice": (self.codex / "hooks.json", "codex", {
                "extra": [context.hooks("codex", sys.executable, self.root)]}),
        }
        for name, (path, product, change) in cases.items():
            with self.subTest(name=name):
                self.install_fixture()
                if "entry" in change:
                    self.write(path, json.dumps({"hooks": {"SessionStart": [change["entry"]]}}))
                else:
                    self.register_hook(path, product, change.get("python", sys.executable),
                                       extra=change.get("extra", ()))
                original = path.read_text()
                code, out, err = self.invoke()
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"REPORT: stale session context hook: {path}", out)
                self.assertEqual(path.read_text(), original)
                self.assertIn(script, original)

    def test_hook_for_a_previous_root_is_stale(self):
        previous = self.base / "old root"
        self.receipt({"source_root": str(self.root), "previous_roots": [str(previous)]})
        self.install_fixture()
        path = self.claude / "settings.json"
        self.register_hook(path, "claude", root=previous)
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"stale session context hook: {path}", out)

    def test_rules_longer_than_the_registered_slots_are_reported(self):
        self.install_fixture()
        path = self.root / "scripts/session_context.py"
        path.write_text(path.read_text().replace("SLOTS = 12 ", "SLOTS = 1 ").replace("CAP = 10_000", "CAP = 1_500"))
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"REPORT: session context needs [2-9] parts; the hook registers 1\n")

    def test_section_too_long_for_one_part_is_reported(self):
        self.install_fixture()
        self.write(self.root / "rules/core.md", "# core rules\n\n## Long\n\n" + "word " * 3000 + "\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn('REPORT: session context section too long for one part: rules/core.md, heading "Long"', out)

    def test_unparsable_unrelated_hook_commands_do_not_stop_the_report(self):
        self.install_fixture()
        path = self.claude / "settings.json"
        mention = f"/usr/bin/test -f {shlex.quote(str(self.root / 'scripts/session_context.py'))}"
        broken = [{"hooks": 1}, {"hooks": None}, {"type": "command"},
                  {"hooks": [{"type": "command", "command": []}, {"type": "command", "command": "echo 'open"},
                             "not a handler", {"type": "command"}, {"type": "command", "command": mention}]},
                  "not an entry"]
        self.register_hook(path, "claude", extra=broken)
        code, out, err = self.invoke()
        self.assertEqual(code, 0, out + err)
        self.assertIn("3 homes checked; 0 findings", out)

    def test_registered_command_prints_part_one_from_the_installed_root(self):
        self.install_fixture()
        handler = json.loads((self.claude / "settings.json").read_text())["hooks"]["SessionStart"][1]["hooks"][0]
        result = subprocess.run(handler["command"], shell=True, cwd=self.base, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, check=True, timeout=handler["timeout"])
        self.assertEqual(result.stderr, "")
        self.assertRegex(result.stdout, r"^===== House Rules part 1 of 1 \(revision [0-9a-f]{12}, text [0-9a-f]{12}\); "
                                        r"starts at INDEX\.md, heading \"Index\" =====\n")
        self.assertIn("===== House Rules file rules/core.md =====\n# core rules", result.stdout)
        self.assertIn(f"HOUSE RULES HOOK ERROR: this computer's local index {self.root / 'custom/INDEX.md'} "
                      "is missing", result.stdout)

    @NEEDS_TOML
    def test_registered_kimi_command_prints_the_rules_once_per_session(self):
        self.install_fixture()
        hooks = sync.tomllib.loads((self.kimi / "config.toml").read_text())["hooks"]
        prompt = next(hook for hook in hooks if hook["event"] == "UserPromptSubmit")

        def run(session):
            data = {"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": str(self.base)}
            return subprocess.run(prompt["command"], shell=True, cwd=self.base, stdin=None, input=json.dumps(data),
                                  env={**os.environ, "KIMI_CODE_HOME": str(self.kimi)},
                                  capture_output=True, text=True, check=True, timeout=prompt["timeout"])

        first = run("session_fixture")
        self.assertEqual(first.stderr, "")
        self.assertRegex(first.stdout, r"^===== House Rules part 1 of 1 \(revision [0-9a-f]{12}, text [0-9a-f]{12}\); ")
        self.assertIn("===== House Rules file rules/core.md =====\n# core rules", first.stdout)
        self.assertEqual(run("session_fixture").stdout, "")
        self.assertEqual(run("session_other").stdout, first.stdout)


class InstallHookTests(SyncFixture, unittest.TestCase):
    """sync.py --install-hooks writes only hook files: back up, drop old House Rules entries, add the current one."""

    def setUp(self):
        super().setUp()
        self.install_fixture()
        self.settings, self.codex_hooks = self.claude / "settings.json", self.codex / "hooks.json"
        self.legacy = str(self.root / "custom/hooks/old-context.py")
        self.unrelated = {"type": "command", "command": "/bin/echo unrelated"}

    def read(self, path):
        return json.loads(path.read_text())

    def backups(self, path):
        return sorted(path.parent.glob(path.name + ".house-rules-backup-*"))

    def test_registers_the_hook_beside_other_settings_and_backs_up_the_file(self):
        original = json.dumps({"model": "fixture", "hooks": {"SessionStart": [{"hooks": [self.unrelated]}],
                                                              "Stop": [{"hooks": [self.unrelated]}]}})
        self.write(self.settings, original)
        self.codex_hooks.unlink()
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"REGISTERED: House Rules hooks in {self.settings}", out)
        self.assertIn("3 homes checked; 0 findings", out)
        settings = self.read(self.settings)
        self.assertEqual(settings["model"], "fixture")
        self.assertEqual(settings["hooks"]["Stop"], [{"hooks": [self.unrelated]}])
        self.assertEqual(settings["hooks"]["SessionStart"],
                         [{"hooks": [self.unrelated]}, context.hooks("claude", sys.executable, self.root)])
        self.assertEqual(settings["hooks"]["PreToolUse"], [context.build_hook("claude", sys.executable, self.root)])
        self.assertEqual([path.read_text() for path in self.backups(self.settings)], [original])
        self.assertEqual(self.read(self.codex_hooks)["hooks"], {
            "SessionStart": [context.hooks("codex", sys.executable, self.root)],
            "PreToolUse": [context.build_hook("codex", sys.executable, self.root)]})
        # Codex skips every new handler until the operator trusts it; Claude Code needs no trust.
        trust = [line.split(": ")[-1] for line in out.splitlines() if line.startswith("TRUST:")]
        self.assertEqual(trust, [f"{self.codex_hooks.resolve()}:{key}" for key in (
            "session_start:0:0", "session_start:0:1", "pre_tool_use:0:0")])
        self.assertEqual(self.backups(self.codex_hooks), [])
        self.assertFalse((self.kimi / "settings.json").exists() or (self.kimi / "hooks.json").exists())

    def test_hooks_through_the_house_rules_command_replace_the_interpreter_form(self):
        command = self.base / "bin" / "house-rules"
        self.write(command, "#!/bin/sh\n")
        command.chmod(0o755)
        self.write(self.settings, json.dumps({"hooks": {"SessionStart": [
            {"hooks": [self.unrelated]}, context.hooks("claude", sys.executable, self.root)]}}))
        code, out, err = self.invoke("--install-hooks", "--command", str(command))
        self.assertEqual(code, 0, out + err)
        for path, product in ((self.settings, "claude"), (self.codex_hooks, "codex")):
            entry = context.hooks(product, house_rules=str(command))
            self.assertTrue(all(handler["command"].startswith(f"{command} exec --hook scripts/session_context.py ")
                                for handler in entry["hooks"]))
            entries = self.read(path)["hooks"]["SessionStart"]
            self.assertEqual(entries[-1], entry)
            self.assertFalse([handler for other in entries[:-1] for handler in other["hooks"]
                              if "session_context.py" in handler["command"]])
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"][0], {"hooks": [self.unrelated]})
        code, out, err = self.invoke()
        self.assertEqual(code, 0, out + err)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"],
                         [{"hooks": [self.unrelated]}, context.hooks("claude", sys.executable, self.root)])
        self.invoke("--install-hooks", "--command", str(command))
        command.chmod(0o644)  # a command that cannot run delivers no rules
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: stale session context hook: {self.settings}", out)
        command.unlink()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: stale session context hook: {self.settings}", out)

    def test_replaces_older_versions_and_hooks_a_receipt_lists_as_replaced(self):
        legacy = [{"type": "command", "command": f"{sys.executable} -I {shlex.quote(self.legacy)} session {n}"}
                  for n in (1, 2)]
        self.receipt({"source_root": str(self.root), "previous_roots": [str(self.base / "old root")],
                      "replaced_hooks": [handler["command"] for handler in legacy]})
        fewer = context.hooks("claude", sys.executable, self.root)
        fewer["hooks"].pop()
        self.write(self.settings, json.dumps({"hooks": {"SessionStart": [
            fewer, context.hooks("claude", "/usr/bin/python3", self.base / "old root"),
            {"matcher": "*", "hooks": [*legacy, self.unrelated]}, {"hooks": legacy}]}}))
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: replaced House Rules hook still registered: {self.settings}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"], [
            {"matcher": "*", "hooks": [self.unrelated]}, context.hooks("claude", sys.executable, self.root)])

    def test_a_registration_without_the_approved_handler_is_replaced_whole(self):
        for path, product in ((self.settings, "claude"), (self.codex_hooks, "codex")):
            older = context.hooks(product, sys.executable, self.root)
            older["hooks"] = [handler for handler in older["hooks"] if " approved" not in handler["command"]]
            self.write(path, json.dumps({"hooks": {"SessionStart": [older]}}))
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        for path, product in ((self.settings, "claude"), (self.codex_hooks, "codex")):
            self.assertEqual(self.read(path)["hooks"]["SessionStart"], [context.hooks(product, sys.executable, self.root)])

    def test_unrelated_entries_with_empty_handler_lists_are_kept(self):
        empty = [{"matcher": "startup", "hooks": []}, {"hooks": []}]
        self.write(self.settings, json.dumps({"hooks": {"SessionStart": empty}}))
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"],
                         [*empty, context.hooks("claude", sys.executable, self.root)])

    def test_listed_commands_that_the_current_entry_reuses_stay_current(self):
        current = context.hooks("claude", sys.executable, self.root)
        self.receipt({"source_root": str(self.root),
                      "replaced_hooks": [handler["command"] for handler in current["hooks"][:3]]})
        older = {"hooks": current["hooks"][:-1]}
        self.write(self.settings, json.dumps({"hooks": {"SessionStart": [older]}}))
        for _ in range(2):
            code, out, err = self.invoke("--install-hooks")
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("replaced House Rules hook", out)
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"], [current])

    def test_an_update_that_changes_the_hook_generator_installs_the_updated_entry(self):
        path = self.origin / "scripts/session_context.py"
        path.write_text(path.read_text().replace("SLOTS = 12 ", "SLOTS = 13 "))
        self.commit(self.origin, ["scripts/session_context.py"])
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.claude_parts(), 13)

    def test_the_selected_checkouts_current_generator_is_used_despite_cached_bytecode(self):
        path = self.root / "scripts/session_context.py"
        spec = importlib.util.spec_from_file_location("fixture_generator", path)
        spec.loader.exec_module(importlib.util.module_from_spec(spec))  # writes timestamp bytecode
        times = path.stat()
        path.write_text(path.read_text().replace("SLOTS = 12 ", "SLOTS = 13 "))  # same size
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(self.claude_parts(), 13, out + err)

    def claude_parts(self):
        handlers = self.read(self.settings)["hooks"]["SessionStart"][-1]["hooks"]
        return sum(handler["command"].split()[-2] == "claude" for handler in handlers)

    def test_the_default_root_keeps_the_link_it_was_run_through(self):
        shutil.copyfile(SCRIPT, self.root / "scripts/sync.py")
        alias = self.base / "stable root"
        alias.symlink_to(self.root, target_is_directory=True)
        run = [sys.executable, "-B", str(alias / "scripts/sync.py")]
        environment = {**os.environ, "HOME": str(self.home)}
        installed = subprocess.run([*run, "--install-hooks"], env=environment, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True)
        self.assertIn(f"REGISTERED: House Rules hooks in {self.claude.resolve() / 'settings.json'}",
                      installed.stdout, installed.stdout + installed.stderr)
        command = self.read(self.settings)["hooks"]["SessionStart"][-1]["hooks"][0]["command"]
        self.assertEqual(shlex.split(command)[2], str(alias / "scripts/session_context.py"))
        # Kimi is registered by hand (INSTALL-AGENTS.md §3 step 10), here for the same linked root.
        self.register_kimi_hook(root=alias)
        checked = subprocess.run(run, env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        # Without a TOML reader the Kimi hook is reported as not checked; no other hook may be reported.
        reported = [line for line in checked.stdout.splitlines() if "session context hook" in line and not (
            sync.tomllib is None and "Kimi session context hook not checked" in line)]
        self.assertEqual(reported, [], checked.stdout + checked.stderr)

    def test_a_home_link_swapped_after_the_check_cannot_redirect_writes(self):
        real = self.base / "claude real"
        real.mkdir()
        protected = self.codex / "skills/.system/claude"
        protected.mkdir(parents=True)
        self.write(protected / "settings.json", "{}")
        link = self.base / "claude link"
        link.symlink_to(real, target_is_directory=True)
        real_open = os.open

        def swap(path, flags, *args, **kwargs):  # folders are open and checked; relink before the write
            handle = real_open(path, flags, *args, **kwargs)
            if str(path).startswith(".settings.json."):
                link.unlink()
                link.symlink_to(protected, target_is_directory=True)
            return handle

        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(link)}), \
                mock.patch.object(sync.os, "open", side_effect=swap):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(os.path.realpath(link), str(protected.resolve()), "the link was swapped")
        self.assertEqual(sorted(path.name for path in protected.iterdir()), ["settings.json"])
        self.assertEqual((protected / "settings.json").read_text(), "{}")
        self.assertEqual(self.read(real / "settings.json")["hooks"]["SessionStart"],
                         [context.hooks("claude", sys.executable, self.root)])

    def test_a_correct_installation_is_not_rewritten(self):
        before = self.settings.read_text()
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("REGISTERED", out)
        self.assertEqual(self.settings.read_text(), before)
        self.assertEqual(self.backups(self.settings), [])

    def test_a_symlinked_root_is_written_as_given_so_moves_of_its_target_keep_working(self):
        alias = self.base / "stable root"
        alias.symlink_to(self.root, target_is_directory=True)
        code, out, err = self.invoke("--install-hooks", root=alias)
        self.assertIn(f"REGISTERED: House Rules hooks in {self.settings}", out)
        commands = [handler["command"] for handler in self.read(self.settings)["hooks"]["SessionStart"][-1]["hooks"]]
        self.assertIn(shlex.quote(str(alias / "scripts/session_context.py")), commands[0])
        self.assertEqual(len(self.read(self.settings)["hooks"]["SessionStart"]), 2)

    def test_unreadable_hook_file_is_an_error_and_stays_unchanged(self):
        self.write(self.settings, "{not json")
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.settings.read_text(), "{not json")
        self.assertEqual(self.backups(self.settings), [])
        self.assertIn(str(self.settings), err)

    def test_files_written_before_a_later_failure_are_reported(self):
        self.settings.unlink()
        self.write(self.codex_hooks, "[]")
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"REGISTERED: House Rules hooks in {self.settings}", out)
        self.assertIn(f"hook file is not a JSON object: {self.codex_hooks}", err)
        self.assertEqual(self.codex_hooks.read_text(), "[]")

    def test_backups_are_owner_only_and_never_replace_an_earlier_backup(self):
        self.settings.chmod(0o644)
        with mock.patch.object(sync.time, "strftime", return_value="20260101T000000"):
            for model in ("first", "second"):
                settings = self.read(self.settings)
                settings["hooks"]["SessionStart"].pop()
                settings["model"] = model
                self.write(self.settings, json.dumps(settings))
                code, out, err = self.invoke("--install-hooks")
                self.assertEqual(code, 0, out + err)
        backups = self.backups(self.settings)
        self.assertEqual([self.read(path)["model"] for path in backups], ["first", "second"])
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in backups}, {0o600})
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o644)

    def test_only_the_printed_form_and_listed_commands_are_house_rules_owned(self):
        script = shlex.quote(str(self.root / "scripts/session_context.py"))
        listed = [f"/usr/bin/python3 -X utf8 {shlex.quote(self.legacy)} session 1", shlex.quote(self.legacy)]
        self.receipt({"source_root": str(self.root), "replaced_hooks": listed})
        kept = [f"/bin/echo -I {script} claude 1", f"/opt/bin/pygmentize -I {script} claude 1",
                f"/usr/bin/test -f {script}", f"/usr/bin/python3 -Icprint(1) {script}",
                f"/usr/bin/python3 -I {script} claude 1 --extra", f"/usr/bin/python3 -I {script}",
                f"/usr/bin/python3 -X utf8 {shlex.quote(self.legacy)} session 2"]
        removed = [*listed, f"/usr/bin/python3.14t -I {script} claude 3", f"/usr/bin/python -I {script} codex",
                   f"/usr/bin/python3 -I {script} approved", f"/usr/bin/python3 -I {script} approved codex"]
        self.write(self.settings, json.dumps({"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": command} for command in kept + removed]}]}}))
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["SessionStart"], [
            {"hooks": [{"type": "command", "command": command} for command in kept]},
            context.hooks("claude", sys.executable, self.root)])

    def test_no_hook_file_is_written_when_one_destination_is_protected(self):
        protected = self.codex / "skills/.system/claude"
        protected.mkdir(parents=True)
        self.write(protected / "settings.json", "{}")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(protected)}):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("protected Codex .system content", err)
        self.assertEqual((protected / "settings.json").read_text(), "{}")
        self.assertNotIn("REGISTERED", out)

    def test_a_symlinked_hook_file_in_a_protected_folder_is_not_replaced(self):
        protected = self.codex / "skills/.system/claude"
        protected.mkdir(parents=True)
        outside = self.base / "outside-settings.json"
        self.write(outside, "{}")
        (protected / "settings.json").symlink_to(outside)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(protected)}):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("protected Codex .system content", err)
        self.assertTrue((protected / "settings.json").is_symlink())
        self.assertEqual(sorted(path.name for path in protected.iterdir()), ["settings.json"])

    def test_a_backup_that_cannot_be_written_is_removed_and_the_file_kept(self):
        settings = self.read(self.settings)
        settings["hooks"]["SessionStart"].pop()
        self.write(self.settings, json.dumps(settings))
        before = self.settings.read_text()
        real = os.fdopen

        def failing(handle, mode="r", *args, **kwargs):
            stream = real(handle, mode, *args, **kwargs)
            if mode == "wb":
                stream.write = mock.Mock(side_effect=OSError("fixture disk full"))
            return stream

        with mock.patch.object(sync.os, "fdopen", side_effect=failing):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("fixture disk full", err)
        self.assertEqual(self.backups(self.settings), [])
        self.assertEqual(self.settings.read_text(), before)

    def test_an_installer_interpreter_with_any_name_recognizes_its_own_entry(self):
        python = self.base / "bin/interpreter"
        python.parent.mkdir()
        python.symlink_to(sys.executable)
        with mock.patch.object(sync.sys, "executable", str(python)):
            for _ in range(2):
                code, out, err = self.invoke("--install-hooks")
                self.assertEqual(code, 0, out + err)
        entries = self.read(self.settings)["hooks"]["SessionStart"]
        self.assertEqual(entries[1:], [context.hooks("claude", str(python), self.root)])

    def test_a_file_changed_by_another_writer_during_installation_is_not_overwritten(self):
        self.write(self.settings, json.dumps({"model": "before"}))
        real_chmod = os.chmod

        def concurrent(path, mode, *args, **kwargs):  # the staged file is ready; another writer saves now
            self.write(self.settings, json.dumps({"model": "other writer"}))
            return real_chmod(path, mode, *args, **kwargs)

        with mock.patch.object(sync.os, "chmod", side_effect=concurrent):
            code, out, err = self.invoke("--install-hooks")
        settings = self.claude.resolve() / "settings.json"
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"hook file changed during installation; not written: {settings}", err)
        self.assertEqual(self.read(self.settings), {"model": "other writer"})
        self.assertEqual(sorted(p.name for p in self.claude.iterdir() if p.name.startswith(".settings.json.")), [])
        backups = self.backups(self.settings)
        self.assertEqual(len(backups), 1)
        self.assertIn(f"BACKUP: {self.claude.resolve() / backups[0].name} (copy of {settings})", out)

    def test_a_current_entry_followed_by_other_entries_is_not_rewritten(self):
        settings = self.read(self.settings)
        settings["hooks"]["SessionStart"].append({"hooks": [self.unrelated]})
        self.write(self.settings, json.dumps(settings))
        before = self.settings.read_text()
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.settings.read_text(), before)
        self.assertEqual(self.backups(self.settings), [])

    def test_a_failed_cleanup_reports_the_write_failure_too(self):
        settings = self.read(self.settings)
        settings["hooks"]["SessionStart"].pop()
        self.write(self.settings, json.dumps(settings))
        real_fdopen = os.fdopen

        def failing(handle, mode="r", *args, **kwargs):
            stream = real_fdopen(handle, mode, *args, **kwargs)
            if mode == "wb":
                stream.write = mock.Mock(side_effect=OSError("fixture disk full"))
            return stream

        with mock.patch.object(sync.os, "fdopen", side_effect=failing), \
                mock.patch.object(sync.os, "unlink", side_effect=OSError("fixture unlink denied")):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("fixture disk full", err)
        self.assertIn("could not be removed either: fixture unlink denied", err)

    def test_a_missing_generator_in_the_selected_checkout_writes_nothing(self):
        (self.root / "scripts/session_context.py").unlink()
        before = self.settings.read_text()
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"hook generator is missing: {self.root / 'scripts/session_context.py'}", err)
        self.assertEqual(self.settings.read_text(), before)
        self.assertIn(f"REPORT: session context hook runs a missing script: {self.settings}", out)

    def test_a_failed_return_to_the_previous_directory_keeps_the_write_error(self):
        settings = self.read(self.settings)
        settings["hooks"]["SessionStart"].pop()
        self.write(self.settings, json.dumps(settings))
        real_fchdir, calls = os.fchdir, []
        self.addCleanup(os.chdir, os.getcwd())  # the fixture denies the return to it

        def fchdir(handle):
            calls.append(handle)
            if len(calls) == 2:  # the return after the failed write
                raise OSError("fixture return denied")
            return real_fchdir(handle)

        with mock.patch.object(sync.os, "fchdir", side_effect=fchdir), \
                mock.patch.object(sync.os, "replace", side_effect=OSError("fixture replace denied")):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("fixture replace denied; returning to the previous directory also failed: "
                      "fixture return denied", err)

    def test_a_failed_close_after_a_failed_resolve_keeps_the_resolve_error(self):
        real_close, real_resolve = os.close, Path.resolve
        home = self.claude

        def failing_close(handle):
            real_close(handle)
            raise OSError("fixture close denied")

        def resolve(path, *args, **kwargs):  # only the Claude home folder fails to resolve
            if path == home and kwargs.get("strict"):
                raise OSError("fixture resolve denied")
            return real_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", autospec=True, side_effect=resolve), \
                mock.patch.object(sync.os, "close", side_effect=failing_close):
            code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 2, out + err)
        self.assertIn("fixture resolve denied; closing hook folders also failed: fixture close denied", err)

    def test_default_run_still_writes_no_hook_file(self):
        self.settings.unlink()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertFalse(self.settings.exists())


class BuildHookTests(SyncFixture, unittest.TestCase):
    """The PreToolUse build-command hook sync.py installs beside SessionStart."""

    def setUp(self):
        super().setUp()
        self.install_fixture()
        self.settings, self.codex_hooks = self.claude / "settings.json", self.codex / "hooks.json"

    def read(self, path):
        return json.loads(path.read_text())

    def test_a_missing_or_stale_build_hook_is_reported_and_installation_repairs_it(self):
        self.receipt({"source_root": str(self.root), "previous_roots": [str(self.base / "old root")]})
        settings = self.read(self.settings)
        settings["hooks"]["PreToolUse"] = [context.build_hook("claude", sys.executable, self.base / "old root")]
        self.write(self.settings, json.dumps(settings))
        codex = self.read(self.codex_hooks)
        del codex["hooks"]["PreToolUse"]
        self.write(self.codex_hooks, json.dumps(codex))
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: stale build-command hook: {self.settings}", out)
        self.assertIn(f"REPORT: missing build-command hook: {self.codex_hooks}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["PreToolUse"],
                         [context.build_hook("claude", sys.executable, self.root)])
        self.assertEqual(self.read(self.codex_hooks)["hooks"]["PreToolUse"],
                         [context.build_hook("codex", sys.executable, self.root)])
        self.assertIn(f"TRUST: Codex runs this hook only after the operator trusts it in /hooks: "
                      f"{self.codex_hooks.resolve()}:pre_tool_use:0:0", out)
        self.assertEqual(self.invoke()[0], 0)

    def test_the_off_switch_removes_the_build_hook_and_verification_expects_it_absent(self):
        self.write(self.root / "custom/sync.env", "BUILD_HOOK=off\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        for path in (self.settings, self.codex_hooks):
            self.assertIn(f"REPORT: turned-off build-command hook still registered: {path}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        for path in (self.settings, self.codex_hooks):
            hooks = self.read(path)["hooks"]
            self.assertNotIn("PreToolUse", hooks)
            self.assertEqual(len(hooks["SessionStart"]), 2)  # the session-context entry stays
        self.assertEqual(self.invoke()[0], 0)
        self.write(self.root / "custom/sync.env", "BUILD_HOOK=on\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: missing build-command hook: {self.codex_hooks}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{self.codex_hooks.resolve()}:pre_tool_use:0:0", out)

    def test_a_receipt_listed_pre_tool_use_hook_is_reported_and_removed_even_when_the_hook_is_off(self):
        old = "/usr/bin/env python3 /opt/hand-made/build-guard.py"
        self.receipt({"source_root": str(self.root), "replaced_hooks": [old]})
        unrelated = {"type": "command", "command": "/bin/echo unrelated"}
        settings = self.read(self.settings)
        settings["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": old},
                                                                            unrelated]})
        self.write(self.settings, json.dumps(settings))
        self.write(self.root / "custom/sync.env", "BUILD_HOOK=off\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: replaced House Rules hook still registered in PreToolUse: {self.settings}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["PreToolUse"], [{"matcher": "Bash", "hooks": [unrelated]}])
        self.assertEqual(self.invoke()[0], 0)

    def test_the_log_setting_installs_and_verifies_a_hook_with_that_log(self):
        log = self.base / "logs/build hook.jsonl"
        self.write(self.root / "custom/sync.env", f"BUILD_HOOK_LOG='{log}'\n")
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: stale build-command hook: {self.settings}", out)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        entry = self.read(self.settings)["hooks"]["PreToolUse"]
        self.assertEqual(entry, [context.build_hook("claude", sys.executable, self.root, log=log)])
        self.assertEqual(shlex.split(entry[0]["hooks"][0]["command"])[3:], ["claude", "--log", str(log)])
        self.assertEqual(self.invoke()[0], 0)

    def test_a_wrong_setting_is_an_error_and_writes_nothing(self):
        for line, message in (("BUILD_HOOK=disabled", "BUILD_HOOK must be on or off, not 'disabled'"),
                              ("BUILD_HOOK_LOG=logs/hook.jsonl", "BUILD_HOOK_LOG must be an absolute path")):
            with self.subTest(line=line):
                self.write(self.root / "custom/sync.env", line + "\n")
                before = self.settings.read_text()
                code, out, err = self.invoke("--install-hooks")
                self.assertEqual(code, 2, out + err)
                self.assertIn(message, err)
                self.assertEqual(self.settings.read_text(), before)

    def test_the_build_hook_through_the_house_rules_command_is_current(self):
        command = self.base / "bin" / "house-rules"
        self.write(command, "#!/bin/sh\n")
        command.chmod(0o755)
        code, out, err = self.invoke("--install-hooks", "--command", str(command))
        self.assertEqual(code, 0, out + err)
        hooks = self.read(self.settings)["hooks"]
        self.assertEqual(hooks["PreToolUse"], [context.build_hook("claude", house_rules=str(command))])
        self.assertEqual(hooks["PreToolUse"][0]["hooks"][0]["command"],
                         f"{command} exec --hook scripts/checks/build_hook.py claude")
        self.assertEqual(self.invoke()[0], 0)
        code, out, err = self.invoke("--install-hooks")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.settings)["hooks"]["PreToolUse"],
                         [context.build_hook("claude", sys.executable, self.root)])

    def test_a_build_hook_whose_script_is_missing_is_reported(self):
        (self.root / "scripts/checks/build_hook.py").unlink()
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"REPORT: build-command hook runs a missing script: {self.settings}", out)

    def test_the_installed_command_refuses_a_workspace_wide_test_for_both_harnesses(self):
        environment = {**os.environ, "XDG_STATE_HOME": str(self.base / "state")}
        for path in (self.settings, self.codex_hooks):
            command = self.read(path)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            for text, status in (("cargo test", 2), ("cargo test --release -p parser parse_header", 0)):
                with self.subTest(path=path, text=text):
                    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": text}})
                    result = subprocess.run(["/bin/sh", "-c", command], input=data, stdin=None, capture_output=True,
                                            text=True,
                                            env=environment)
                    self.assertEqual(result.returncode, status, result.stderr)
        records = [json.loads(line) for line in
                   (self.base / "state/house-rules/build-hook.jsonl").read_text().splitlines()]
        self.assertEqual([(record["harness"], record["decision"]) for record in records],
                         [("claude", "refused"), ("codex", "refused")])



class SessionContextTests(unittest.TestCase):
    """The hook's text, split into parts, on synthetic House Rules files without Git."""

    LABEL = re.compile(r'===== House Rules part (\d+) of (\d+) \(revision unknown, text ([0-9a-f]{12})\); '
                       r'starts at (\S+), heading "([^"]*)" =====\n')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="house-rules-context-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write("INDEX.md", "# Index\n\n## Always load\n\n- [core](rules/core.md)\n- [writing](rules/writing.md)\n"
                               "\n## Load when needed\n")
        sections = "".join(f"## Section {number}\n\n" + f"Rule {number} sentence with several words. " * 40 + "\n\n"
                           for number in range(30))
        self.write("rules/core.md", "# Core rules\n\n" + sections)
        self.write("rules/writing.md", "# Writing rules\n\n```markdown\n## Not a heading\n```\n\n" + sections)
        self.write("skills/operator-writing/SKILL.md", "# Operator writing\n\nWrite plainly.\n")
        self.write("ruleset.json", json.dumps({"version": 1, "context": [
            "rules/core.md", "rules/writing.md", "skills/operator-writing/SKILL.md"]}))
        self.write("custom/INDEX.md", "# Machine-local capability index\n\nLocal policy line.\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def rendered(self):
        context.capacity.cache_clear()  # a part's room depends on the tree's path, which each test sets
        with mock.patch.object(context, "root", return_value=self.root):
            rev, packed, _ = context.parts(self.root)
            return [context.render(number, rev, packed) for number in range(1, len(packed) + 1)]

    def bodies(self, outputs):
        """Each part's text, exactly, without its label, part 1 introduction and end line."""
        result = []
        for number, output in enumerate(outputs, 1):
            end = f"===== End of House Rules part {number} of {len(outputs)} ====="
            self.assertTrue(output.endswith(end), output[-200:])
            result.append(output[:-len(end)].split("\n", 2 if number == 1 else 1)[-1])
        return result

    def source(self):
        """The injected files, in order, each after its separator line."""
        return "".join(f"\n===== House Rules file {name} =====\n" + (self.root / name).read_text()
                       for name in ("INDEX.md", "rules/core.md", "rules/writing.md",
                                    "skills/operator-writing/SKILL.md", "custom/INDEX.md"))

    def test_parts_stay_under_the_cap_and_split_only_at_file_or_heading_boundaries(self):
        outputs = self.rendered()
        self.assertGreater(len(outputs), 2)
        for number, (output, body) in enumerate(zip(outputs, self.bodies(outputs)), 1):
            with self.subTest(part=number):
                self.assertLess(context.units(output), context.CAP)
                first = body.lstrip("\n").split("\n", 1)[0]
                self.assertRegex(first, r"^(===== House Rules file \S+ =====|#{1,6} \S)")
                self.assertNotRegex(first, "Not a heading")
        self.assertEqual("".join(self.bodies(outputs)), self.source())

    def test_blank_lines_at_a_part_boundary_are_kept(self):
        self.write("rules/core.md", "# Core rules\n\n" + "".join(
            f"## Section {number}\n\n" + "word " * 400 + "\n\n\n" for number in range(10)))
        outputs = self.rendered()
        self.assertGreater(len(outputs), 1)
        self.assertEqual("".join(self.bodies(outputs)), self.source())

    def test_every_part_names_its_number_count_file_and_starting_heading(self):
        outputs = self.rendered()
        for number, output in enumerate(outputs, 1):
            match = self.LABEL.match(output)
            self.assertIsNotNone(match, output[:200])
            self.assertEqual((int(match[1]), int(match[2])), (number, len(outputs)))
            body = self.bodies(outputs)[number - 1].lstrip("\n")
            heading = re.search(r"^#{1,6} (.*)$", body, re.M)[1]
            self.assertEqual(match[5], heading)
            self.assertIn(match[4], ("INDEX.md", "rules/core.md", "rules/writing.md"))
            self.assertEqual(match[3], self.LABEL.match(outputs[0])[3])
        self.assertIn("Read them in part-number order.", outputs[0])

    def test_custom_index_is_injected_last_and_its_absence_is_a_visible_error(self):
        outputs = self.rendered()
        self.assertIn("===== House Rules file custom/INDEX.md =====\n# Machine-local capability index\n\n"
                      "Local policy line.", outputs[-1])
        (self.root / "custom/INDEX.md").unlink()
        self.assertIn(f"HOUSE RULES HOOK ERROR: this computer's local index {self.root / 'custom/INDEX.md'} "
                      "is missing, so its local policies are not loaded.", self.rendered()[-1])

    def test_missing_rule_file_is_a_visible_error_line(self):
        (self.root / "rules/writing.md").unlink()
        text = "".join(self.rendered())
        self.assertIn(f"HOUSE RULES HOOK ERROR: {self.root / 'rules/writing.md'} is missing.", text)
        self.assertIn("# Operator writing", text)

    def test_a_long_checkout_path_keeps_a_nearly_full_section(self):
        place = tempfile.TemporaryDirectory(prefix="house-rules-long-")
        self.addCleanup(place.cleanup)
        tree = Path(place.name).joinpath(*(letter * 100 for letter in "defghij"))  # a 700-character checkout path
        files = {"INDEX.md": "# Index\n\n## Always load\n\n- [core](rules/core.md)\n",
                 "rules/core.md": "# Core rules\n\n## Big\n\n" + "w " * 4320 + "\n",
                 "ruleset.json": json.dumps({"version": 1, "context": ["rules/core.md"]}),
                 "custom/INDEX.md": "# Machine\n"}
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text, encoding="utf-8")
        (tree / "scripts").mkdir()
        for name in ("session_context.py", "house_rules.py"):
            shutil.copyfile(REPO / "scripts" / name, tree / "scripts" / name)
        environ = {k: v for k, v in os.environ.items() if not k.startswith("HOUSE_RULES_")}
        environ["XDG_CONFIG_HOME"] = str(Path(place.name) / "config")  # no configuration folder: the tree's own index
        proc = subprocess.run([sys.executable, "-I", str(tree / "scripts/session_context.py"), "codex"],
                              stdin=subprocess.DEVNULL, capture_output=True, env=environ)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn(context.ERROR, text)  # neither a cap error nor a section replaced by one
        self.assertIn("## Big\n\n" + "w " * 4320 + "\n", text)  # the whole section, in the part it starts
        self.assertIn(f"Read the files from {tree.resolve()} directly.", text)  # the introduction names the long path

    def test_a_wide_label_never_pushes_a_part_over_the_cap(self):
        place = tempfile.TemporaryDirectory(prefix="house-rules-wide-")
        self.addCleanup(place.cleanup)
        tree = Path(place.name)
        name = "rules/" + "n" * 100 + ".md"  # a label shows 100 characters of it
        heading = "\U0001F600" * 100  # 100 characters of two UTF-16 units each
        widest = "\U0001F600" * 100
        room = context.CAP - context.units(context.label(1000, 1000, "0" * 12, "0" * 12, widest, widest)) - \
            context.units(context.end_line(1000, 1000)) - 4  # a later part's room with every label field at its widest
        files = {"INDEX.md": "# Index\n\n## Always load\n\n- [core](rules/core.md)\n",
                 "rules/core.md": "# Core rules\n\n" + "Filler. " * 900 + "\n",
                 name: f"## {heading}\n\n" + "w " * ((room - 147) // 2) + "\n",  # fits an ASCII estimate only
                 "ruleset.json": json.dumps({"version": 1, "context": ["rules/core.md", name]}),
                 "custom/INDEX.md": "# Machine\n"}
        for path, text in files.items():
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_text(text, encoding="utf-8")
        (tree / "scripts").mkdir()
        for script in ("session_context.py", "house_rules.py"):
            shutil.copyfile(REPO / "scripts" / script, tree / "scripts" / script)
        environ = {k: v for k, v in os.environ.items() if not k.startswith("HOUSE_RULES_")}
        environ["XDG_CONFIG_HOME"] = str(tree / "config")
        proc = subprocess.run([sys.executable, "-I", str(tree / "scripts/session_context.py"), "codex"],
                              stdin=subprocess.DEVNULL, capture_output=True, env=environ)
        text = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("-character cap", text)  # the parts render; the rules are not replaced by one error
        self.assertIn("# Core rules", text)

    def test_both_packing_passes_use_one_reading_of_the_files(self):
        place = tempfile.TemporaryDirectory(prefix="house-rules-repack-")
        self.addCleanup(place.cleanup)
        tree = Path(place.name)
        sections = "".join(f"## Section {n}\n\n" + "Rule sentence with several words. " * 250 + "\n\n" for n in range(14))
        files = {"INDEX.md": "# Index\n\n## Always load\n\n- [core](rules/core.md)\n",
                 "rules/core.md": "# Core rules\n\n" + sections, "rules/writing.md": "# Writing rules\n\nWrite plainly.\n",
                 "ruleset.json": json.dumps({"version": 1, "context": ["rules/writing.md", "rules/core.md"]}),
                 "custom/INDEX.md": "# Machine\n"}
        for path, text in files.items():
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_text(text, encoding="utf-8")
        (tree / "scripts").mkdir()
        for script in ("session_context.py", "house_rules.py"):
            shutil.copyfile(REPO / "scripts" / script, tree / "scripts" / script)
        spec = importlib.util.spec_from_file_location("fixture_context", tree / "scripts/session_context.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)  # the hook as its own tree holds it, finding that tree itself
        real, writing = Path.read_text, (tree / "rules/writing.md").resolve()

        def read_once(path, *args, **kwargs):
            text = real(path, *args, **kwargs)
            if Path(path).resolve() == writing:
                writing.unlink()  # removed after its first reading, as an edit during the hook would
            return text
        failures = []
        environ = {k: v for k, v in os.environ.items() if not k.startswith("HOUSE_RULES_")}
        with mock.patch.dict(os.environ, dict(environ, XDG_CONFIG_HOME=str(tree / "config")), clear=True), \
                mock.patch.object(Path, "read_text", read_once):
            text = hook.every_part(failures)
        self.assertIn("are missing", text)  # more than the registered parts, so the second pass ran
        self.assertIn("# Writing rules", text)  # and packed what the first pass read
        self.assertNotIn("is missing", text)

    def test_a_linked_overflow_says_start_a_new_session(self):
        place = tempfile.TemporaryDirectory(prefix="house-rules-linked-")
        self.addCleanup(place.cleanup)
        tree, team = Path(place.name) / "house", Path(place.name) / "team"
        sections = "".join(f"## Section {n}\n\n" + "Rule sentence with several words. " * 250 + "\n\n" for n in range(14))
        files = {tree / "INDEX.md": "# Index\n", tree / "rules/core.md": "# Core rules\n\n" + sections,
                 tree / "custom/INDEX.md": "# Machine\n"}
        names = [f"rules/r{n:03}-{'x' * 40}.md" for n in range(200)]
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (tree / "scripts").mkdir()
        for script in ("session_context.py", "house_rules.py"):
            shutil.copyfile(REPO / "scripts" / script, tree / "scripts" / script)
        spec = importlib.util.spec_from_file_location("linked_context", tree / "scripts/session_context.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)

        def layer(name, path):
            return {"name": name, "url": f"file:///{name}", "ref": "main", "ref_kind": "branch", "revision": "a" * 40,
                    "source": "link", "fetched": None, "tree": str(path.resolve()),
                    "link": {"path": str(path), "head": "a" * 40, "dirty": True}}

        def record(count):
            return {"version": 1, "repository": str(Path(place.name)), "profiles": [], "warnings": [],
                    "configuration": {"origin": "working tree", "commit": None},
                    "layers": [layer("house-rules", tree), layer("team-rules", team)],
                    "context": [{"layer": "house-rules", "path": "rules/core.md"}] +
                               [{"layer": "team-rules", "path": name} for name in names[:count]]}
        count = max(n for n in range(200) if hook.too_large(record(n)) is None)  # the resolution at its full size
        for name in names[:count]:  # only the files the resolution lists
            (team / name).parent.mkdir(parents=True, exist_ok=True)
            (team / name).write_text("# r\n", encoding="utf-8")
        environ = {k: v for k, v in os.environ.items() if not k.startswith("HOUSE_RULES_")}
        with mock.patch.dict(os.environ, dict(environ, XDG_CONFIG_HOME=str(Path(place.name) / "config"),
                                              HOUSE_RULES_RESOLVED=json.dumps(record(count))), clear=True):
            text = hook.every_part()
        self.assertNotIn("-character cap", text)  # part 1 holds the full resolution, the warning and the notice
        self.assertIn("are missing; a linked layer cannot be reread: say so and start a new session", text)
        self.assertNotIn("read their files from", text)

    def test_section_longer_than_a_part_is_a_visible_error_and_never_split(self):
        self.write("rules/core.md", "# Core rules\n\n## Long section\n\n" + "word " * 3000 + "\n\n## Short\n\nKept.\n")
        _, packed, too_long = context.parts(self.root)
        self.assertEqual(too_long, [("rules/core.md", "Long section")])
        text = "".join(self.rendered())
        self.assertRegex(text, r'HOUSE RULES HOOK ERROR: the section "Long section" is \d+ characters, '
                               r'more than the \d+ one part holds, so it is not in this context\.')
        self.assertNotIn("word word", text)
        self.assertIn("## Short\n\nKept.", text)
        self.assertIn("===== House Rules file rules/core.md =====\n# Core rules", text)

    def test_more_parts_than_slots_is_reported_in_part_one_and_the_last_slot(self):
        rev, packed, _ = context.parts(self.root)
        slots = len(packed) - 1
        with mock.patch.object(context, "SLOTS", slots), mock.patch.object(context, "root", return_value=self.root):
            first, last = context.claude(1), context.claude(slots)
        message = rf"HOUSE RULES HOOK ERROR: the rules need (\d+) parts but the hook delivers only {slots}, "
        self.assertGreater(int(re.search(message, first).group(1)), slots)  # the notice's room can add a part
        self.assertRegex(last, message)
        for output in (first, last):
            self.assertLess(context.units(output), context.CAP)

    def test_codex_receives_every_part_in_order_as_one_context_value(self):
        with mock.patch.object(context, "root", return_value=self.root):
            output = json.loads(context.codex())["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertEqual(output["additionalContext"], "\n\n".join(self.rendered()))
        with mock.patch.object(context, "SLOTS", 1), mock.patch.object(context, "root", return_value=self.root):
            capped = json.loads(context.codex())["hookSpecificOutput"]["additionalContext"]
        self.assertIn("HOUSE RULES HOOK ERROR: the rules need", capped)
        self.assertNotIn("House Rules part 2 of", capped)

    def test_parts_read_after_a_change_name_another_text(self):
        before = self.rendered()
        self.write("custom/INDEX.md", "# Machine-local capability index\n\nChanged policy line.\n")
        after = self.rendered()
        self.assertNotEqual(self.LABEL.match(before[0])[3], self.LABEL.match(after[-1])[3])
        self.assertIn(f"Every part names text {self.LABEL.match(before[0])[3]}. A missing part,", before[0])

    def test_unreadable_rule_file_prints_a_visible_error_instead_of_nothing(self):
        (self.root / "rules/core.md").write_bytes(b"# Core rules\n\xff\xfe not UTF-8\n")
        out = io.StringIO()
        with mock.patch.object(context, "root", return_value=self.root), contextlib.redirect_stdout(out):
            context.main(["claude", "1"])
        self.assertRegex(out.getvalue(), r"^HOUSE RULES HOOK ERROR: 'utf-8' codec can't decode byte 0xff")

    def script(self):
        """The real hook script, copied into this synthetic checkout so it reads these files."""
        path = self.root / "scripts/session_context.py"
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(REPO / "scripts/session_context.py", path)
        return [sys.executable, "-I", str(path)]

    def kimi_env(self):
        return {**os.environ, "KIMI_CODE_HOME": str(self.root / "kimi-home")}

    def kimi(self, mode, data):
        """Run one Kimi hook through its command line, as Kimi runs it; return its output."""
        result = subprocess.run([*self.script(), "kimi", mode], cwd=self.root, env=self.kimi_env(),
                                stdin=None, input=data if isinstance(data, str) else json.dumps(data),
                                capture_output=True, text=True, timeout=30, check=True)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_kimi_prints_the_rules_on_the_first_prompt_of_each_session_only(self):
        codex = subprocess.run([*self.script(), "codex"], cwd=self.root, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, check=True).stdout
        rules = json.loads(codex)["hookSpecificOutput"]["additionalContext"] + "\n"
        prompt = {"hook_event_name": "UserPromptSubmit", "session_id": "session_a", "prompt": []}
        self.assertEqual(self.kimi("prompt", prompt), rules)
        self.assertEqual(self.kimi("prompt", prompt), "")
        self.assertEqual(self.kimi("prompt", {**prompt, "session_id": "session_b"}), rules)
        self.assertEqual(self.kimi("prompt", {**prompt, "is_steer": True}), "")
        self.assertEqual(self.kimi("prompt", {**prompt, "session_id": "session_b"}), "")

    def test_kimi_input_without_a_usable_session_id_prints_the_rules_with_an_error(self):
        for name, data in {"no session id": {"hook_event_name": "UserPromptSubmit"},
                           "path in session id": {"session_id": "../outside"},
                           "not JSON": "not json"}.items():
            with self.subTest(name=name):
                output = self.kimi("prompt", data)
                self.assertTrue(output.startswith("HOUSE RULES HOOK ERROR: Kimi gave no usable session id"), output)
                self.assertIn("===== House Rules file rules/core.md =====", output)
                self.assertFalse((self.root / "outside").exists())

    def test_kimi_retries_on_the_next_prompt_after_a_failed_read(self):
        prompt = {"session_id": "session_a"}
        original = (self.root / "rules/core.md").read_bytes()
        (self.root / "rules/core.md").write_bytes(b"# Core rules\n\xff not UTF-8\n")
        self.assertTrue(self.kimi("prompt", prompt).startswith("HOUSE RULES HOOK ERROR: 'utf-8' codec"))
        (self.root / "rules/core.md").write_bytes(original)
        self.assertIn("===== House Rules file rules/core.md =====", self.kimi("prompt", prompt))

    def test_kimi_missing_rule_file_or_index_is_retried_until_the_complete_rules_print(self):
        for number, name in enumerate(("rules/core.md", "INDEX.md")):
            with self.subTest(missing=name):
                prompt = {"session_id": f"session_{number}"}
                original = (self.root / name).read_text()
                (self.root / name).unlink()
                record = self.root / "kimi-home" / context.KIMI_STATE / prompt["session_id"]
                for _ in range(2):
                    # (a) The missing file is reported and no completed delivery is recorded.
                    # The script names paths under its resolved location.
                    self.assertIn(f"HOUSE RULES HOOK ERROR: {self.root.resolve() / name} is missing.",
                                  self.kimi("prompt", prompt))
                    self.assertFalse(record.exists())
                self.write(name, original)
                # (b) The same session's next prompt delivers every always-load file the printed index lists.
                delivered = self.kimi("prompt", prompt)
                printed = delivered.split("===== House Rules file INDEX.md =====\n", 1)[1].split("\n=====", 1)[0]
                listed = context.always_load(printed)
                self.assertTrue(listed, printed)
                for listed_name in listed:
                    self.assertIn(f"===== House Rules file {listed_name} =====\n", delivered)
                    self.assertIn((self.root / listed_name).read_text().split("\n", 1)[0], delivered)
                self.assertTrue(record.exists())
                self.assertEqual(self.kimi("prompt", prompt), "")

    @unittest.skipIf(os.geteuid() == 0, "root reads a folder without search permission")
    def test_kimi_unreadable_local_index_is_not_recorded_and_is_delivered_once_readable(self):
        prompt = {"session_id": "session_a"}
        folder = self.root / "custom"
        record = self.root / "kimi-home" / context.KIMI_STATE / "session_a"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        self.assertIn("HOUSE RULES HOOK ERROR: [Errno 13] Permission denied", self.kimi("prompt", prompt))
        self.assertFalse(record.exists())
        folder.chmod(0o755)
        self.assertIn("Local policy line.", self.kimi("prompt", prompt))
        self.assertTrue(record.exists())
        self.assertEqual(self.kimi("prompt", prompt), "")

    def test_kimi_missing_local_index_is_reported_once_per_session(self):
        prompt = {"session_id": "session_a"}
        (self.root / "custom/INDEX.md").unlink()
        self.assertIn(f"HOUSE RULES HOOK ERROR: this computer's local index {self.root.resolve() / 'custom/INDEX.md'} "
                      "is missing", self.kimi("prompt", prompt))
        self.assertEqual(self.kimi("prompt", prompt), "")

    def test_kimi_rules_quoting_the_error_prefix_still_print_once(self):
        prompt = {"session_id": "session_a"}
        self.write("custom/INDEX.md", "# Machine-local capability index\n\n```text\n"
                                      "HOUSE RULES HOOK ERROR: example of a hook error line\n```\n")
        self.assertIn("HOUSE RULES HOOK ERROR: example of a hook error line", self.kimi("prompt", prompt))
        self.assertEqual(self.kimi("prompt", prompt), "")

    def test_kimi_section_too_long_for_a_part_is_retried(self):
        prompt = {"session_id": "session_a"}
        self.write("rules/core.md", "# Core rules\n\n## Long section\n\n" + "word " * 3000 + "\n")
        for _ in range(2):
            self.assertIn('the section "Long section" is', self.kimi("prompt", prompt))

    def delivered_with_index_changing(self, first_read, later_reads):
        """Delivered text and failures while INDEX.md changes between filesystem checks."""
        index, changed = self.root / "INDEX.md", []
        real_read, real_is_file = Path.read_text, Path.is_file

        # The change lands right after the first read, or right after the index is first found missing.
        def read_text(path, *args, **kwargs):
            if path != index:
                return real_read(path, *args, **kwargs)
            text = later_reads if changed else first_read
            changed.append(True)
            return text

        def is_file(path):
            if path != index:
                return real_is_file(path)
            present = (later_reads if changed else first_read) is not None
            if not present:
                changed.append(True)
            return present

        with mock.patch.object(Path, "read_text", read_text), mock.patch.object(Path, "is_file", is_file):
            rev, packed, _ = context.parts(self.root)
        return "".join(context.render(number, rev, packed) for number in range(1, len(packed) + 1))

    def assert_complete_or_visibly_missing(self, text):
        """Either every always-load file the printed index lists is delivered, or the index is reported missing."""
        printed = text.split("===== House Rules file INDEX.md =====\n", 1)[1].split("\n=====", 1)[0]
        if printed.startswith("HOUSE RULES HOOK ERROR:"):
            self.assertIn(f"HOUSE RULES HOOK ERROR: {self.root / 'INDEX.md'} is missing.", printed)
            return
        listed = context.always_load(printed)
        self.assertTrue(listed, printed)
        for name in listed:
            self.assertIn(f"===== House Rules file {name} =====", text)

    def test_index_changing_while_read_never_prints_a_file_list_it_did_not_load(self):
        self.write("rules/extra.md", "# Extra rules\n")
        original = (self.root / "INDEX.md").read_text()
        updated = original.replace("- [writing](rules/writing.md)\n",
                                   "- [writing](rules/writing.md)\n- [extra](rules/extra.md)\n")
        self.assert_complete_or_visibly_missing(self.delivered_with_index_changing(original, updated))
        # Found missing first, restored later.
        self.assert_complete_or_visibly_missing(self.delivered_with_index_changing(None, updated))

    def test_kimi_hook_stopped_before_printing_leaves_the_next_prompt_to_print(self):
        # The reader of the hook's output is gone before the hook writes, so printing fails.
        hook = subprocess.Popen([*self.script(), "kimi", "prompt"], cwd=self.root, env=self.kimi_env(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        hook.stdout.close()
        _, error = hook.communicate(json.dumps({"session_id": "session_a"}).encode(), timeout=30)
        self.assertIn(b"BrokenPipeError", error)
        self.assertFalse((self.root / "kimi-home" / context.KIMI_STATE / "session_a").exists())
        self.assertIn("===== House Rules file rules/core.md =====", self.kimi("prompt", {"session_id": "session_a"}))

    def test_kimi_session_records_are_kept_however_old(self):
        prompt = {"session_id": "session_old"}
        self.kimi("prompt", prompt)
        record = self.root / "kimi-home" / context.KIMI_STATE / "session_old"
        stamp = record.stat().st_mtime - 400 * 24 * 3600
        os.utime(record, (stamp, stamp))
        self.kimi("prompt", {"session_id": "session_new"})
        self.assertTrue(record.exists())
        self.assertEqual(self.kimi("prompt", prompt), "")

    @NEEDS_TOML
    def test_printed_kimi_hooks_parse_as_toml_and_keep_unusual_paths_exact(self):
        base = Path('/opt/house "rules" \\ ünï \x7f')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            context.main(["hooks", "kimi", str(base)])
        hooks = sync.tomllib.loads(out.getvalue())["hooks"]
        self.assertEqual(hooks, context.hooks("kimi", sys.executable, base)["hooks"])
        self.assertEqual(len(hooks), 1)
        self.assertEqual(hooks[0]["event"], "UserPromptSubmit")
        self.assertEqual(shlex.split(hooks[0]["command"]),
                         [sys.executable, "-I", str(base / "scripts/session_context.py"), "kimi", "prompt"])
        self.assertEqual(hooks[0]["timeout"], context.TIMEOUT)

    def test_house_rules_itself_fits_the_registered_slots(self):
        rev, packed, too_long = context.parts(REPO)
        self.assertEqual(too_long, [])
        self.assertLessEqual(len(packed), context.SLOTS, "raise SLOTS: the rules outgrow the registered hooks")
        for number in range(1, len(packed) + 1):
            self.assertLess(context.units(context.render(number, rev, packed)), context.CAP)


class PointerTemplateTests(unittest.TestCase):
    EXPECTED_BLOCK = """<!-- house-rules:begin -->
# Shared operating foundation (House Rules)

At session start and after every context compaction or reset, read `<HOUSE_RULES_ROOT>/INDEX.md`.
It is the index for collaboration, verification, autonomy, and durable
execution rules. Load the rule files and Skills that its conditions select.
Repository-local rules supply project details and win over shared preferences; all work remains subject to the host's instruction hierarchy
and access controls.

Load only the House Rules Skills relevant to the task. Use
`<HOUSE_RULES_ROOT>/STRUCTURE.md` when deciding artifact paths and naming. Keep
model, permission, MCP, plugin, and hook configuration in the native tool
settings.

Then read `<HOUSE_RULES_ROOT>/custom/INDEX.md` when it exists. It is this
computer's local index: installed tools and the operator's local policies,
such as which model and tool run workers. Its policies apply to every session
on this computer; repository rules still win where they conflict.

Before sending any reply, check it against `<HOUSE_RULES_ROOT>/rules/writing.md`
and the operator-writing Skill.

## Roles

- Your prompt says it is a compiled House Rules pack or has compiled shared rules:
  that pack is your only rule source. Skip the rest of this block.
- Your prompt gives you a role: do that role only. Do not orchestrate.
- The operator talks to you directly: you are the orchestrator. Before you hand work to
  another agent or accept its result, read `<HOUSE_RULES_ROOT>/skills/agent-lanes/references/roles.md`.

Before you use a statement about the project, compare it with the code, whoever it comes
from. If it does not match, go by the code and say so.
<!-- house-rules:end -->"""

    def test_parent_folder_cleanup_preserves_house_rules_repository_pointer(self):
        installer = (REPO / 'INSTALL-AGENTS.md').read_text()
        cleanup = installer.split('5. Put ', 1)[1].split('6. Preserve ', 1)[0]
        self.assertIn('remove such a block instead of migrating it.', cleanup)
        self.assertIn('Preserve `<HOUSE_RULES_ROOT>/AGENTS.md`, the canonical repository '
                      'pointer,\n   even when the House Rules checkout is a parent folder.',
                      cleanup)

    def test_global_discovery_requires_neutral_directory_before_counting_headings(self):
        installer = (REPO / 'INSTALL-AGENTS.md').read_text()
        verification = installer.split('Runtime verification:\n', 1)[1].split(
            'Report filesystem and runtime verification separately.', 1)[0]
        setup, checks = verification.split('1. Prefer discovery views', 1)
        self.assertIn('Run global-installation discovery verification from a neutral '
                      'working directory\noutside any repository.', setup)
        self.assertIn('Check that neither it nor any parent folder contains\n'
                      'instruction files such as `AGENTS.md` or `CLAUDE.md`.', setup)
        self.assertIn('exactly one `Shared operating foundation (House Rules)` heading',
                      checks)

    def test_installed_pointer_keeps_old_wording_with_renamed_index(self):
        self.assertEqual(sync.template(REPO), self.EXPECTED_BLOCK.replace(
            '<HOUSE_RULES_ROOT>', str(REPO)))

    def test_block_and_worker_packs_share_one_source_check_rule(self):
        self.assertIn((REPO / 'prompts/util/source-check.md').read_text(), sync.template(REPO))

    def test_house_rules_pointer_keeps_portable_old_wording(self):
        self.assertEqual((REPO / 'AGENTS.md').read_text().strip(),
                         self.EXPECTED_BLOCK.replace('<HOUSE_RULES_ROOT>/', '').replace(
                             "read `INDEX.md`.\n",
                             "read `INDEX.md`.\n`INDEX.md` sits in the same folder as this file.\n"))

    def test_managed_repository_keeps_three_line_loader(self):
        structure = (REPO / 'STRUCTURE.md').read_text()
        loader = structure.split('```markdown\n', 1)[1].split('```', 1)[0]
        self.assertEqual(loader, '# AGENTS.md\n'
                         'This repository is managed by [House Rules](<House Rules URL>). '
                         'Read House Rules `INDEX.md` first and follow it.\n'
                         "This repository's own rules are in [.agents/rules.md](.agents/rules.md).\n")
        self.assertIn('A managed repository uses exactly this `AGENTS.md`:', structure)
        self.assertIn('A managed repository without its own rules omits the third line.', structure)

    def test_preferences_changes_only_index_filename(self):
        self.assertIn('These stack defaults apply whenever House Rules is installed. '
                      'Overrides follow INDEX.md,\n'
                      'and an existing coherent project stack also takes precedence over them.',
                      (REPO / 'PREFERENCES.md').read_text())

    def test_transcript_gaps_changes_only_index_filename(self):
        self.assertIn('Read the batch,\n'
                      'INDEX.md, all rule, skill and prompt files, and the configured '
                      'decisions file in full.',
                      (REPO / 'prompts/util/transcript-gaps.md').read_text())



class ApprovedWorkListingTests(unittest.TestCase):
    """The session-start hook lists open `approved` issues so approved work survives compaction."""

    HEAD = "Open approved work. Continue the items you own; the others belong to the owners named:"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base, self.bin = Path(self.tmp.name) / "root", Path(self.tmp.name) / "bin"
        (self.base / "custom").mkdir(parents=True)
        self.bin.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def fake_gh(self, stdout, code=0):
        """A gh that records its arguments and prints a fixed response."""
        gh = self.bin / "gh"
        gh.write_text("#!/bin/sh\necho \"$@\" >> " + shlex.quote(str(self.bin / "calls")) +
                      "\nprintf '%s' " + shlex.quote(stdout) + f"\nexit {code}\n")
        gh.chmod(0o755)
        return mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"})

    def configure(self, text="# owners\nexample-org\n"):
        (self.base / "custom/approved-work.conf").write_text(text)

    def issue(self, number, title, body=""):
        return {"repository": {"nameWithOwner": "example-org/tool"}, "number": number, "title": title, "body": body}

    def test_lists_open_items_sorted_with_their_owner_line(self):
        self.configure()
        issues = [self.issue(9, "No owner yet"), self.issue(7, "Ship the cache", "Plan.\nOwner: lane-3, after the parser PR\n")]
        with self.fake_gh(json.dumps(issues)):
            self.assertEqual(context.approved(self.base), "\n".join([
                self.HEAD,
                "- example-org/tool#7 Ship the cache — Owner: lane-3, after the parser PR",
                "- example-org/tool#9 No owner yet — Owner: no Owner: line"]))

    def test_the_configuration_folder_lists_without_its_machine_index(self):
        self.configure("base-org\n")
        config = Path(self.tmp.name) / "config"
        (config / "house-rules" / "custom").mkdir(parents=True)  # no INDEX.md beside the file
        (config / "house-rules" / "custom" / "approved-work.conf").write_text("config-org\n")
        with self.fake_gh("[]"), mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}):
            self.assertEqual(context.approved(self.base), "")
        self.assertEqual((self.bin / "calls").read_text().split()[2:4], ["--owner", "config-org"])

    def test_comments_are_not_scopes(self):
        self.configure("example-org  # approved backlog\n   # indented comment\n")
        with self.fake_gh("[]"):
            self.assertEqual(context.approved(self.base), "")
        self.assertEqual((self.bin / "calls").read_text().split()[:5], ["search", "issues", "--owner", "example-org", "--label"])

    def test_prints_nothing_without_configuration_or_items(self):
        self.assertEqual(context.approved(self.base), "")
        self.configure()
        with self.fake_gh("[]"):
            self.assertEqual(context.approved(self.base), "")

    def test_failures_and_malformed_responses_become_one_visible_line(self):
        self.configure()
        bad_issues = [{**self.issue(3, "t"), "number": None}, {**self.issue(3, "t"), "title": {"a": 1}},
                      {**self.issue(3, "t"), "body": 42}, {**self.issue(3, "t"), "repository": "example-org/tool"},
                      {**self.issue(3, "t"), "number": True}]
        cases = [("", 1), ("", 0), ("not json", 0), ("{}", 0), ("[null]", 0), (json.dumps({"a": [1, 2]}, indent=2), 0),
                 *((json.dumps([bad]), 0) for bad in bad_issues)]
        for stdout, code in cases:
            with self.subTest(stdout=stdout, code=code), self.fake_gh(stdout, code):
                listing = context.approved(self.base)
                self.assertTrue(listing.startswith(context.ERROR), listing)
                self.assertNotIn("\n", listing)
        (self.base / "custom/approved-work.conf").unlink()
        (self.base / "custom/approved-work.conf").mkdir()
        self.assertTrue(context.approved(self.base).startswith(context.ERROR))

    def test_a_multiline_gh_error_stays_one_line(self):
        self.configure()
        gh = self.bin / "gh"
        gh.write_text("#!/bin/sh\nprintf 'HTTP 502\\nbad gateway\\n' >&2\nexit 1\n")
        gh.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(context.approved(self.base),
                             f"{context.ERROR} approved-work listing for example-org failed: HTTP 502 bad gateway")

    def test_no_search_starts_after_the_shared_deadline(self):
        self.configure("example-org\nother-org\n")
        clock = iter([0.0, 1.0, context.GH_TIMEOUT + 1.0])
        issues = [self.issue(7, "Found before the deadline")]
        with self.fake_gh(json.dumps(issues)), mock.patch.object(context.time, "monotonic", lambda: next(clock)):
            listing = context.approved(self.base)
        self.assertEqual(listing, "\n".join([
            self.HEAD, self.row(7, "Found before the deadline"),
            f"{context.ERROR} the approved-work search was cut short at the hook's deadline before searching other-org."]))
        self.assertEqual(len((self.bin / "calls").read_text().splitlines()), 1)

    def test_the_search_stops_at_the_deadline_house_rules_exec_passes(self):
        self.configure("example-org\n")
        with self.fake_gh("[]"), mock.patch.dict(os.environ, {"HOUSE_RULES_DEADLINE": str(time.time() - 1)}):
            listing = context.approved(self.base)
        self.assertEqual(listing, "\n".join([self.HEAD, f"{context.ERROR} the approved-work search was cut short at "
                                                          "the hook's deadline before searching example-org."]))
        self.assertFalse((self.bin / "calls").exists())

    NOTICE = ("HOUSE RULES HOOK ERROR: this list may not show every open approved item. Close the issues of "
              "finished approved work, so the label marks only work that still waits.")

    def row(self, number, title):
        return f"- example-org/tool#{number} {title} — Owner: no Owner: line"

    def test_a_full_search_ends_the_list_with_the_notice(self):
        self.configure("example-org/tool\n")
        numbers = range(100, 100 + context.GH_LIMIT)
        with self.fake_gh(json.dumps([self.issue(n, "t") for n in numbers])), \
                mock.patch.object(context, "APPROVED_CAP", 100_000):
            self.assertEqual(context.approved(self.base),
                             "\n".join([self.HEAD, *(self.row(n, "t") for n in numbers), self.NOTICE]))

    def test_a_long_list_keeps_whole_rows_and_the_notice_inside_the_cap(self):
        self.configure()
        with self.fake_gh(json.dumps([self.issue(n, "x" * 40) for n in range(10, 50)])), \
                mock.patch.object(context, "APPROVED_CAP", 500):
            listing = context.approved(self.base)
        self.assertEqual(listing, "\n".join([self.HEAD, self.row(10, "x" * 40), self.row(11, "x" * 40), self.NOTICE]))
        self.assertLessEqual(len(listing), 500)

    def test_a_decoder_recursion_error_is_one_visible_line(self):
        self.configure()
        with self.fake_gh("[]"), mock.patch.object(context.json, "loads", side_effect=RecursionError("too deep")):
            self.assertEqual(context.approved(self.base), f"{context.ERROR} approved-work listing failed: too deep")

    def test_both_products_run_the_listing_as_its_own_hook(self):
        for product in ("claude", "codex"):
            with self.subTest(product=product):
                commands = [h["command"] for h in context.hooks(product, "/usr/bin/python3", self.base)["hooks"]]
                expected = "scripts/session_context.py approved" + (" codex" if product == "codex" else "")
                self.assertEqual(sum(c.endswith(expected) for c in commands), 1)



if __name__ == "__main__":
    unittest.main()
