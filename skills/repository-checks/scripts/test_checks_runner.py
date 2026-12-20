from checks_test_support import (
    ast,
    contextlib,
    fcntl,
    hashlib,
    importlib,
    json,
    os,
    re,
    shlex,
    shutil,
    signal,
    socket,
    stat,
    subprocess,
    sys,
    sysconfig,
    tempfile,
    textwrap,
    time,
    unittest,
    Path,
    SCRIPT,
    ROOT,
    SPEC,
    FIXTURE,
    RUNNER,
    OFFLINE,
    NO_SPEC,
    TIME,
    EMPTY_TREE,
    TOUR_FIX,
    DURATION,
    VERSION,
    NEED,
    base_env,
    git,
    spec_environment_reason,
    python39,
    HouseRules,
    Repo,
    sha256,
    sha256_hex,
    source_folder,
    branch_record,
    resolved,
    age_answer,
    statuses,
    check,
    RunnerCase,
    ACTIONS,
    WORKFLOW,
    ZERO,
    BEGIN,
    END,
    COMMAND_INSTALL,
    CHECKS_INSTALL,
    NOT_INSTALLED,
    PUSHED_TOO,
    COMMAND,
    items,
    next_command,
    text_statuses,
    headers,
    layer_lines,
)


class DefaultsTest(RunnerCase):
    def test_no_specifications_runs_whitespace_and_skips_spec_docs(self):
        self.repo.write("tool.sh", "echo ok\n")
        self.repo.stage("tool.sh")
        self.repo.configure()
        proc = self.repo.run("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLines(proc.stdout, [
            *self.repo.header("repository checks: pre-commit on the staged index"),
            "PASS  whitespace   " + DURATION,
            VERSION,
            re.escape("SKIP  spec-docs    requires docs/DOCUMENTS.json"),
            re.escape("All 1 selected check passed; 1 skipped."),
        ])
        _, report = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((report["base"], report["settings"], report["result"]), (EMPTY_TREE, [], "pass"))

    def test_whitespace_reads_attributes_from_the_snapshot(self):
        self.repo.configure()
        self.repo.commit()
        self.repo.write("notes.txt", "trailing \n")
        self.repo.stage("notes.txt")
        self.repo.write(".gitattributes", "* -whitespace\n")  # unstaged: must not turn the check off
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 1)
        whitespace = report["checks"][0]
        self.assertEqual((whitespace["id"], whitespace["status"]), ("whitespace", "fail"))
        self.assertIn("notes.txt:1: trailing whitespace.", whitespace["output"])

    def test_configuration_errors_stop_the_run_with_exit_2(self):
        """The resolver validates the configuration; the runner prints its message as its one failure line."""
        snapshotless = check(["eslint", "{files}"], ["pre-commit", "ci"], ["src/**/*.ts"], scope="files")
        allowed = "allowed: version, sources, profiles, budgets, checks"
        cases = {
            "unknown top-level field": ({"extra": 1}, f"house-rules.json: unknown field extra; {allowed}"),
            "unknown entry field": ({"checks": {"whitespace": {"colour": "red", "reason": "x"}}},
                                    f"house-rules.json checks.whitespace: unknown check field colour"),
            "unsupported version": ({"version": 3}, (
                "house-rules.json has version 3; this house-rules command knows version 2; install the newer "
                "command: python3 <House Rules checkout>/scripts/house_rules.py install")),
            "version 1": ({"version": 1}, f"house-rules.json: version must be 2"),
            "house_rules field of an earlier design": (
                {"house_rules": {"revision": "1" * 40, "url": OFFLINE}},
                f"house-rules.json: unknown field house_rules; {allowed}"),
            "no sources": ({"sources": None}, 'house-rules.json: sources is required; list at least '
                                              '{"name": "house-rules", "ref": "main"}'),
            "a first layer that is not House Rules": (
                {"sources": [{"name": "team-rules", "url": OFFLINE, "ref": "main"}]},
                "house-rules.json: sources[0] must be house-rules; House Rules is always the first layer"),
            "a ref that is no branch name": (
                {"sources": [{"name": "house-rules", "url": OFFLINE, "ref": "bad..ref"}]},
                f"house-rules.json: sources[0]: 'bad..ref' is not a branch name Git accepts"),
            "a ref that check-ref-format --branch refuses": (
                {"sources": [{"name": "house-rules", "url": OFFLINE, "ref": "HEAD"}]},
                f"house-rules.json: sources[0]: 'HEAD' is not a branch name Git accepts"),
            "a 64-digit commit ref, which would need a SHA-256 source": (
                {"sources": [{"name": "house-rules", "url": OFFLINE, "ref": "3" * 64}]},
                f"house-rules: SHA-256 sources are not supported yet"),
            "a URL with a user name and password": (
                {"sources": [{"name": "house-rules", "url": "https://user:secret@host.invalid/x", "ref": "main"}]},
                "house-rules.json: sources[0]: the URL of house-rules carries credentials; use a Git credential helper"),
            "an https URL with a user name": (
                {"sources": [{"name": "house-rules", "url": "https://user@host.invalid/x", "ref": "main"}]},
                "house-rules.json: sources[0]: the URL of house-rules carries credentials; use a Git credential helper"),
            "an http URL with a user name": (
                {"sources": [{"name": "house-rules", "url": "http://user@host.invalid/x", "ref": "main"}]},
                "house-rules.json: sources[0]: the URL of house-rules carries credentials; use a Git credential helper"),
            "an ssh URL with a password": (
                {"sources": [{"name": "house-rules", "url": "ssh://git:secret@host.invalid/x", "ref": "main"}]},
                "house-rules.json: sources[0]: the URL of house-rules carries credentials; use a Git credential helper"),
            "a git_settings field, which this runner does not read": (
                {"git_settings": {"core.whitespace": {"value": "-blank-at-eol", "reason": "x"}}},
                f"house-rules.json: unknown field git_settings; {allowed}"),
            "entry that sets enforced": (
                {"checks": {"whitespace": {"enforced": False, "reason": "x"}}},
                "house-rules.json: checks.whitespace.enforced: only a layer file decides whether a check refuses or "
                f"warns"),
            "unknown placeholder": ({"checks": {"lint": check(["lint", "{snap}"], ["ci"])}},
                                    f"repository: check lint uses unknown placeholder {{snap}}"),
            "changed default without reason": (
                {"checks": {"whitespace": {"enabled": False}}},
                "repository checks.whitespace.enabled: sets a field that house-rules set; add a reason"),
            "a default set to its own value without reason": (
                {"checks": {"whitespace": {"enabled": True}}},
                "repository checks.whitespace.enabled: sets a field that house-rules set; add a reason"),
            "repository check without reason": (
                {"checks": {"lint": {k: v for k, v in check(["lint"], ["ci"]).items() if k != "reason"}}},
                f"house-rules.json checks.lint: a repository check needs a reason"),
            "hook stage without snapshot": (
                {"checks": {"lint": snapshotless}},
                "repository: check lint lists pre-commit but its run has no {snapshot}; a hook stage needs a check "
                "that reads the snapshot, otherwise list only ci"),
            "budget without positive seconds": (
                {"budgets": {"pre-commit": {"seconds": 0, "reason": "x"}}},
                f"house-rules.json: budgets.pre-commit.seconds must be a positive number"),
            "budget for ci, which has none": (
                {"budgets": {"ci": {"seconds": 30, "reason": "x"}}},
                f"house-rules.json: budgets.ci: the stages with a budget are pre-commit, pre-push"),
            "budget without reason": (
                {"budgets": {"pre-commit": {"seconds": 30}}},
                f"house-rules.json: budgets.pre-commit needs a reason"),
            "NUL character in an argument": (
                {"checks": {"lint": check(["lint", "a\0b", "{snapshot}"], ["ci"])}},
                f"house-rules.json checks.lint: run has an argument with a NUL character"),
            "a stage listed twice": (
                {"checks": {"lint": check(["lint", "{snapshot}"], ["ci", "ci"])}},
                f"house-rules.json checks.lint: stages lists a stage twice"),
            "empty paths": ({"checks": {"lint": check(["lint", "{snapshot}"], ["ci"], [])}},
                            f"house-rules.json checks.lint: paths has the wrong type or value"),
            "a path outside the repository": (
                {"checks": {"lint": check(["lint", "{snapshot}"], ["ci"], ["../outside/**"])}},
                f"house-rules.json checks.lint: paths has the wrong type or value"),
            "an absolute required file": (
                {"checks": {"lint": check(["lint", "{snapshot}"], ["ci"], requires=["/etc/passwd"])}},
                f"house-rules.json checks.lint: requires has the wrong type or value"),
            "an empty fix": ({"checks": {"lint": check(["lint", "{snapshot}"], ["ci"], fix=" ")}},
                             f"house-rules.json checks.lint: fix has the wrong type or value"),
            "files scope without a whole {files} argument": (
                {"checks": {"lint": check(["lint", "{snapshot}"], ["ci"], scope="files")}},
                f"repository: check lint has scope files but its run has no {{files}} argument"),
            "argument that cannot be passed to a program": (
                {"checks": {"lint": check(["lint", "\ud800", "{snapshot}"], ["ci"])}},
                f"house-rules.json: the file holds text that cannot be printed or passed to a program"),
            "reason that cannot be printed": (
                {"checks": {"whitespace": {"enabled": False, "reason": "off \udbff"}}},
                f"house-rules.json: the file holds text that cannot be printed or passed to a program"),
            "NUL character in a check identity": (
                {"checks": {"li\0nt": check(["lint", "{snapshot}"], ["ci"])}},
                f"house-rules.json checks: check identity li\0nt must be lower kebab case, such as cargo-deny"),
            "repository check without fix": (
                {"checks": {"lint": {k: v for k, v in check(["lint"], ["ci"]).items() if k != "fix"}}},
                "repository: check lint has no fix; a check needs run, stages, paths and fix"),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name):
                config = {"version": 2, "sources": [{"name": "house-rules", "url": self.repo.url, "ref": "main"}],
                          "checks": {}}
                config.update(change)
                config = {k: v for k, v in config.items() if v is not None}
                self.repo.write("house-rules.json", json.dumps(config))
                self.repo.stage("house-rules.json")
                proc = self.repo.run("run", "--stage", "pre-commit")
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                                 (2, "", f"repository checks: house-rules: {message}\n"))

    def test_unknown_only_check_keeps_the_snapshots_resolution(self):
        self.repo.configure(NO_SPEC)
        proc, report = self.repo.report("run", "--stage", "pre-commit", "--only", "nonexistent")
        self.assertEqual((proc.returncode, report["error"]["cause"]), (2, (
            "unknown check 'nonexistent' in --only; name one of whitespace, spec-docs")), proc.stderr)
        (entry,) = report["snapshots"]
        self.assertEqual((entry["result"], entry["resolution"]["layers"][0]["revision"]), ("error", self.repo.main))

    def test_configuration_without_checks_runs_the_layers_checks(self):
        self.repo.write_config({"version": 2, "sources": [{"name": "house-rules", "url": self.repo.url, "ref": "main"}]})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, statuses(entry), entry["settings"]),
                         (0, {"whitespace": "pass", "spec-docs": "skipped"}, []), proc.stderr)

    def test_text_that_cannot_be_printed_is_refused_and_never_shown(self):
        self.repo.url = "https://example.invalid/house-rules"
        self.repo.configure(dict(NO_SPEC, lint=check(["lint", "private-marker \ud800", "{snapshot}"], ["ci"])))
        cause = "house-rules: house-rules.json: the file holds text that cannot be printed or passed to a program"
        text = self.repo.run("run", "--stage", "pre-commit")
        proc, report = self.repo.report("run", "--stage", "pre-commit")
        self.assertEqual((text.returncode, text.stderr), (2, f"repository checks: {cause}\n"))  # the resolver's line
        self.assertEqual((proc.returncode, report["error"]), (2, {"reference": None, "cause": cause}))
        for output in (text.stdout, text.stderr, proc.stdout, proc.stderr):
            self.assertNotIn("private-marker", output)

    def test_git_replacement_objects_do_not_change_the_checked_commit(self):
        self.repo.configure()
        self.repo.write("notes.txt", "trailing \n")
        self.repo.stage("notes.txt")
        checked = self.repo.commit()
        self.repo.git("checkout", "-q", "--orphan", "stand-in")
        self.repo.git("rm", "-q", "-r", "--cached", ".")
        stand_in = self.repo.commit("a stand-in without configuration or files")
        self.repo.git("replace", checked, stand_in)  # a local replacement Git would otherwise read for `checked`
        proc, report, house_rules = self.repo.checked("run", "--stage", "ci", "--head", checked)
        self.assertEqual((proc.returncode, report["snapshot"], house_rules["revision"]), (1, checked, self.repo.main),
                         proc.stdout + proc.stderr)
        whitespace = {c["id"]: c for c in report["checks"]}["whitespace"]
        self.assertIn("notes.txt:1: trailing whitespace.", whitespace["output"])

    def test_tracked_path_that_is_not_utf8_stays_checkable(self):
        name = os.fsdecode(b"caf\xff.txt")
        content = self.repo.path.parent / "content.txt"
        content.write_text("text\n")
        blob = self.repo.git("hash-object", "-w", str(content))
        # Staged in Git only, because some file systems refuse such a name.
        self.repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
        lister = 'for f; do git cat-file -e "$0:$f" || exit 1; printf "%s\\n" "$f"; done'
        self.repo.configure({"names": check(["sh", "-c", lister, "{snapshot}", "{files}"], ["ci"], ["*.txt"],
                                            scope="files")})
        self.repo.commit()
        # A UTF-8 locale makes Python's streams strict; under the C locale they would escape such bytes by themselves.
        text = subprocess.run([sys.executable, "-B", str(SCRIPT), "run", "--stage", "ci", "--head", "HEAD"],
                              cwd=str(self.repo.path), env=dict(self.repo.env, LC_ALL="en_US.UTF-8"),
                              capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn(b"PASS  names        ", text.stdout)
        self.assertIn(b"\n      caf\xff.txt\n", text.stdout)
        proc, report = self.repo.snapshot("run", "--stage", "ci", "--head", "HEAD")
        names = {c["id"]: c for c in report["checks"]}["names"]
        self.assertEqual((proc.returncode, names["status"], names["command"][-1:], names["output"]),
                         (0, "pass", [name], name + "\n"), proc.stderr)

    def test_check_command_contract(self):
        probe = 'pwd; echo "$CHECK_STAGE $CHECK_BASE $CHECK_SNAPSHOT $0"; cat'
        self.repo.configure({"probe": check(["sh", "-c", probe, "{snapshot}"], ["pre-commit"])})
        self.repo.write("sub/file.txt", "text\n")
        self.repo.stage("sub/file.txt")
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "probe",
                                        cwd=self.repo.path / "sub", input="leaked standard input\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(report["checks"][0]["output"],
                         f"{self.repo.root}\npre-commit {report['base']} {report['snapshot']} {report['snapshot']}\n")

    def test_working_tree_check_sees_the_checkout(self):
        reader = check(["sh", "-c", "git status --porcelain; echo done"], ["ci"])  # no {snapshot}: CI only
        self.repo.configure(dict(NO_SPEC, tree=reader))
        self.repo.write("notes.txt", "notes\n")
        self.repo.stage("notes.txt")
        self.repo.commit()
        proc, entry = self.repo.snapshot("run", "--stage", "ci", "--head", "HEAD", "--only", "tree")
        self.assertEqual((proc.returncode, entry["checks"][0]["output"]), (0, "done\n"), proc.stderr)
        self.repo.write("notes.txt", "changed\n")  # the check reads the checkout's files and index
        proc, entry = self.repo.snapshot("run", "--stage", "ci", "--head", "HEAD", "--only", "tree")
        self.assertEqual((proc.returncode, entry["checks"][0]["output"]), (0, " M notes.txt\ndone\n"), proc.stderr)

    def test_check_whose_program_is_missing_is_an_error_and_fails_the_run(self):
        self.repo.configure({"lint": check(["no-such-program-for-checks", "{snapshot}"], ["pre-commit"])})
        proc, report = self.repo.report("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        (snapshot,) = report["snapshots"]
        lint = {c["id"]: c for c in snapshot["checks"]}["lint"]
        self.assertEqual((report["result"], snapshot["result"], lint["status"], lint["output"]),
                         ("fail", "fail", "error",
                          "cannot start 'no-such-program-for-checks': No such file or directory\n"))

    def test_check_queue_command_starts_each_check(self):
        queue = self.repo.path.parent / "queue"
        queue.write_text('#!/bin/sh\necho "queued: $1"\nexec "$@"\n')
        queue.chmod(0o755)
        self.repo.configure()
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit",
                                        env=dict(self.repo.env, HOUSE_RULES_CHECK_QUEUE=str(queue)))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(report["checks"][0]["output"], "queued: git\n")

    def test_check_queue_command_runs_without_personal_git_configuration(self):
        queue = self.repo.path.parent / "queue"
        queue.write_text('#!/bin/sh\necho "queue sees: $(git config --get user.name || echo no name)"\nexec "$@"\n')
        queue.chmod(0o755)
        name = check(["sh", "-c", 'git config --get user.name || echo "check sees: no name"', "{snapshot}"],
                     ["pre-commit"])
        self.repo.configure(dict(NO_SPEC, name=name))
        personal = self.repo.path.parent / "global-config"
        personal.write_text("[user]\n\tname = Personal User\n")
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "name", env=dict(
            self.repo.env, HOUSE_RULES_CHECK_QUEUE=str(queue), GIT_CONFIG_GLOBAL=str(personal)))
        self.assertEqual((proc.returncode, report["checks"][0]["output"]),
                         (0, "queue sees: no name\ncheck sees: no name\n"), proc.stderr)

    def test_program_on_a_relative_path_entry_is_versioned_from_the_repository_root(self):
        self.repo.write("bin/lint", "#!/bin/sh\necho linted\n")
        (self.repo.path / "bin/lint").chmod(0o755)
        self.repo.write("sub/file.txt", "text\n")
        self.repo.stage("bin/lint", "sub/file.txt")
        self.repo.configure({"lint": check(["lint", "{snapshot}"], ["pre-commit"])})
        env = dict(self.repo.env, PATH=f"bin{os.pathsep}{os.environ['PATH']}")
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "lint", cwd=self.repo.path / "sub",
                                          env=env)
        lint = {c["id"]: c for c in report["checks"]}["lint"]
        program = os.path.join(self.repo.root, "bin", "lint")
        self.assertEqual((proc.returncode, lint["status"], lint["output"], lint["version"]),
                         (0, "pass", "linted\n", [{"path": program, "sha256": sha256(program)}]), proc.stderr)

    def test_check_whose_version_file_cannot_be_read_is_an_error_and_the_others_run(self):
        if os.geteuid() == 0:
            self.skipTest("the superuser reads every file")
        self.repo.write("tools/lint.sh", "echo linted\n")
        script = self.repo.path / "tools/lint.sh"
        script.chmod(0)
        self.addCleanup(script.chmod, 0o644)
        self.repo.configure({"first": check(["sh", "-c", "echo first finding; exit 1", "{snapshot}"], ["pre-commit"]),
                             "lint": check(["sh", "tools/lint.sh", "{snapshot}"], ["pre-commit"])})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        results = {c["id"]: c for c in entry["checks"]}
        self.assertEqual((proc.returncode, entry["result"], results["first"]["status"], results["whitespace"]["status"]),
                         (1, "fail", "fail", "pass"), proc.stderr)
        self.assertEqual((results["lint"]["status"], results["lint"]["output"]),
                         ("error", "version unreadable: tools/lint.sh (Permission denied)\n"))
        text = self.repo.run("run", "--stage", "pre-commit")
        self.assertEqual(text.returncode, 1, text.stderr)
        self.assertIn("\nERROR lint         ", text.stdout)
        self.assertIn("\n      version unreadable: tools/lint.sh (Permission denied)\n", text.stdout)

    def test_check_whose_version_file_is_in_a_folder_that_cannot_be_searched_is_an_error(self):
        if os.geteuid() == 0:
            self.skipTest("the superuser searches every folder")
        self.repo.write("tools/locked/lint.sh", "echo linted\n")
        folder = self.repo.path / "tools/locked"
        folder.chmod(0o600)  # readable listing, but no search permission: no lookup of the script can succeed
        self.addCleanup(folder.chmod, 0o755)
        self.repo.configure({"lint": check(["sh", "tools/locked/lint.sh", "{snapshot}"], ["pre-commit"])})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "lint")
        lint = entry["checks"][0]
        self.assertEqual((proc.returncode, lint["status"], lint["output"]),
                         (1, "error", "version unreadable: tools/locked/lint.sh (Permission denied)\n"), proc.stderr)

    def test_repository_whose_path_ends_in_a_space_is_checked(self):
        repo = Repo(Path(tempfile.mkdtemp(dir=str(self.folder))), self.house_rules, self.cache, name="repo ")
        repo.write("notes.txt", "trailing \n")
        repo.stage("notes.txt")
        repo.configure()
        proc, report = repo.snapshot("run", "--stage", "pre-commit")
        whitespace = {c["id"]: c for c in report["checks"]}["whitespace"]
        self.assertEqual((proc.returncode, whitespace["status"]), (1, "fail"), proc.stderr)
        self.assertIn("notes.txt:1: trailing whitespace.", whitespace["output"])

    def test_argument_with_a_filename_byte_reaches_the_check(self):
        name = os.fsdecode(b"caf\xff")  # a surrogate escape, as Python holds a filename byte that is not UTF-8
        printer = [sys.executable, "-c", "import os, sys; print(os.fsencode(sys.argv[1]).hex())", name, "{snapshot}"]
        self.repo.configure({"bytes": check(printer, ["pre-commit"])})
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "bytes")
        self.assertEqual((proc.returncode, report["checks"][0]["output"]), (0, "636166ff\n"), proc.stderr)

    def test_text_report_keeps_check_output_byte_for_byte(self):
        printer = check(["sh", "-c", "printf 'a\\rb\\r\\nc\\fd\\n\\n\\n'", "{snapshot}"], ["pre-commit"])
        self.repo.configure({"printer": printer})
        text = subprocess.run([sys.executable, "-B", str(SCRIPT), "run", "--stage", "pre-commit", "--only", "printer"],
                              cwd=str(self.repo.path), env=self.repo.env, capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn(b"\n      a\rb\r\n      c\x0cd\n      \n      \nsettings:\n", text.stdout)
        self.assertTrue(text.stdout.endswith(b"\nAll 1 selected check passed.\n"), text.stdout)
        _, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "printer")
        self.assertEqual(report["checks"][0]["output"], "a\rb\r\nc\x0cd\n\n\n")

    def test_text_report_keeps_output_bytes_under_another_output_encoding(self):
        # A direct run of the cached runner, without -I, inherits PYTHONIOENCODING; the report's bytes stay.
        self.repo.configure(dict(NO_SPEC, printer=check(["sh", "-c", "printf '\\303\\251\\n'", "{snapshot}"],
                                                        ["pre-commit"])))
        self.assertEqual(self.repo.run("prepare").returncode, 0)
        resolved = self.cache / "revisions" / self.repo.main / RUNNER
        text = subprocess.run([sys.executable, "-B", str(resolved), "run", "--stage", "pre-commit", "--only",
                               "printer"], cwd=str(self.repo.path), env=dict(self.repo.env, PYTHONIOENCODING="latin-1"),
                              capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        self.assertIn(b"\nPASS  printer ", text.stdout)
        self.assertIn(b"\n      \xc3\xa9\nsettings:\n", text.stdout)

    def test_checks_run_isolated_from_the_clones_git_configuration(self):
        """Personal, system and inherited Git configuration and the personal attributes file change no result; the
        clone's own .git/config still applies."""
        self.repo.write(".gitattributes", "*.txt diff=notes\n")  # a named diff driver the caller could make binary
        self.repo.stage(".gitattributes")
        name = check(["sh", "-c", 'git config --get user.name; echo "exit $?"', "{snapshot}"], ["ci"])
        self.repo.configure(dict(NO_SPEC, name=name))
        base = self.repo.commit()
        self.repo.write("notes.txt", "trailing \n")
        self.repo.stage("notes.txt")
        added = self.repo.commit()
        self.repo.git("mv", "notes.txt", "moved.txt")
        renamed = self.repo.commit()  # only a rename: with Git's default rename detection, no line is added
        runs = [(added, base), (renamed, added)]

        def results(env):
            reports = [self.repo.snapshot("run", "--stage", "ci", "--head", head, "--base", base, env=env)[1]
                       for head, base in runs]
            name_output = {c["id"]: c for c in reports[1]["checks"]}["name"]["output"]
            return [statuses(r)["whitespace"] for r in reports], name_output

        clean = results(self.repo.env)
        outside = self.repo.path.parent / "outside"
        (outside / "git").mkdir(parents=True)
        settings = ("[core]\n\twhitespace = -blank-at-eol\n[diff]\n\trenames = false\n"
                    "[diff \"notes\"]\n\tbinary = true\n[user]\n\tname = Outside User\n")
        for name in ("global", "system"):
            (outside / name).write_text(settings)
        (outside / "git/attributes").write_text("* -whitespace\n")  # read by default unless core.attributesFile is set
        env = {k: v for k, v in self.repo.env.items() if k != "GIT_CONFIG_NOSYSTEM"}
        # Configuration a caller passes in the environment, as `git -c` and GIT_CONFIG_COUNT do, is dropped too.
        configured = results(dict(env, GIT_CONFIG_GLOBAL=str(outside / "global"),
                                  GIT_CONFIG_SYSTEM=str(outside / "system"), XDG_CONFIG_HOME=str(outside),
                                  GIT_CONFIG_COUNT="1",
                                  GIT_CONFIG_KEY_0="core.whitespace", GIT_CONFIG_VALUE_0="-blank-at-eol",
                                  GIT_CONFIG_PARAMETERS="'diff.renames'='false'"))
        self.assertEqual(clean, (["fail", "pass"], "exit 1\n"))
        self.assertEqual(configured, clean)
        for setting, value in (("user.name", "Clone User"), ("core.whitespace", "-blank-at-eol")):
            self.repo.git("config", setting, value)  # the clone's own configuration still applies
        self.assertEqual(results(self.repo.env), (["pass", "pass"], "Clone User\nexit 0\n"))


class SnapshotTest(RunnerCase):
    def test_file_staged_during_the_run_stops_with_preparation_failure(self):
        stager = "printf 'late\\n' > late.txt && git --git-dir=.git --work-tree=. add late.txt"  # another process
        self.repo.configure({"stager": check(["sh", "-c", stager, "{snapshot}"], ["pre-commit"])})
        proc, report = self.repo.report("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, report["result"]), (2, "error"), proc.stderr)
        self.assertEqual(report["error"], {
            "reference": None, "cause": "the staged index changed during the run, so the checks did not see the content "
                                        "Git would commit; review what was staged and commit again"})
        self.assertEqual([s["result"] for s in report["snapshots"]], ["pass"])
        self.assertEqual(proc.stderr.splitlines(), [f"repository checks: {report['error']['cause']}"])

    def test_file_staged_and_restored_during_the_run_keeps_the_snapshot_result(self):
        self.repo.write("f.txt", "original\n")
        self.repo.stage("f.txt")
        self.repo.configure({
            "stage-other": check(["sh", "-c", "printf 'other\\n' > f.txt && git --git-dir=.git --work-tree=. add f.txt",
                                  "{snapshot}"], ["pre-commit"]),
            "reader": check(["git", "show", "{snapshot}:f.txt"], ["pre-commit"]),
            "restore": check(["sh", "-c", "printf 'original\\n' > f.txt && git --git-dir=.git --work-tree=. add f.txt",
                              "{snapshot}"], ["pre-commit"]),
        })
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, report["result"]), (0, "pass"), proc.stderr)
        self.assertEqual({c["id"]: c["output"] for c in report["checks"]}["reader"], "original\n")

    def test_file_staged_during_an_unadopted_run_stops_with_preparation_failure(self):
        # Another session stages a file after the snapshot was built, while the run reads the snapshot's files.
        path = self.racing_git("ls-tree", "printf 'late\\n' > late.txt && \"$REAL\" add late.txt || exit 1")
        proc, report = self.repo.report("run", "--stage", "pre-commit", env=dict(self.repo.env, PATH=path))
        self.assertEqual((proc.returncode, report["result"]), (2, "error"), proc.stderr)
        self.assertEqual(report["error"]["cause"], "the staged index changed during the run, so the checks did not "
                                                   "see the content Git would commit; review what was staged and commit "
                                                   "again")
        self.assertEqual([(s["base"], s["resolution"], s["result"]) for s in report["snapshots"]],
                         [(None, None, "pass")])

    def test_pre_commit_reads_head_once_for_parent_and_base(self):
        self.repo.configure({"changes": check(["git", "diff", "--name-only", "{base}", "{snapshot}"], ["pre-commit"],
                                              scope="diff")})
        self.repo.write("f.txt", "one\n")
        self.repo.stage("f.txt")
        first = self.repo.commit()
        self.repo.write("f.txt", "two\n")
        self.repo.stage("f.txt")
        twin = self.repo.commit()  # its tree equals what stays staged after the reset
        self.repo.git("reset", "-q", "--soft", first)
        # Another session moves HEAD to the twin after the snapshot was built.
        path = self.racing_git("ls-tree", f'"$REAL" update-ref HEAD {twin} || exit 1')
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit", env=dict(self.repo.env, PATH=path))
        self.assertEqual(self.repo.git("rev-parse", "HEAD"), twin)
        self.assertEqual((proc.returncode, report["base"], self.repo.git("rev-parse", report["snapshot"] + "^1")),
                         (0, first, first), proc.stderr)
        self.assertEqual({c["id"]: c for c in report["checks"]}["changes"]["output"], "f.txt\n")

    def test_sha256_repository_is_checked(self):
        probe = subprocess.run(["git", "init", "-q", "--object-format=sha256", str(self.repo.path.parent / "probe")],
                               capture_output=True, stdin=subprocess.DEVNULL, env=base_env())
        if probe.returncode:
            self.skipTest("the installed Git cannot create a SHA-256 repository")
        self.repo = Repo(Path(tempfile.mkdtemp(dir=str(self.folder))), self.house_rules, self.cache,
                         object_format="sha256")
        self.repo.write("notes.txt", "trailing \n")
        self.repo.stage("notes.txt")
        self.repo.configure(NO_SPEC)
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, len(report["snapshot"]), statuses(report)["whitespace"]), (1, 64, "fail"),
                         proc.stderr)

    def test_index_copy_folder_that_cannot_be_removed_is_a_preparation_failure(self):
        if os.geteuid() == 0:
            self.skipTest("the superuser removes every file")
        self.repo.configure(NO_SPEC)
        cases = [
            ("removal fails", "", r"cannot remove the temporary folder {tmp}/\S+ of the index copy \(.+\)",
             "free space in or repair access to the temporary folder, and run again"),
            ("writing the tree fails, then the removal", "; echo 'fatal: synthetic write failure' >&2; exit 128",
             r"cannot write the staged tree \(fatal: synthetic write failure\); removing the temporary folder "
             r"{tmp}/\S+ of the index copy failed too \(.+\)",
             "run the commit again, and repair the clone if the error repeats"),
        ]
        for name, then, cause, repair in cases:
            with self.subTest(name):
                tmp = Path(tempfile.mkdtemp(dir=str(self.repo.path.parent)))
                self.addCleanup(os.chmod, str(tmp), 0o700)
                # The index copy's folder is made in TMPDIR; once TMPDIR forbids removals, it cannot be removed.
                path = self.racing_git("write-tree", f"chmod 500 {shlex.quote(str(tmp))}{then}")
                proc, report = self.repo.report("run", "--stage", "pre-commit",
                                                env=dict(self.repo.env, PATH=path, TMPDIR=str(tmp)))
                self.assertEqual((proc.returncode, report["result"], report["snapshots"]), (2, "error", []),
                                 proc.stderr)
                self.assertRegex(report["error"]["cause"],
                                 r"\A" + cause.format(tmp=re.escape(str(tmp))) + re.escape(f"; {repair}") + r"\Z")

    def test_unmerged_index_and_old_git_are_preparation_failures(self):
        self.repo.configure()
        self.repo.write("f.txt", "base\n")
        self.repo.stage("f.txt")
        self.repo.commit()
        fake = self.repo.path.parent / "old-git"
        fake.mkdir()
        (fake / "git").write_text('#!/bin/sh\ncase "$1" in --attr-source=*) echo "unknown option: $1" >&2; '
                                  f'exit 129;; esac\nexec {shlex.quote(shutil.which("git"))} "$@"\n')
        (fake / "git").chmod(0o755)
        self.repo.write("f.txt", "changed\n")
        self.repo.stage("f.txt")
        old_git = self.repo.run("run", "--stage", "pre-commit",
                                env=dict(self.repo.env, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}"))
        self.assertPreparationFailure(old_git, "cannot read attributes from a commit (--attr-source)",
                                      "install a Git that supports it")
        self.repo.commit()
        self.repo.git("checkout", "-q", "-b", "side", "HEAD~1")
        self.repo.write("f.txt", "side\n")
        self.repo.stage("f.txt")
        self.repo.commit()
        subprocess.run(["git", "merge", "-q", "main"], cwd=str(self.repo.path), env=self.repo.env,
                       capture_output=True, stdin=subprocess.DEVNULL)
        unmerged = self.repo.run("run", "--stage", "pre-commit")
        self.assertPreparationFailure(unmerged, "the index has unmerged entries (f.txt)",
                                      "resolve the conflicts, stage the result and commit again")


class SelectionTest(RunnerCase):
    LIST = ["git", "ls-tree", "--name-only", "{snapshot}", "--", "{files}"]

    def test_files_check_selects_staged_inputs_by_stage(self):
        self.repo.configure({"ts": check(self.LIST, ["pre-commit", "ci"], ["src/**/*.ts"], scope="files")})
        self.repo.write("src/a.ts", "a\n")
        self.repo.write("src/lib/c.ts", "c\n")
        self.repo.write("tool.py", "x = 1\n")
        self.repo.stage("src", "tool.py")
        self.repo.commit()
        steps = [
            ("stages only a .py file", lambda: self.repo.write("tool.py", "x = 2\n"), ["tool.py"],
             "pre-commit", ("skipped", "no staged input", "")),
            ("stages a .ts file", lambda: self.repo.write("src/lib/b.ts", "b\n"), ["src/lib/b.ts"],
             "pre-commit", ("pass", None, "src/lib/b.ts\n")),
            ("deletes a .ts file", lambda: (self.repo.path / "src/a.ts").unlink(), ["src/a.ts"],
             "pre-commit", ("skipped", "no matching file", "")),
            ("CI on a commit that stages only a .py file", lambda: self.repo.write("tool.py", "x = 3\n"),
             ["tool.py"], "ci", ("pass", None, "src/lib/b.ts\nsrc/lib/c.ts\n")),
        ]
        for name, edit, names, stage, expected in steps:
            with self.subTest(name):
                edit()
                self.repo.stage(*names)
                if stage == "ci":
                    self.repo.commit()
                head = ["--head", "HEAD"] if stage == "ci" else []
                proc, report = self.repo.snapshot("run", "--stage", stage, *head)
                result = {c["id"]: c for c in report["checks"]}["ts"]
                self.assertEqual((result["status"], result["skip_reason"], result["output"]), expected, proc.stderr)
                self.repo.commit()

    def test_required_file_is_not_satisfied_by_a_folder(self):
        self.repo.configure({"probe": check(["git", "rev-parse", "{snapshot}"], ["pre-commit"],
                                            requires=["marker.txt"])})
        self.repo.write("marker.txt/inner.txt", "a folder named like the required file\n")
        self.repo.stage("marker.txt")
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit")
        probe = {c["id"]: c for c in report["checks"]}["probe"]
        self.assertEqual((proc.returncode, probe["status"], probe["skip_reason"]),
                         (0, "skipped", "requires marker.txt"), proc.stderr)

    def test_required_file_is_not_satisfied_by_a_submodule(self):
        self.repo.configure({"probe": check(["git", "rev-parse", "{snapshot}"], ["pre-commit"], requires=["marker"])})
        named = self.repo.commit("a commit the submodule entry names")
        self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{named},marker")  # a gitlink, no file
        proc, report = self.repo.snapshot("run", "--stage", "pre-commit")
        probe = {c["id"]: c for c in report["checks"]}["probe"]
        self.assertEqual((proc.returncode, probe["status"], probe["skip_reason"]),
                         (0, "skipped", "requires marker"), proc.stderr)

    def test_files_check_never_receives_a_submodule(self):
        reader = 'for f; do git cat-file -e "$0:$f" || exit 1; printf "%s\\n" "$f"; done'
        self.repo.configure({"blobs": check(["sh", "-c", reader, "{snapshot}", "{files}"], ["pre-commit", "ci"],
                                            ["lib/**", "vendor"], scope="files")})
        self.repo.write("lib/a.txt", "a\n")
        self.repo.stage("lib/a.txt")
        first = self.repo.commit()
        second = self.repo.commit("another commit for the submodule entry to name")
        steps = [
            ("pre-commit with a submodule and a file staged", ["lib/b.txt"], first, ["--stage", "pre-commit"],
             ("pass", None, "lib/b.txt\n")),
            ("CI on the commit", [], None, ["--stage", "ci", "--head", "HEAD"],
             ("pass", None, "lib/a.txt\nlib/b.txt\n")),
            ("pre-commit with only the submodule staged", [], second, ["--stage", "pre-commit"],
             ("skipped", "no matching file", "")),
        ]
        for name, files, gitlink, args, expected in steps:
            with self.subTest(name):
                for file in files:
                    self.repo.write(file, file + "\n")
                    self.repo.stage(file)
                if gitlink:  # a gitlink: the path holds a commit of another repository, no file
                    self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{gitlink},vendor")
                proc, report = self.repo.snapshot("run", *args)
                result = {c["id"]: c for c in report["checks"]}["blobs"]
                self.assertEqual((result["status"], result["skip_reason"], result["output"]), expected, proc.stderr)
                if args[1] == "pre-commit" and files:
                    self.repo.commit()

    def test_skip_reasons_at_each_stage(self):
        self.repo.configure({
            "whitespace": {"enabled": False, "reason": "Whitespace is checked elsewhere."},
            "ts": check(self.LIST, ["pre-push", "ci"], ["src/**/*.ts"], scope="files"),
            "late": check(["git", "show", "-s", "{snapshot}"], ["ci"])})
        self.repo.write("tool.py", "x = 1\n")
        self.repo.stage("tool.py")
        first = self.repo.commit()
        self.repo.write("tool.py", "x = 2\n")
        self.repo.stage("tool.py")
        second = self.repo.commit()
        cases = [
            ("disabled check", ["--stage", "pre-commit"], None, "whitespace",
             "disabled: Whitespace is checked elsewhere."),
            ("CI files check without a matching file", ["--stage", "ci", "--head", "HEAD"], None, "ts",
             "no matching file"),
            ("push that changes no input", ["--stage", "pre-push"],
             f"refs/heads/main {second} refs/heads/main {first}\n", "ts", "no changed input"),
            ("--only names a check of another stage", ["--stage", "pre-commit", "--only", "late"], None, "late",
             "not configured for pre-commit"),
        ]
        for name, args, lines, identity, reason in cases:
            with self.subTest(name):
                proc, report = self.repo.snapshot("run", *args, input=lines)
                result = {c["id"]: c for c in report["checks"]}[identity]
                self.assertEqual((proc.returncode, result["status"], result["skip_reason"]), (0, "skipped", reason),
                                 proc.stderr)

    def test_budget_warning_when_the_run_exceeds_the_stage_budget(self):
        # Each check sleeps past its budget, so every case warns however loaded the machine is.
        cases = [("configured budget", 0.3, {"pre-commit": {"seconds": 0.05, "reason": "Synthetic tight budget."}},
                  r"budget: pre-commit took \d+\.\d s of 0\.05 s; slowest check sleeper"),
                 ("default 10 s budget", 10.3, None,
                  r"budget: pre-commit took \d+\.\d s of 10 s; slowest check sleeper")]
        for name, seconds, budgets, pattern in cases:
            with self.subTest(name):
                self.repo.configure({"sleeper": check(["sh", "-c", f"sleep {seconds}", "{snapshot}"], ["pre-commit"])},
                                    budgets=budgets)
                proc, report = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "sleeper")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(len(report["warnings"]), 1, report["warnings"])
                self.assertRegex(report["warnings"][0], r"\A" + pattern + r"\Z")


class PushTest(RunnerCase):
    """Pre-push reads Git's pushed reference lines; each pushed commit is its own snapshot."""
    ZERO = "0" * 40

    def setUp(self):
        super().setUp()
        self.remote = self.repo.path.parent / "remote.git"
        git(self.remote.parent, "init", "-q", "--bare", str(self.remote))
        self.repo.configure({
            "whitespace": {"stages": ["pre-commit", "pre-push", "ci"], "reason": "Pushes check whitespace too."},
            "changes": check(["git", "diff", "--name-only", "{base}", "{snapshot}"], ["pre-push"], scope="diff")})
        self.main = self.commit_file("README.md")
        self.repo.git("remote", "add", "origin", str(self.remote))
        self.repo.git("push", "-q", "origin", "main")
        self.repo.git("remote", "set-head", "origin", "main")

    def commit_file(self, name, content=None):
        self.repo.write(name, content or name + "\n")
        self.repo.stage(name)
        return self.repo.commit()

    def line(self, ref, local, remote=None):
        return f"{ref} {local or self.ZERO} {ref} {remote or self.ZERO}\n"

    def push(self, *lines, remote="origin", json_report=True):
        args = ["run", "--stage", "pre-push", *(["--remote", remote] if remote else [])]
        if json_report:
            return self.repo.report(*args, input="".join(lines))
        return self.repo.run(*args, input="".join(lines))

    @staticmethod
    def changes(commit):
        return {c["id"]: c for c in commit["checks"]}["changes"]["output"]

    def header(self, ref, commit, base):
        """The pattern of one pushed snapshot's text header, its line and the resolver's lines for that commit."""
        return "\n".join(self.repo.header(f"repository checks: pre-push on {ref} at commit {commit[:7]}, "
                                           f"base {base[:7]}", origin=f"commit {commit}"))

    def test_push_base_is_chosen_per_pushed_commit(self):
        def new_branch():
            self.repo.git("checkout", "-q", "-b", "feature", "main")
            sent = self.commit_file("feature.txt")
            return [self.line("refs/heads/feature", sent)], "origin", "feature.txt\n", sent

        def update_of_a_pushed_branch():
            pushed = self.repo.git("rev-parse", "feature")
            self.repo.git("push", "-q", "origin", "feature")
            sent = self.commit_file("second.txt")
            return [self.line("refs/heads/feature", sent, pushed)], "origin", "second.txt\n", sent

        def rebased_branch():
            self.repo.git("checkout", "-q", "-b", "topic", "main")
            self.commit_file("topic.txt")
            self.repo.git("checkout", "-q", "main")
            self.commit_file("other.txt")
            self.repo.git("push", "-q", "origin", "main")
            self.repo.git("checkout", "-q", "topic")
            self.repo.git("rebase", "-q", "origin/main")
            sent = self.repo.git("rev-parse", "HEAD")
            return [self.line("refs/heads/topic", sent)], "origin", "topic.txt\n", sent

        def annotated_tag():
            sent = self.commit_file("tagged.txt")
            self.repo.git("tag", "-a", "v1", "-m", "Release one", sent)
            tag = self.repo.git("rev-parse", "v1")
            return [self.line("refs/tags/v1", tag)], "origin", "tagged.txt\ntopic.txt\n", sent

        def orphan_branch():
            self.repo.git("checkout", "-q", "--orphan", "lonely")
            sent = self.commit_file("lonely.txt")
            every_file = self.repo.git("ls-tree", "-r", "--name-only", sent) + "\n"
            return [self.line("refs/heads/lonely", sent, self.main)], "origin", every_file, sent

        def no_remote_default_branch():
            sent = self.commit_file("solo.txt")
            every_file = self.repo.git("ls-tree", "-r", "--name-only", sent) + "\n"
            return [self.line("refs/heads/lonely", sent)], None, every_file, sent

        for setup in (new_branch, update_of_a_pushed_branch, rebased_branch, annotated_tag, orphan_branch,
                      no_remote_default_branch):
            with self.subTest(setup.__name__):
                lines, remote, expected, sent = setup()
                proc, report = self.push(*lines, remote=remote)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                (snapshot,) = report["snapshots"]
                self.assertEqual((snapshot["snapshot"], self.changes(snapshot)), (sent, expected))

    def test_commit_made_during_the_push_is_not_checked(self):
        hook = self.repo.path / ".git/hooks/pre-push"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(
            "#!/bin/sh\n"
            "printf 'late\\n' > late.txt && git add late.txt && git commit -q -m late\n"  # another session commits
            'refs=$(mktemp) || exit 1\ncat > "$refs" || { rm -f "$refs"; exit 1; }\n'
            f'{shlex.quote(sys.executable)} -I {shlex.quote(str(SCRIPT))} run --stage pre-push --remote "$1" '
            '< "$refs" || { status=$?; rm -f "$refs"; exit $status; }\n'
            'exec < "$refs" || { rm -f "$refs"; exit 1; }\nrm -f "$refs"\n')
        hook.chmod(0o755)
        self.repo.git("checkout", "-q", "-b", "feature")
        sent = self.commit_file("feature.txt")
        proc = subprocess.run(["git", "push", "-q", "origin", "feature"], cwd=str(self.repo.path), env=self.repo.env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertNotEqual(self.repo.git("rev-parse", "HEAD"), sent)
        self.assertRegex(proc.stdout, "(?m)^" + self.header("refs/heads/feature", sent, self.main) + "$")
        self.assertIn("\n      feature.txt\n", proc.stdout)
        self.assertNotIn("late.txt", proc.stdout)

    def test_deleted_reference_is_skipped(self):
        self.repo.git("push", "-q", "origin", "main:old")
        deleted = f"(delete) {self.ZERO} refs/heads/old {self.repo.git('rev-parse', 'origin/old')}\n"
        with self.subTest("deletion beside a pushed branch"):
            self.repo.git("checkout", "-q", "-b", "feature")
            sent = self.commit_file("feature.txt")
            proc, report = self.push(deleted, self.line("refs/heads/feature", sent))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual([(s["reference"], s["snapshot"], self.changes(s)) for s in report["snapshots"]],
                             [("refs/heads/feature", sent, "feature.txt\n")])
        with self.subTest("deletion-only push"):
            proc, report = self.push(deleted)
            self.assertEqual((proc.returncode, report), (0, {"version": 4, "stage": "pre-push", "result": "pass",
                                                             "snapshots": []}), proc.stderr)
            proc = self.push(deleted, json_report=False)
            self.assertEqual((proc.returncode, proc.stdout),
                             (0, "nothing to check: the push only deletes references\n"), proc.stderr)

    def test_reference_names_with_unicode_spaces_and_separators_are_checked(self):
        for name in ("refs/heads/no\u00a0break", "refs/heads/line\u2028separator"):
            with self.subTest(name.encode("unicode_escape").decode()):
                git(self.repo.path, "check-ref-format", name)  # a valid reference name
                self.repo.git("checkout", "-q", "-B", "feature", "main")
                sent = self.commit_file("feature.txt")
                proc, report = self.push(self.line(name, sent))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual([(s["reference"], s["snapshot"], s["result"]) for s in report["snapshots"]],
                                 [(name, sent, "pass")])

    def test_each_pushed_commit_is_checked_with_its_own_sources(self):
        variant = self.house_rules.variant("A revision another branch names", {"MARK": "pushed sources\n"})
        branch = "variant-" + variant[:12]  # variant() leaves this branch at the commit
        self.repo.git("checkout", "-q", "-b", "first", "main")
        first = self.commit_file("first.txt")
        self.repo.git("checkout", "-q", "-b", "second", "main")
        self.repo.reconfigure(ref=branch)
        second = self.commit_file("second.txt")
        lines = [self.line("refs/heads/first", first), self.line("refs/heads/second", second)]
        proc, report = self.push(*lines)
        self.assertEqual((proc.returncode, report["result"]), (0, "pass"), proc.stderr)
        self.assertEqual([(s["reference"], s["result"], s["resolution"]["configuration"],
                           [(layer["ref"], layer["revision"], layer["tree"]) for layer in s["resolution"]["layers"]])
                          for s in report["snapshots"]],
                         [("refs/heads/first", "pass", {"origin": "commit", "commit": first},
                           [("main", self.repo.main, str(self.cache / "revisions" / self.repo.main))]),
                          ("refs/heads/second", "pass", {"origin": "commit", "commit": second},
                           [(branch, variant, str(self.cache / "revisions" / variant))])])
        text = self.push(*lines, json_report=False)
        self.assertEqual(text.returncode, 0, text.stderr)
        for ref, commit, revision, named in (("first", first, self.repo.main, "main"), ("second", second, variant, branch)):
            self.assertRegex(text.stdout, "(?m)^" + "\n".join(self.repo.header(
                f"repository checks: pre-push on refs/heads/{ref} at commit {commit[:7]}, base {self.main[:7]}",
                origin=f"commit {commit}", revision=revision, ref=named)) + "$")

    def test_empty_push_input_checks_nothing(self):
        proc, report = self.push()
        self.assertEqual((proc.returncode, report), (0, {"version": 4, "stage": "pre-push", "result": "pass",
                                                         "snapshots": []}), proc.stderr)
        proc = self.push(json_report=False)
        self.assertEqual((proc.returncode, proc.stdout), (0, "nothing to check: the push sends no references\n"),
                         proc.stderr)

    def test_printed_rerun_with_an_empty_tree_base_reruns_the_check(self):
        self.repo.git("checkout", "-q", "--orphan", "lonely")
        sent = self.commit_file("lonely.txt", "trailing \n")
        proc, report = self.push(self.line("refs/heads/lonely", sent))
        (snapshot,) = report["snapshots"]
        self.assertEqual((proc.returncode, snapshot["base"]), (1, EMPTY_TREE), proc.stderr)
        rerun = {c["id"]: c for c in snapshot["checks"]}["whitespace"]["rerun"]
        self.assertIn(f"--head {sent} --base {EMPTY_TREE}", rerun)
        again = subprocess.run(shlex.split(rerun), cwd=str(self.repo.path), env=self.repo.env, capture_output=True,
                               text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(again.returncode, 1, again.stdout + again.stderr)
        self.assertIn("lonely.txt:1: trailing whitespace.", again.stdout)

    def test_offline_push_without_a_fetched_main_names_its_reference_and_says_to_run_again_online(self):
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.reconfigure(url=OFFLINE)
        sent = self.commit_file("feature.txt")
        env = dict(self.repo.env, HOUSE_RULES_CACHE=str(self.repo.path.parent / "offline"))
        proc, report = self.repo.report("run", "--stage", "pre-push", "--remote", "origin",
                                        input=self.line("refs/heads/feature", sent), env=env)
        error = report["error"]
        self.assertEqual((proc.returncode, error["reference"]), (2, "refs/heads/feature"), proc.stderr)
        self.assertRegex(error["cause"], r"\A" + re.escape(f"{NEED}{OFFLINE}: fatal: ") + r".+; run again when online\Z")

    def test_unwritable_cache_is_a_preparation_failure_that_keeps_earlier_snapshots(self):
        self.repo.git("checkout", "-q", "-b", "plain", "main")
        self.repo.git("rm", "-q", "house-rules.json")
        plain = self.repo.commit("drop the configuration")
        self.repo.git("checkout", "-q", "-b", "adopted", "main")
        adopted = self.commit_file("adopted.txt")
        blocker = self.repo.path.parent / "not-a-folder"
        blocker.write_text("a file where the cache folder should be\n")
        lines = self.line("refs/heads/plain", plain) + self.line("refs/heads/adopted", adopted)
        proc, report = self.repo.report("run", "--stage", "pre-push", "--remote", "origin", input=lines,
                                        env=dict(self.repo.env, HOUSE_RULES_CACHE=str(blocker / "cache")))
        self.assertEqual((proc.returncode, report["result"]), (2, "error"), proc.stderr)
        self.assertEqual([(s["reference"], s["snapshot"], s["result"]) for s in report["snapshots"]],
                         [("refs/heads/plain", plain, "pass")])
        error = report["error"]
        self.assertEqual(error["reference"], "refs/heads/adopted")
        self.assertEqual(error["cause"], f"house-rules: cannot write the cache {blocker / 'cache'} (Not a directory); "
                                         "free space, make it writable or set HOUSE_RULES_CACHE")
        self.assertEqual(proc.stderr.splitlines(), [f"repository checks: {error['cause']}"])

    def test_preparation_failure_inside_a_pushed_snapshot_names_its_reference(self):
        revision = self.house_rules.variant("Require an interpreter that does not exist", {
            "skills/spec-writing/scripts/runtime.json":
                json.dumps({"version": 1, "implementation": "CPython", "requires_python": ">=3.98,<3.99"})})
        self.repo.env["HOUSE_RULES_REVISION"] = revision
        self.repo.git("checkout", "-q", "-b", "plain", "main")
        self.repo.configure({"spec-docs": {"stages": ["pre-commit", "pre-push", "ci"],
                                           "reason": "Pushes check specifications too."}})
        plain = self.repo.commit()
        self.repo.git("checkout", "-q", "-b", "specs")
        self.repo.spec()  # spec-docs now applies, and its environment cannot be prepared
        specs = self.repo.commit()
        proc, report = self.push(self.line("refs/heads/plain", plain), self.line("refs/heads/specs", specs))
        self.assertEqual((proc.returncode, report["result"]), (2, "error"), proc.stderr)
        self.assertEqual([(s["reference"], s["snapshot"], s["result"]) for s in report["snapshots"]],
                         [("refs/heads/plain", plain, "pass"), ("refs/heads/specs", specs, "error")])
        failed = report["snapshots"][1]  # its layers resolved before the environment failed, so they stay reported
        self.assertEqual((failed["resolution"]["layers"][0]["revision"], failed["checks"]), (revision, []))
        self.assertEqual(report["error"]["reference"], "refs/heads/specs")
        self.assertTrue(report["error"]["cause"].startswith("no supported interpreter for the spec checker"),
                        report["error"])

    def test_pushed_tag_of_a_tree_is_a_preparation_failure(self):
        self.repo.git("tag", "-a", "tree-tag", "-m", "A tagged tree", "HEAD^{tree}")
        proc = self.push(self.line("refs/tags/tree-tag", self.repo.git("rev-parse", "tree-tag")), json_report=False)
        self.assertPreparationFailure(proc, "the pushed reference refs/tags/tree-tag points at",
                                      "resolves to no commit", "change the reference")

    def test_push_of_a_branch_other_than_the_checked_out_one_is_checked(self):
        self.repo.git("checkout", "-q", "-b", "other")
        other = self.commit_file("other.txt")
        self.repo.git("checkout", "-q", "main")
        proc, report = self.push(self.line("refs/heads/other", other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        (snapshot,) = report["snapshots"]
        self.assertEqual((snapshot["reference"], snapshot["snapshot"], self.changes(snapshot)),
                         ("refs/heads/other", other, "other.txt\n"))

    def test_push_of_two_branches_reports_both_snapshots_and_fails_when_one_fails(self):
        self.repo.git("checkout", "-q", "-b", "good", "main")
        good = self.commit_file("good.txt")
        self.repo.git("checkout", "-q", "-b", "bad", "main")
        bad = self.commit_file("bad.txt", "trailing \n")
        lines = [self.line("refs/heads/good", good), self.line("refs/heads/bad", bad)]
        proc, report = self.push(*lines)
        self.assertEqual((proc.returncode, report["result"]), (1, "fail"))
        self.assertEqual([[layer["revision"] for layer in s["resolution"]["layers"]] for s in report["snapshots"]],
                         [[self.repo.main], [self.repo.main]])
        self.assertEqual([(s["reference"], s["snapshot"], s["base"], s["result"],
                           {r["id"]: r["status"] for r in s["checks"]}) for s in report["snapshots"]],
                         [("refs/heads/good", good, self.main, "pass", {"whitespace": "pass", "changes": "pass"}),
                          ("refs/heads/bad", bad, self.main, "fail", {"whitespace": "fail", "changes": "pass"})])
        text = self.push(*lines, json_report=False).stdout.splitlines()
        sections = [i for i, line in enumerate(text) if line.startswith("repository checks:")]
        self.assertEqual(len(sections), 2, text)
        for i, ref, commit in zip(sections, ("refs/heads/good", "refs/heads/bad"), (good, bad)):
            self.assertRegex("\n".join(text[i:i + 3]), r"\A" + self.header(ref, commit, self.main) + r"\Z")
        self.assertEqual(text[sections[1] + 3][:16], "FAIL  whitespace")
        self.assertEqual(text[-1], "Push refused: 1 of 4 checks failed. "
                                   "Fix the findings, commit the fixes and push again.")
        rerun = report["snapshots"][1]["checks"][0]["rerun"]
        self.assertIn(f"--head {bad} --base {self.main}", rerun)
        again = subprocess.run(shlex.split(rerun), cwd=str(self.repo.path), env=self.repo.env, capture_output=True,
                               text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(again.returncode, 1, again.stderr)
        self.assertIn("bad.txt:1: trailing whitespace.", again.stdout)

    def test_passing_branch_pushed_with_a_tag_of_a_tree_is_a_preparation_failure(self):
        self.repo.git("checkout", "-q", "-b", "feature")
        sent = self.commit_file("feature.txt")
        self.repo.git("tag", "-a", "tree-tag", "-m", "A tagged tree", "HEAD^{tree}")
        tag = self.repo.git("rev-parse", "tree-tag")
        proc, report = self.push(self.line("refs/heads/feature", sent), self.line("refs/tags/tree-tag", tag))
        self.assertEqual((proc.returncode, report["result"]), (2, "error"), proc.stderr)
        self.assertEqual(report["error"], {
            "reference": "refs/tags/tree-tag",
            "cause": f"the pushed reference refs/tags/tree-tag points at {tag[:7]}, which resolves to no commit; "
                     "change the reference, or push it without the hook's check under the rule line"})
        self.assertEqual([(s["reference"], s["snapshot"], s["result"]) for s in report["snapshots"]],
                         [("refs/heads/feature", sent, "pass")])


class SpecDocsTest(RunnerCase):
    def tour_commit_refused(self):
        """The tour: a registered specification whose staged edit uses a rejected form."""
        self.repo.spec(rejected="batch machine")
        self.repo.configure()
        self.repo.commit()
        self.seed_environment()
        self.repo.sentence("The batch machine is fast.")
        self.repo.stage("docs/example.md")
        path = self.repo.path / "docs/example.md"
        path.write_text(path.read_text().replace("batch machine", "batcher"))  # unstaged correction

    def test_refused_commit_reports_like_the_tour_and_changes_nothing(self):
        self.tour_commit_refused()
        self.repo.hook()
        before, head = self.repo.state(), self.repo.git("rev-parse", "HEAD")
        proc = subprocess.run(["git", "commit", "-q", "-m", "uses a rejected form"], cwd=str(self.repo.path),
                              env=self.repo.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              stdin=subprocess.DEVNULL)
        self.assertNotEqual(proc.returncode, 0)
        rerun = shlex.join([sys.executable, str(SCRIPT), "run", "--stage", "pre-commit", "--only", "spec-docs"])
        self.assertLines(proc.stdout, [
            *self.repo.header("repository checks: pre-commit on the staged index"),
            "FAIL  spec-docs    " + DURATION,
            VERSION,
            re.escape("      spec-docs: error D13 docs/example.md:") + r"\d+" + re.escape(
                ": rejected form for entity 'example.batcher'; use its registered replacement"),
            re.escape("      spec-docs: 1 error, 0 warnings"),
            re.escape("      fix: " + TOUR_FIX),
            re.escape("      rerun: " + rerun),
            "PASS  whitespace   " + DURATION,
            VERSION,
            re.escape("Commit refused: 1 of 2 checks failed. Fix the findings, stage the fixes and commit again."),
        ])
        self.assertEqual((self.repo.state(), self.repo.git("rev-parse", "HEAD")), (before, head))

    def test_refused_commit_json_report(self):
        self.tour_commit_refused()
        proc, report = self.repo.report("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 1)
        head, snapshot = self.repo.git("rev-parse", "HEAD"), report["snapshots"][0]["snapshot"]
        self.assertEqual(self.repo.git("diff", "--cached", "--name-only", snapshot), "")
        spec, whitespace = report["snapshots"][0]["checks"]
        python = Path(spec["command"][0])
        self.assertEqual(python.parent.parent.parent, self.cache / "environments")
        self.assertRegex(spec.pop("output"), r"\Aspec-docs: error D13 docs/example\.md:\d+: rejected form for "
                         r"entity 'example\.batcher'; use its registered replacement\n"
                         r"spec-docs: 1 error, 0 warnings\n\Z")
        runner = str(SCRIPT)  # the runner that ran; the checks read the House Rules layer's tree in the cache
        tree = self.cache / "revisions" / self.repo.main
        checker = str(tree / "skills/spec-writing/scripts/spec_docs.py")
        for result in (spec, whitespace):
            self.assertGreaterEqual(result.pop("seconds"), 0)
        layer = report["snapshots"][0]["resolution"]["layers"][0]
        self.assertRegex(layer.pop("fetched"), r"\A" + TIME + r"\Z")
        self.assertIn(layer.pop("source"), ("fetched", "reused"))  # reused when an earlier case asked within 60 s
        for warning in report["snapshots"][0].pop("warnings"):  # only a budget warning, which depends on load
            self.assertTrue(warning.startswith("budget: pre-commit took "), warning)
        context = [{"layer": "house-rules", "path": path}
                   for path in json.loads((ROOT / "ruleset.json").read_text())["context"]]
        self.assertEqual(report, {"version": 4, "stage": "pre-commit", "result": "fail", "snapshots": [{
            "reference": None, "source": "index", "base": head, "snapshot": snapshot, "result": "fail",
            "resolution": {"version": 1, "repository": self.repo.root,
                           "configuration": {"origin": "index", "commit": None}, "profiles": [],
                           "layers": [{"name": "house-rules", "url": self.repo.url, "ref": "main", "ref_kind": "branch",
                                       "revision": self.repo.main, "tree": str(tree), "link": None}],
                           "context": context, "warnings": []},
            "settings": [],
            "checks": [
                {"id": "spec-docs", "layer": "house-rules", "status": "fail",
                 "command": [str(python), "-I", checker, "check", "--root", ".", "--rev", snapshot],
                 "version": [{"path": str(python), "sha256": sha256(python)},
                             {"path": checker, "sha256": sha256(checker)}],
                 "fix": TOUR_FIX, "skip_reason": None,
                 "rerun": shlex.join([sys.executable, runner, "run", "--stage", "pre-commit", "--only", "spec-docs"])},
                {"id": "whitespace", "layer": "house-rules", "status": "pass", "output": "", "fix": None,
                 "skip_reason": None,
                 "command": ["git", f"--attr-source={snapshot}", "diff", "--check", head, snapshot],
                 "version": [{"path": shutil.which("git"), "sha256": sha256(shutil.which("git"))}],
                 "rerun": shlex.join([sys.executable, runner, "run", "--stage", "pre-commit", "--only",
                                      "whitespace"])}]}]})

    def test_printed_rerun_runs_only_that_check_and_passes_after_the_fix(self):
        self.tour_commit_refused()
        _, report = self.repo.snapshot("run", "--stage", "pre-commit")
        self.repo.stage("docs/example.md")
        proc = subprocess.run(shlex.split(report["checks"][0]["rerun"]), cwd=str(self.repo.path),
                              env=self.repo.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertLines(proc.stdout, [*self.repo.header("repository checks: pre-commit on the staged index"),
                                       "PASS  spec-docs    " + DURATION, VERSION,
                                       re.escape("      spec-docs: 0 errors, 0 warnings"),
                                       re.escape("All 1 selected check passed.")])

    def test_default_install_preflight_and_hook_match_ci(self):
        self.repo.spec(rejected="batch machine")
        self.repo.configure({"lint": check(["git", "--version"], ["ci"])})
        self.seed_environment()
        proc, preflight = self.repo.snapshot("run", "--stage", "ci", "--index")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(statuses(preflight), {"whitespace": "pass", "spec-docs": "pass", "lint": "skipped"})
        self.assertEqual(preflight["checks"][-1]["skip_reason"], "reads the working tree; runs in CI on the commit")
        self.repo.commit()
        self.repo.sentence("The batch machine is fast.")
        self.repo.stage("docs/example.md")
        _, hook = self.repo.snapshot("run", "--stage", "pre-commit")
        self.repo.commit()
        _, ci = self.repo.snapshot("run", "--stage", "ci", "--head", "HEAD")
        self.assertEqual(statuses(hook), {"spec-docs": "fail", "whitespace": "pass"})
        self.assertEqual(statuses(ci), dict(statuses(hook), lint="pass"))

    def test_naming_override_with_a_stub_linter(self):
        naming = {"id": "component-symbol", "kind": "component", "field": "symbols",
                  "pattern": "[a-z]+(?:[A-Z][a-z0-9]*)*", "message": "Component symbols are lower camel case."}
        self.repo.spec(symbols=["max_upload_bytes"], naming=naming)
        stub = [sys.executable, "-c", "import sys; print('\\n'.join(sys.argv[1:]))", "{files}"]
        self.repo.configure({"code-names": check(stub, ["ci"], ["src/**/*.ts"], scope="files",
                                                 fix="Rename to the convention in .agents/rules.md.")})
        for name in ("src/a.ts", "src/lib/b.ts", "src/readme.md"):
            self.repo.write(name, "export const maxUploadBytes = 1;\n")
            self.repo.stage(name)
        self.repo.commit()
        self.seed_environment()
        proc, report = self.repo.snapshot("run", "--stage", "ci", "--head", "HEAD")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        results = {c["id"]: c for c in report["checks"]}
        self.assertEqual(results["code-names"]["output"], "src/a.ts\nsrc/lib/b.ts\n")
        self.assertIn("error D14 docs/ENTITIES.json", results["spec-docs"]["output"])
        self.assertIn("violating naming rule 'component-symbol'", results["spec-docs"]["output"])


    def planted(self, modules):
        """A folder of Python packages named `modules`, each of which fails as soon as it runs; return its path."""
        folder = Path(tempfile.mkdtemp(dir=str(self.repo.path.parent)))
        for name in modules:
            (folder / name).mkdir()
            failing = f"import sys\nprint('planted {name}', file=sys.stderr)\nsys.exit(3)\n"
            (folder / name / "__init__.py").write_text(failing)
        return folder

    def test_spec_checker_ignores_inherited_python_settings(self):
        self.repo.spec()
        self.repo.configure()
        self.seed_environment()
        env = dict(self.repo.env, PYTHONPATH=str(self.planted(["markdown_it"])))
        proc, report = self.repo.snapshot("run", "--stage", "ci", "--index", "--only", "spec-docs", env=env)
        spec = report["checks"][0]
        self.assertEqual((proc.returncode, spec["status"]), (0, "pass"), spec["output"])

    def test_environment_preparation_ignores_inherited_python_settings(self):
        reason = spec_environment_reason()
        if reason:
            self.skipTest(reason)
        self.repo.spec()
        self.repo.configure()
        # Without an index pip cannot install, so a run that ignores the planted modules stops at pip.
        env = dict(self.repo.env, PYTHONPATH=str(self.planted(["venv", "pip"])), PIP_NO_INDEX="1",
                   PIP_CONFIG_FILE=os.devnull, HOUSE_RULES_CACHE=str(self.repo.path.parent / "isolated-cache"))
        proc, report = self.repo.report("run", "--stage", "ci", "--index", "--only", "spec-docs", env=env)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        cause = report["error"]["cause"]
        self.assertTrue(cause.startswith("cannot build the spec checker's environment (pip exited "), cause)
        self.assertNotIn("planted", cause)



if __name__ == "__main__":
    unittest.main()
