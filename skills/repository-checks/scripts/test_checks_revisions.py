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


class RevisionTest(RunnerCase):
    """Each snapshot's House Rules layer comes from the resolver; HOUSE_RULES_REVISION overrides it for one run."""
    IMPOSSIBLE_RUNTIME = {"skills/spec-writing/scripts/runtime.json":
                          json.dumps({"version": 1, "implementation": "CPython", "requires_python": ">=3.98,<3.99"})}

    def own_house_rules(self):
        """A House Rules fixture of this case alone, so moving its main changes no other case."""
        house_rules = HouseRules(Path(tempfile.mkdtemp(dir=str(self.folder))))
        self.repo.url = house_rules.url  # the next configure() names it
        return house_rules

    def fresh_cache(self, name):
        cache = self.repo.path.parent / name
        self.repo.env["HOUSE_RULES_CACHE"] = str(cache)
        return cache

    def test_main_moved_since_the_last_answer_is_used_once_the_answer_is_old(self):
        house_rules = self.own_house_rules()
        cache = self.fresh_cache("moving-cache")
        self.repo.configure(NO_SPEC)
        proc, _, first = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, first["revision"], first["source"]), (0, house_rules.main, "fetched"),
                         proc.stderr)
        (house_rules.path / "MOVED").write_text("main moved\n")
        moved = house_rules.commit("Move main")
        age_answer(cache, house_rules.url)  # past the reuse window, so the run asks the remote again
        proc, _, second = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, second["revision"], second["source"], second["tree"]),
                         (0, moved, "fetched", str(cache / "revisions" / moved)), proc.stderr)

    def test_exec_record_is_used_even_after_main_moved(self):
        """A runner that `house-rules exec` started checks with exactly exec's record, its warnings included, and
        asks the remote nothing, although main moved since exec resolved."""
        house_rules = self.own_house_rules()
        cache = self.fresh_cache("exec-cache")
        self.repo.configure(NO_SPEC)
        proc, _, first = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        record = resolved(self.repo)  # exec's record: main is reused from the run just before
        record["warnings"].append("warning: an exec warning")
        (house_rules.path / "MOVED").write_text("main moved\n")
        moved = house_rules.commit("Move main")
        runner = cache / "revisions" / house_rules.main / RUNNER
        with self.subTest("the record of the runner's own tree"):
            marker = self.repo.path.parent / "asked-own"
            env = dict(self.repo.env, HOUSE_RULES_RESOLVED=json.dumps(record),
                       PATH=self.racing_git("ls-remote", f": > {shlex.quote(str(marker))}"))
            proc, entry, used = self.repo.checked("run", "--stage", "pre-commit", script=runner, env=env)
            # exec's layers and warnings, recorded as the checked snapshot's own configuration
            own = dict(record, repository=self.repo.root, configuration={"origin": "index", "commit": None})
            self.assertEqual((proc.returncode, used["revision"], entry["resolution"]), (0, first["revision"], own),
                             proc.stderr)
            self.assertFalse(marker.exists())
            text = [line for line in self.repo.run("run", "--stage", "pre-commit", script=runner, env=env).stdout.splitlines()
                    if not line.startswith("warning: budget: ")]
            self.assertEqual(text[-2:], ["warning: an exec warning", "All 1 selected check passed; 1 skipped."])
        with self.subTest("a linked checkout, whose runner exec starts from the checkout"):
            linked = resolved(self.repo, env=dict(self.repo.env, HOUSE_RULES_LINK=str(house_rules.path)))
            proc = self.repo.run("run", "--stage", "pre-commit", script=house_rules.path / RUNNER,
                                 env=dict(self.repo.env, HOUSE_RULES_RESOLVED=json.dumps(linked)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = proc.stdout.splitlines()
            self.assertEqual(lines[2], f"house-rules: layer house-rules {house_rules.url} ref main link "
                                       f"{house_rules.path} at {moved}")
            self.assertIn(f"warning: LINKED house-rules -> {house_rules.path} at {moved}; this run does not use the "
                          "fetched source", lines)

    def test_offline_run_uses_the_cached_main_with_a_warning(self):
        cache = self.fresh_cache("cached-main")
        self.repo.configure(NO_SPEC)
        proc, _, online = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, online["source"]), (0, "fetched"), proc.stderr)
        answered = age_answer(cache, self.repo.url)  # past the reuse window, so the run asks the remote
        error = "fatal: unable to access the House Rules URL: Could not resolve host"
        fail = f"echo {shlex.quote(error)} >&2; exit 128"
        offline = lambda: dict(self.repo.env, PATH=self.racing_git("ls-remote", fail))
        proc, entry, layer = self.repo.checked("run", "--stage", "pre-commit", env=offline())
        self.assertEqual((proc.returncode, entry["result"], layer), (0, "pass", dict(online, source="offline",
                                                                                     fetched=answered)), proc.stderr)
        warning = (f"warning: cannot reach {self.repo.url} ({error}); using house-rules main as last answered "
                   f"{answered}, {self.repo.main}")
        self.assertEqual(entry["resolution"]["warnings"], [warning])
        text = self.repo.run("run", "--stage", "pre-commit", env=offline())
        self.assertLines(text.stdout, [
            *self.repo.header("repository checks: pre-commit on the staged index", source="offline"),
            "PASS  whitespace   " + DURATION, VERSION,
            re.escape("SKIP  spec-docs    disabled: No specifications in this fixture."),
            "settings:", re.escape("  checks.spec-docs.enabled = false  from repository; replaces house-rules "
                                   "(reason: No specifications in this fixture.)"),
            re.escape(warning), re.escape("All 1 selected check passed; 1 skipped.")])

    def test_override_runs_that_revision_for_one_run_and_marks_the_report(self):
        revision = self.house_rules.variant("An earlier revision under test", {"MARK": "variant\n"})
        self.repo.configure(NO_SPEC)
        env = dict(self.repo.env, HOUSE_RULES_REVISION=revision)
        proc, entry, house_rules = self.repo.checked("run", "--stage", "pre-commit", env=env)
        self.assertEqual((proc.returncode, house_rules["revision"], house_rules["source"], house_rules["fetched"],
                          house_rules["tree"]), (0, revision, "override", None, str(self.cache / "revisions" / revision)),
                         proc.stderr)
        warning = f"warning: TEST OVERRIDE HOUSE_RULES_REVISION={revision}; this run does not use house-rules main"
        self.assertEqual(entry["resolution"]["warnings"], [warning])
        self.repo.hook()
        hooked = subprocess.run(["git", "commit", "-q", "-m", "through the hook"], cwd=str(self.repo.path), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(hooked.returncode, 0, hooked.stdout)
        self.assertRegex(hooked.stdout, "(?m)^" + "\n".join(self.repo.header(
            "repository checks: pre-commit on the staged index", revision=revision, source="override")) + "$")
        self.assertIn("\n" + warning + "\n", hooked.stdout)
        proc, _, later = self.repo.checked("run", "--stage", "ci", "--head", "HEAD")  # nothing kept the override
        self.assertEqual((proc.returncode, later["revision"], later["source"] in ("fetched", "reused")),
                         (0, self.repo.main, True), proc.stderr)

    def test_built_ins_are_the_house_rules_layers_ruleset(self):
        """Revision B's ruleset adds a built-in and lists whitespace at pre-push; the configuration fits only B."""
        extra = {"enabled": True, "enforced": True, "scope": "tree", "stages": ["pre-commit", "ci"], "paths": ["**"],
                 "requires": [], "run": ["git", "show", "-s", "{snapshot}"], "fix": "Fix it."}
        ruleset = json.loads((self.house_rules.path / "ruleset.json").read_text())
        ruleset["checks"]["whitespace"]["stages"] = ["pre-commit", "pre-push", "ci"]
        ruleset["checks"]["extra"] = extra
        second = self.house_rules.variant("Change the built-ins", {"ruleset.json": json.dumps(ruleset)})
        self.repo.configure({"extra": {"enabled": False, "reason": "Not needed in this fixture."}})
        refused = self.repo.run("run", "--stage", "pre-commit")  # main's ruleset defines no extra
        self.assertEqual((refused.returncode, refused.stderr), (2, "repository checks: house-rules: repository: "
                                                                   "check extra has no run; a check needs run, "
                                                                   "stages, paths and fix\n"))
        self.repo.env["HOUSE_RULES_REVISION"] = second
        proc, report, house_rules = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, house_rules["revision"]), (0, second), proc.stderr)
        self.assertEqual([(c["id"], c["layer"], c["status"], c["skip_reason"]) for c in report["checks"]],
                         [("whitespace", "house-rules", "pass", None),
                          ("spec-docs", "house-rules", "skipped", "requires docs/DOCUMENTS.json"),
                          ("extra", "house-rules", "skipped", "disabled: Not needed in this fixture.")])
        self.assertEqual(report["settings"], [{"key": "checks.extra.enabled", "value": False, "layer": "repository",
                                               "replaces": "house-rules", "reason": "Not needed in this fixture."}])
        status = self.repo.run("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual([line for line in status.stdout.splitlines() if line.startswith(("pre-", "ci:", "settings:",
                                                                                          "  "))],
                         ["pre-commit: whitespace, spec-docs", "pre-push: whitespace", "ci: whitespace, spec-docs",
                          "settings:", "  checks.extra.enabled = false  from repository; replaces house-rules "
                                       "(reason: Not needed in this fixture.)"])

    def test_unenforced_built_in_that_fails_warns_and_its_snapshot_passes(self):
        draft = {"enabled": True, "enforced": False, "scope": "tree", "stages": ["pre-commit", "ci"],
                 "paths": ["**"], "requires": [], "run": ["sh", "-c", "echo draft finding; exit 1", "{snapshot}"],
                 "fix": "Fix the draft finding."}
        revision = self.house_rules.ruleset_variant("Add a check that warns first", {"draft": draft})
        self.repo.env["HOUSE_RULES_REVISION"] = revision
        self.repo.configure()
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, entry["result"]), (0, "pass"), proc.stderr)
        result = {c["id"]: c for c in entry["checks"]}["draft"]
        self.assertEqual((result["status"], result["output"], result["fix"]),
                         ("warn", "draft finding\n", "Fix the draft finding."))
        text = self.repo.run("run", "--stage", "pre-commit")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertLines(text.stdout, [
            *self.repo.header("repository checks: pre-commit on the staged index", revision=revision,
                              source="override"),
            "WARN  draft        " + DURATION, VERSION, re.escape("      draft finding"),
            re.escape("      fix: Fix the draft finding."), r"      rerun: .* --only draft",
            "PASS  whitespace   " + DURATION, VERSION,
            re.escape("SKIP  spec-docs    requires docs/DOCUMENTS.json"),
            re.escape(f"warning: TEST OVERRIDE HOUSE_RULES_REVISION={revision}; this run does not use house-rules main"),
            re.escape("No enforced check failed; 1 of 2 selected checks warned, because House Rules does not "
                      "enforce them yet; 1 skipped.")])
        stages = [line for line in self.repo.run("status").stdout.splitlines() if line.startswith("pre-commit:")]
        self.assertEqual(stages, ["pre-commit: draft (warning only), whitespace, spec-docs"])

    def test_built_in_that_omits_enforced_is_enforced(self):
        plain = {"enabled": True, "scope": "tree", "stages": ["pre-commit", "ci"], "paths": ["**"], "requires": [],
                 "run": ["sh", "-c", "echo plain finding; exit 1", "{snapshot}"], "fix": "Fix the plain finding."}
        revision = self.house_rules.ruleset_variant("Add a built-in without enforced", {"plain": plain})
        self.repo.env["HOUSE_RULES_REVISION"] = revision
        self.repo.configure()
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, entry["result"], statuses(entry)["plain"]), (1, "fail", "fail"), proc.stderr)
        status = self.repo.run("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("pre-commit: plain, whitespace, spec-docs", status.stdout.splitlines())

    def test_queued_check_whose_program_is_missing_is_an_error_even_when_not_enforced(self):
        missing = ["no-such-program-for-checks", "{snapshot}"]
        draft = {"enabled": True, "enforced": False, "scope": "tree", "stages": ["pre-commit", "ci"], "paths": ["**"],
                 "requires": [], "run": missing, "fix": "Fix the draft finding."}
        revision = self.house_rules.ruleset_variant("Add a check whose program is missing", {"draft": draft})
        queue = self.repo.path.parent / "queue"
        queue.write_text('#!/bin/sh\nexec "$@"\n')
        queue.chmod(0o755)
        self.repo.configure({"lint": check(missing, ["pre-commit"])})
        env = dict(self.repo.env, HOUSE_RULES_REVISION=revision, HOUSE_RULES_CHECK_QUEUE=str(queue))
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit", env=env)
        results = {c["id"]: c for c in entry["checks"]}
        self.assertEqual((proc.returncode, entry["result"]), (1, "fail"), proc.stderr)
        for name in ("draft", "lint"):
            self.assertEqual((results[name]["status"], results[name]["output"]),
                             ("error", "cannot start 'no-such-program-for-checks': No such file or directory\n"))

    def lookup(self, prepare, entries, expected):
        """Run `lint` with PATH `entries` after `prepare`; assert it ran `ran/lint` and the version names `expected`."""
        self.repo.write("ran/lint", "#!/bin/sh\necho working\n")
        (self.repo.path / "ran/lint").chmod(0o755)
        prepare()
        self.repo.configure({"lint": check(["lint", "{snapshot}"], ["pre-commit"])})
        env = dict(self.repo.env, PATH=os.pathsep.join([*entries, os.environ["PATH"]]))
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "lint", env=env)
        lint = entry["checks"][0]
        program = os.path.join(self.repo.root, expected)
        self.assertEqual((proc.returncode, lint["status"], lint["output"], lint["version"]),
                         (0, "pass", "working\n", [{"path": program, "sha256": sha256(program)}]), proc.stderr)

    def test_program_lookup_finds_a_relative_path_entry_in_a_repository_whose_path_holds_a_colon(self):
        self.repo = Repo(Path(tempfile.mkdtemp(dir=str(self.folder))), self.house_rules, self.cache, name="repo:one")
        self.repo.write("bin/lint", "#!/bin/sh\necho linted\n")
        (self.repo.path / "bin/lint").chmod(0o755)
        self.repo.configure({"lint": check(["lint", "{snapshot}"], ["pre-commit"])})
        env = dict(self.repo.env, PATH=os.pathsep.join(["bin", os.environ["PATH"]]))
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "lint", env=env)
        lint = entry["checks"][0]
        program = os.path.join(self.repo.root, "bin", "lint")
        self.assertEqual((proc.returncode, lint["status"], lint["output"], lint["version"]),
                         (0, "pass", "linted\n", [{"path": program, "sha256": sha256(program)}]), proc.stderr)

    def test_program_lookup_skips_an_executable_named_pipe(self):
        # Reading a named pipe for the version would wait for a writer forever, so the run is bounded.
        self.repo.write("ran/lint", "#!/bin/sh\necho working\n")
        (self.repo.path / "ran/lint").chmod(0o755)
        (self.repo.path / "first").mkdir()
        os.mkfifo(str(self.repo.path / "first/lint"), 0o755)
        self.repo.configure({"lint": check(["lint", "{snapshot}"], ["pre-commit"])})
        env = dict(self.repo.env, PATH=os.pathsep.join(["first", "ran", os.environ["PATH"]]))
        try:
            proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "run", "--stage", "pre-commit", "--only", "lint",
                                   "--json"], cwd=str(self.repo.path), env=env, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=120)
        except subprocess.TimeoutExpired:
            self.fail("the run waited on the named pipe")
        (entry,) = json.loads(proc.stdout)["snapshots"]
        lint = entry["checks"][0]
        program = os.path.join(self.repo.root, "ran", "lint")
        self.assertEqual((proc.returncode, lint["status"], lint["output"], lint["version"]),
                         (0, "pass", "working\n", [{"path": program, "sha256": sha256(program)}]), proc.stderr)

    def test_version_names_the_first_candidate_when_the_start_passes_it(self):
        # The start passes a script whose first line names a missing interpreter; the version names it all the same.
        def broken():
            self.repo.write("first/lint", "#!/nonexistent/interpreter\n")
            (self.repo.path / "first/lint").chmod(0o755)
        self.lookup(broken, ["first", "ran"], "first/lint")

    def test_program_lookup_skips_a_path_entry_that_is_no_folder(self):
        self.lookup(lambda: self.repo.write("plain", "a file, not a folder\n"), ["plain", "ran"], "ran/lint")

    def test_program_lookup_skips_an_unreadable_candidate_that_is_not_executable(self):
        if os.geteuid() == 0:
            self.skipTest("the superuser reads every file")

        def unreadable():
            self.repo.write("first/lint", "not a program\n")
            (self.repo.path / "first/lint").chmod(0)
            self.addCleanup((self.repo.path / "first/lint").chmod, 0o644)
        self.lookup(unreadable, ["first", "ran"], "ran/lint")

    def test_program_lookup_resolves_parent_folders_through_links(self):
        # link/.. is the folder that holds the link's target, not the repository root as lexical normalization says.
        def linked():
            self.repo.write("deep/target/keep", "\n")
            os.symlink("deep/target", str(self.repo.path / "link"))
            self.repo.write("deep/ran/lint", "#!/bin/sh\necho working\n")
            (self.repo.path / "deep/ran/lint").chmod(0o755)
            (self.repo.path / "ran/lint").write_text("#!/bin/sh\necho wrong program; exit 1\n")
        self.lookup(linked, ["link/../ran"], "link/../ran/lint")

    def test_versions_name_each_program_and_script_but_not_file_inputs(self):
        self.repo.write("tools/lint.sh", 'echo "linted $1"\n')
        self.repo.write("notes.txt", "notes\n")
        self.repo.stage("tools/lint.sh", "notes.txt")
        self.repo.configure({
            "lint": check(["sh", "tools/lint.sh", "{snapshot}"], ["pre-commit"]),
            "list": check(["sh", "tools/lint.sh", "{snapshot}", "{files}"], ["pre-commit"], ["*.txt"], scope="files")})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = {c["id"]: c for c in entry["checks"]}
        shell, program = shutil.which("sh"), shutil.which("git")
        script = {"path": "tools/lint.sh", "sha256": sha256(self.repo.path / "tools/lint.sh")}
        self.assertEqual(results["lint"]["version"], [{"path": shell, "sha256": sha256(shell)}, script])
        self.assertEqual(results["list"]["command"][-1], "notes.txt")  # an input, so not part of the version
        self.assertEqual(results["list"]["version"], [{"path": shell, "sha256": sha256(shell)}, script])
        self.assertEqual(results["whitespace"]["version"], [{"path": program, "sha256": sha256(program)}])
        self.assertIsNone(results["spec-docs"]["version"])  # skipped, so it ran no program
        text = self.repo.run("run", "--stage", "pre-commit").stdout.splitlines()
        line = f"      version: {shell}@{sha256(shell)[:12]} tools/lint.sh@{script['sha256'][:12]}"
        self.assertEqual(text.count(line), 2, text)

    def test_check_that_a_signal_ends_is_not_a_pass(self):
        self.repo.configure({"piped": check(["sh", "-c", "kill -s PIPE $$; echo survived", "{snapshot}"],
                                            ["pre-commit"])})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit", "--only", "piped")
        piped = entry["checks"][0]
        self.assertEqual((proc.returncode, piped["status"], piped["output"]), (1, "fail", ""), proc.stderr)

    def test_interrupted_fetch_does_not_block_the_next_run(self):
        # The fetch stops as an interrupted one does: its lock file stays in the repository it fetched into.
        path = self.racing_git("fetch", ': > shallow.lock; echo "fatal: the fetch was interrupted" >&2; exit 128')
        cache = self.fresh_cache("interrupted-cache")
        self.repo.configure(NO_SPEC)
        interrupted = self.repo.run("run", "--stage", "pre-commit", env=dict(self.repo.env, PATH=path))
        self.assertEqual((interrupted.returncode, interrupted.stderr), (2, (
            f"repository checks: {NEED}{self.repo.url}: the server names {self.repo.main} for it but does not send it "
            "(fatal: the fetch was interrupted); run again, or check the server\n")))
        proc, _, resolved = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, resolved["revision"], resolved["source"]), (0, self.repo.main, "fetched"),
                         proc.stderr)
        self.assertTrue((cache / "revisions" / self.repo.main / RUNNER).is_file())

    def test_main_and_override_are_fetched_with_depth_1(self):
        # Each fetch's own repository is deleted afterwards, so a Git wrapper reports its history right after the fetch.
        house_rules = self.own_house_rules()
        older = house_rules.commit("A commit with a parent")
        newer = house_rules.commit("Main with history")
        cache = self.fresh_cache("depth-cache")
        log = self.repo.path.parent / "fetches.log"
        folders = self.repo.path.parent / "fetch-folders.log"
        wrapper = self.repo.path.parent / "depth-git"
        wrapper.mkdir()
        (wrapper / "git").write_text(
            f"#!/bin/sh\nREAL={shlex.quote(shutil.which('git'))}\n"
            'case " $* " in *" fetch "*) "$REAL" "$@" || exit $?\n'
            f'  {{ "$REAL" rev-parse --is-shallow-repository; "$REAL" rev-list --all --count; }} >> {shlex.quote(str(log))}'
            f'\n  dirname "$(pwd -P)" >> {shlex.quote(str(folders))}'
            "\n  exit 0;; esac\nexec \"$REAL\" \"$@\"\n")
        (wrapper / "git").chmod(0o755)
        env = dict(self.repo.env, PATH=f"{wrapper}{os.pathsep}{os.environ['PATH']}")
        self.repo.configure(NO_SPEC)
        for revision, extra in ((newer, {}), (older, {"HOUSE_RULES_REVISION": older})):
            proc, _, resolved = self.repo.checked("run", "--stage", "pre-commit", env=dict(env, **extra))
            self.assertEqual((proc.returncode, resolved["revision"]), (0, revision), proc.stderr)
        self.assertEqual(log.read_text().split(), ["true", "1", "true", "1"])
        # Each fetch's repository is a temporary folder in its source's folder, not in the cache root.
        self.assertEqual(folders.read_text().splitlines(), [str(source_folder(cache, house_rules.url))] * 2)

    def test_remote_helper_address_is_refused_and_never_shown(self):
        cause = ("house-rules: house-rules.json: sources[0]: the URL of house-rules uses Git's <transport>:: form, "
                 "which this command does not accept")
        self.repo.configure(NO_SPEC)
        for url in ("https::https://marker-user:marker-token@host.invalid/rules", "ext::sh -c marker-token"):
            with self.subTest(url):
                self.repo.reconfigure(url=url)
                text = self.repo.run("run", "--stage", "pre-commit")
                proc, report = self.repo.report("run", "--stage", "pre-commit")
                self.assertEqual((text.returncode, text.stdout, text.stderr),
                                 (2, "", f"repository checks: {cause}; use a plain URL and a Git credential helper\n"))
                self.assertEqual((proc.returncode, report["error"]["cause"]),
                                 (2, f"{cause}; use a plain URL and a Git credential helper"))
                for output in (text.stdout, text.stderr, proc.stdout, proc.stderr):
                    self.assertNotIn("marker-token", output)

    def test_ssh_login_without_a_password_is_allowed(self):
        self.repo.configure(NO_SPEC)
        for url in ("ssh://git@host.invalid/house-rules", "git@host.invalid:house-rules.git", "ssh://[::1]/house-rules"):
            with self.subTest(url):
                self.repo.reconfigure(url=url)
                path = self.racing_git("ls-remote", "echo 'fatal: offline' >&2; exit 128")  # no network
                proc = self.repo.run("run", "--stage", "pre-commit", env=dict(
                    self.repo.env, PATH=path, HOUSE_RULES_CACHE=str(Path(tempfile.mkdtemp(dir=str(self.folder))))))
                self.assertEqual((proc.returncode, proc.stderr), (2, (
                    f"repository checks: {NEED}{url}: fatal: offline; run again when online\n")))

    def test_house_rules_url_that_cannot_be_parsed_is_a_preparation_failure_that_shows_none_of_it(self):
        cases = [("fullwidth solidus", "https://tokenuser:s3cr3tpass@example\uff0finvalid/house-rules"),
                 ("fullwidth colon", "https://tokenuser:s3cr3tpass@example\uff1ainvalid/house-rules"),
                 ("unmatched bracket", "https://tokenuser:s3cr3tpass@[::1/house-rules")]
        for name, url in cases:
            with self.subTest(name):
                self.repo.url = url
                self.repo.configure(NO_SPEC)
                text = self.repo.run("run", "--stage", "pre-commit")
                proc, report = self.repo.report("run", "--stage", "pre-commit")
                cause = "house-rules: house-rules.json: sources[0]: the URL of house-rules is not a URL Git can use"
                self.assertEqual((text.returncode, text.stdout, text.stderr),
                                 (2, "", f"repository checks: {cause}; check its host and port\n"))
                self.assertEqual((proc.returncode, report["error"]),
                                 (2, {"reference": None, "cause": f"{cause}; check its host and port"}))
                for output in (proc.stdout, proc.stderr):
                    self.assertNotIn("s3cr3tpass", output)
                    self.assertNotIn("tokenuser", output)

    def test_ref_names_a_branch_or_a_commit_and_the_report_logs_the_layer(self):
        commit = self.house_rules.variant("A commit that a ref names", {"MARK": "commit ref\n"})
        branch = "variant-" + commit[:12]  # variant() leaves this branch at the commit
        tree = str(self.cache / "revisions" / commit)
        self.repo.configure(NO_SPEC)
        for name, ref, source in (("branch", branch, "fetched"), ("commit", commit, "pinned")):
            with self.subTest(name):
                self.repo.reconfigure(ref=ref)
                proc, entry, layer = self.repo.checked("run", "--stage", "pre-commit")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                fetched = layer.pop("fetched")
                self.assertEqual(layer, {"name": "house-rules", "url": self.repo.url, "ref": ref, "ref_kind": name,
                                         "revision": commit, "source": source, "tree": tree, "link": None})
                if source == "pinned":
                    self.assertIsNone(fetched)  # a pin asks no remote, so it has no answer time
                else:
                    self.assertRegex(fetched, r"\A" + TIME + r"\Z")
                text = self.repo.run("run", "--stage", "pre-commit")
                self.assertLines(text.stdout, [
                    *self.repo.header("repository checks: pre-commit on the staged index", revision=commit,
                                      source=None if source == "fetched" else source),
                    "PASS  whitespace   " + DURATION, VERSION,
                    re.escape("SKIP  spec-docs    disabled: No specifications in this fixture."),
                    "settings:", re.escape("  checks.spec-docs.enabled = false  from repository; replaces house-rules "
                                   "(reason: No specifications in this fixture.)"),
                    re.escape("All 1 selected check passed; 1 skipped.")])

    def test_house_rules_entry_without_url_uses_the_house_rules_url(self):
        log = self.repo.path.parent / "ls-remote.log"
        self.repo.write_config({"version": 2, "sources": [{"name": "house-rules", "ref": "main"}],
                                "checks": NO_SPEC})
        # Git is asked for the default URL; the wrapper answers as an unreachable host would, so no network is used.
        path = self.racing_git("ls-remote", f'printf "%s\\n" "$@" > {shlex.quote(str(log))}; '
                                            "echo 'fatal: offline' >&2; exit 128")
        proc, report = self.repo.report("run", "--stage", "pre-commit", env=dict(
            self.repo.env, PATH=path, HOUSE_RULES_CACHE=str(self.repo.path.parent / "default-url-cache")))
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("https://github.com/symbiotic-build/house-rules", log.read_text().splitlines())
        self.assertEqual(report["error"], {
            "reference": None, "cause": f"{NEED}https://github.com/symbiotic-build/house-rules: fatal: offline; "
                                        "run again when online"})

    def test_failed_fetch_keeps_the_previous_branch_record_and_its_commit(self):
        """The remote names a moved main but cannot send it: the run stops, and the cache keeps the last answer."""
        house_rules = self.own_house_rules()
        cache = self.fresh_cache("kept-record-cache")
        self.repo.configure(NO_SPEC)
        proc, _, first = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        age_answer(cache, house_rules.url)  # past the reuse window, so the next run asks the remote
        record = branch_record(cache, house_rules.url).read_text()
        (house_rules.path / "MOVED").write_text("main moved\n")
        moved = house_rules.commit("Move main")
        path = self.racing_git("fetch", "echo 'fatal: the fetch was interrupted' >&2; exit 128")  # ls-remote names it
        proc = self.repo.run("run", "--stage", "pre-commit", env=dict(self.repo.env, PATH=path))
        self.assertEqual((proc.returncode, proc.stderr), (2, (
            f"repository checks: {NEED}{house_rules.url}: the server names {moved} for it but does not send it "
            "(fatal: the fetch was interrupted); run again, or check the server\n")))
        self.assertEqual(branch_record(cache, house_rules.url).read_text(), record)
        self.assertFalse((cache / "revisions" / moved).exists())
        self.assertTrue((cache / "revisions" / first["revision"]).is_dir())

    def test_cache_keeps_each_source_and_branch_apart_under_bounded_names(self):
        cache = self.fresh_cache("layout-cache")
        base = Path(tempfile.mkdtemp(dir=str(self.folder)))
        rules, nested = base / "rules", base / "rules/lock/x"  # the second source's path runs through the first's
        urls = {rules: "file://" + str(rules), nested: "file://" + str(nested)}
        branches = ("release", "release.json/topic", "b" * 251)  # a record file name of 256 bytes once
        for path in (rules, nested):
            git(base, "clone", "-q", str(self.house_rules.path), str(path))
            for branch in branches[:2]:
                git(path, "branch", branch, "main")
            # A 251-byte name has no room for Git's .lock file as a loose reference, so it is written packed.
            git(path, "pack-refs", "--all")
            packed = path / ".git/packed-refs"
            header, *entries = packed.read_text().rstrip("\n").split("\n")  # a name may hold U+2028
            entries.append(f"{self.house_rules.main} refs/heads/{branches[2]}")
            packed.write_text("\n".join([header, *sorted(entries, key=lambda e: e.split(" ", 1)[1])]) + "\n")
        self.repo.configure(NO_SPEC)
        layers = {}
        for path in (rules, nested):
            for branch in branches:
                with self.subTest(source=path.name, branch=branch[:20]):
                    self.repo.reconfigure(url=urls[path], ref=branch)
                    proc, _, layer = self.repo.checked("run", "--stage", "pre-commit")
                    self.assertEqual((proc.returncode, layer["revision"], layer["source"]),
                                     (0, self.house_rules.main, "fetched"), proc.stderr)
                    layers[path, branch] = layer
        self.assertEqual(sorted(p.name for p in (cache / "sources").iterdir()),
                         sorted(sha256_hex(urls[p]) for p in (rules, nested)))
        for path in (rules, nested):
            url = urls[path]
            folder = source_folder(cache, url)
            self.assertEqual(sorted(p.name for p in (folder / "branches").iterdir()),
                             sorted(sha256_hex(b) + ".json" for b in branches))
            for branch in branches:
                self.assertEqual(json.loads(branch_record(cache, url, branch).read_text()),
                                 {"url": url, "branch": branch, "revision": self.house_rules.main,
                                  "fetched": layers[path, branch]["fetched"]})

    def test_branch_whose_name_holds_a_unicode_line_separator_resolves(self):
        branch = "release\u2028next"
        git(self.house_rules.path, "branch", branch, "main")
        self.fresh_cache("separator-cache")
        self.repo.ref = branch
        self.repo.configure(NO_SPEC)
        proc, _, layer = self.repo.checked("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, layer["ref"], layer["revision"], layer["source"]),
                         (0, branch, self.house_rules.main, "fetched"), proc.stderr)

    def test_link_that_exec_applied_to_another_configuration_stops_prepare(self):
        """exec links the House Rules layer of the working tree's configuration; prepare reads the staged one, which
        names another source, so the link cannot follow it there and prepare stops instead of resolving it."""
        self.repo.configure(NO_SPEC)
        self.repo.write("house-rules.json", json.dumps(dict(self.repo.config, sources=[
            {"name": "house-rules", "url": OFFLINE, "ref": "main"}])))  # in the working tree only
        proc = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/house_rules.py"), "exec", RUNNER, "prepare"],
                              cwd=str(self.repo.path), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env=dict(self.repo.env, HOUSE_RULES_LINK=str(self.house_rules.path)))
        self.assertEqual((proc.returncode, proc.stdout), (2, ""), proc.stderr)
        warning, failure = proc.stderr.splitlines()
        self.assertTrue(warning.startswith(f"warning: LINKED house-rules -> {self.house_rules.path} at "), warning)
        self.assertEqual(failure, "repository checks: the configuration changed during the run; run again")

    def test_failure_line_keeps_a_quoted_repair_whole_when_a_path_holds_a_separator(self):
        revision = self.house_rules.variant("Require an interpreter that does not exist", self.IMPOSSIBLE_RUNTIME)
        cache = self.fresh_cache("house; cache")
        self.repo.spec()
        self.repo.configure()
        env = dict(self.repo.env, HOUSE_RULES_REVISION=revision)
        self.assertEqual(self.repo.run("run", "--stage", "pre-commit", env=env).returncode, 2)  # caches the revision
        runner = cache / "revisions" / revision / RUNNER  # a runner whose path holds "; "
        proc, report = self.repo.report("run", "--stage", "pre-commit", script=runner, env=env)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        prepare = shlex.join([sys.executable, str(runner), "prepare"])
        self.assertEqual(report["error"]["cause"],  # the whole line: the quoted command holds "; " and stays whole
                         "no supported interpreter for the spec checker: it needs CPython >=3.98,<3.99 on PATH; "
                         f"install one, then run `{prepare}`")

    def test_missing_tar_is_a_preparation_failure(self):
        tools = self.repo.path.parent / "tools"
        tools.mkdir()
        os.symlink(shutil.which("git"), str(tools / "git"))
        self.repo.configure()
        proc = self.repo.run("run", "--stage", "pre-commit", env=dict(
            self.repo.env, PATH=str(tools), HOUSE_RULES_CACHE=str(self.repo.path.parent / "tarless-cache")))
        self.assertEqual((proc.returncode, proc.stderr), (2, (
            "repository checks: house-rules: cannot start tar (No such file or directory); install tar and run again\n")))

    def test_preparation_failures_exit_2_with_cause_and_repair(self):
        self.repo.configure()
        fresh = lambda name: str(self.repo.path.parent / name)
        url = self.house_rules.url
        cases = [
            ("offline before main was ever fetched", OFFLINE, "main", {"HOUSE_RULES_CACHE": fresh("cache-1")},
             [f"repository checks: {NEED}{OFFLINE}: fatal: ", "; run again when online\n"]),
            ("invalid override", url, "main", {"HOUSE_RULES_REVISION": "abc1234"},
             ["repository checks: house-rules: HOUSE_RULES_REVISION='abc1234' is not a full commit identity; set a "
              "full commit or unset it\n"]),
            ("override that the URL lacks", url, "main", {"HOUSE_RULES_REVISION": "1" * 40},
             [f"repository checks: house-rules: house-rules commit {'1' * 40}, which HOUSE_RULES_REVISION requires, "
              f"cannot be downloaded from {url}: the server has no commit {'1' * 40} (fatal: ",
              "); set HOUSE_RULES_REVISION to a commit of that source, or unset it\n"]),
            ("commit ref that the URL lacks", url, "2" * 40, {"HOUSE_RULES_CACHE": fresh("cache-3")},
             [f"repository checks: house-rules: house-rules commit {'2' * 40}, which this repository requires, "
              f"cannot be downloaded from {url}: the server has no commit {'2' * 40} (fatal: ",
              "); check the ref in house-rules.json\n"]),
            ("branch that the URL lacks", url, "no-such-branch", {"HOUSE_RULES_CACHE": fresh("cache-4")},
             [f"repository checks: house-rules: house-rules branch no-such-branch, which this repository requires, "
              f"cannot be downloaded from {url}: the server has no branch no-such-branch; check the ref in "
              "house-rules.json\n"]),
        ]
        for name, url, ref, extra, parts in cases:
            with self.subTest(name):
                self.repo.reconfigure(url=url, ref=ref)
                self.assertPreparationFailure(self.repo.run("run", "--stage", "pre-commit",
                                                            env=dict(self.repo.env, **extra)), *parts)

    def test_no_supported_interpreter_for_the_spec_checker_is_a_preparation_failure(self):
        # A spec checker that asks for a CPython no machine has, so the case runs on every image.
        revision = self.house_rules.variant("Require an interpreter that does not exist", self.IMPOSSIBLE_RUNTIME)
        tools = self.repo.path.parent / "tools"
        tools.mkdir()
        for name in ("git", "tar"):
            os.symlink(shutil.which(name), str(tools / name))
        self.repo.spec()
        self.repo.configure()
        proc = self.repo.run("run", "--stage", "pre-commit",
                             env=dict(self.repo.env, PATH=str(tools), HOUSE_RULES_REVISION=revision))
        self.assertPreparationFailure(proc, "no supported interpreter for the spec checker",
                                      "install one, then run `", " prepare`")


    def test_outside_attributes_never_drop_files_from_the_cached_revision(self):
        """A personal attributes file or a template's info/attributes that marks the spec checker export-ignore
        leaves the cached House Rules tree whole."""
        outside = self.repo.path.parent / "outside-attributes"
        (outside / "template/info").mkdir(parents=True)
        rule = "skills/spec-writing/scripts/spec_docs.py export-ignore\n"
        (outside / "attributes").write_text(rule)
        (outside / "template/info/attributes").write_text(rule)
        (outside / "global").write_text(f"[core]\n\tattributesFile = {outside / 'attributes'}\n")
        self.repo.configure(NO_SPEC)
        env = dict(self.repo.env, GIT_CONFIG_GLOBAL=str(outside / "global"), GIT_TEMPLATE_DIR=str(outside / "template"),
                   HOUSE_RULES_CACHE=str(outside / "cache"))
        proc = self.repo.run("prepare", env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        tree = outside / "cache/revisions" / self.repo.main
        self.assertTrue((tree / RUNNER).is_file())
        self.assertTrue((tree / "skills/spec-writing/scripts/spec_docs.py").is_file())


class LayerTest(RunnerCase):
    """Custom source layers and profiles after House Rules: each one adds or changes checks."""

    def team_rules(self, ruleset, files):
        """A rules repository of this case with `ruleset` as its ruleset.json and `files`; return (URL, commit)."""
        path = Path(tempfile.mkdtemp(dir=str(self.folder))) / "team-rules"
        path.mkdir()
        (path / "ruleset.json").write_text(json.dumps(ruleset, indent=2) + "\n")
        for name, content in files.items():
            (path / name).write_text(content)
        git(path, "init", "-q", "-b", "main")
        git(path, "add", ".")
        git(path, "commit", "-q", "-m", "Team rules")
        return "file://" + str(path), git(path, "rev-parse", "HEAD")

    def test_custom_layer_check_runs_from_its_tree_and_a_profile_changes_it(self):
        lint = {"enabled": True, "enforced": True, "scope": "tree", "stages": ["ci"], "paths": ["**"], "requires": [],
                "run": ["sh", "{layer}/lint.sh", "{snapshot}"], "fix": "Fix the team finding."}
        strict = {"checks": {"team-lint": {"stages": ["pre-commit", "ci"],
                                           "reason": "Strict repositories lint every commit."}}}
        url, commit = self.team_rules({"version": 1, "checks": {"team-lint": lint}, "profiles": {"strict": strict}},
                                      {"lint.sh": "echo team lint ran\n"})
        self.repo.write_config({"version": 2, "profiles": ["strict"], "checks": NO_SPEC, "sources": [
            {"name": "house-rules", "url": self.repo.url, "ref": "main"}, {"name": "team-rules", "url": url, "ref": "main"}]})
        proc, entry = self.repo.snapshot("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, entry["result"]), (0, "pass"), proc.stderr)
        resolution = entry["resolution"]
        self.assertEqual([(layer["name"], layer["revision"]) for layer in resolution["layers"]],
                         [("house-rules", self.repo.main), ("team-rules", commit)])
        self.assertEqual(resolution["profiles"], ["strict"])
        team = {c["id"]: c for c in entry["checks"]}["team-lint"]
        script = str(self.cache / "revisions" / commit / "lint.sh")  # {layer}: the tree of the layer that defined run
        self.assertEqual((team["layer"], team["status"], team["command"], team["output"]),
                         ("team-rules", "pass", ["sh", script, entry["snapshot"]], "team lint ran\n"))
        self.assertEqual(entry["settings"], [
            {"key": "checks.team-lint", "value": lint, "layer": "team-rules", "replaces": None, "reason": None},
            {"key": "checks.team-lint.stages", "value": ["pre-commit", "ci"], "layer": "team-rules/strict",
             "replaces": "team-rules", "reason": "Strict repositories lint every commit."},
            {"key": "checks.spec-docs.enabled", "value": False, "layer": "repository", "replaces": "house-rules",
             "reason": "No specifications in this fixture."}])
        text = self.repo.run("run", "--stage", "pre-commit")
        self.assertEqual(text.returncode, 0, text.stderr)
        answer = r" \((?:reused, )?fetched " + TIME + r"\)"
        self.assertLines(text.stdout, [
            *self.repo.header("repository checks: pre-commit on the staged index"),
            re.escape(f"house-rules: layer team-rules  {url} ref main -> {commit}") + answer,
            re.escape("house-rules: profiles strict"),
            "PASS  whitespace   " + DURATION, VERSION,
            "PASS  team-lint    " + DURATION, VERSION, re.escape("      team lint ran"),
            re.escape("SKIP  spec-docs    disabled: No specifications in this fixture."),
            "settings:",
            re.escape("  checks.team-lint = " + json.dumps(lint, separators=(", ", ": ")) + "  from team-rules"),
            re.escape('  checks.team-lint.stages = ["pre-commit", "ci"]  from team-rules/strict; replaces team-rules '
                      "(reason: Strict repositories lint every commit.)"),
            re.escape("  checks.spec-docs.enabled = false  from repository; replaces house-rules "
                      "(reason: No specifications in this fixture.)"),
            re.escape("All 2 selected checks passed; 1 skipped.")])

    def test_layer_named_repository_runs_its_check_from_its_own_tree(self):
        lint = {"run": ["sh", "{layer}/check.sh", "{snapshot}"], "stages": ["ci"], "paths": ["**"], "fix": "Fix it."}
        url, commit = self.team_rules({"version": 1, "checks": {"team-lint": lint}}, {"check.sh": "exit 1\n"})
        self.repo.write("check.sh", "exit 0\n")  # the repository's own file of the same name passes
        self.repo.write_config({"version": 2, "checks": NO_SPEC, "sources": [
            {"name": "house-rules", "url": self.repo.url, "ref": "main"}, {"name": "repository", "url": url, "ref": "main"}]})
        self.repo.stage("check.sh")
        proc, entry = self.repo.snapshot("run", "--stage", "ci", "--index", "--only", "team-lint")
        team = entry["checks"][0]
        self.assertEqual((proc.returncode, team["status"], team["command"][1]),
                         (1, "fail", str(self.cache / "revisions" / commit / "check.sh")), proc.stderr)

    def test_ruleset_text_that_cannot_be_printed_is_a_configuration_error(self):
        lint = {"run": ["lint", "\ud800", "{snapshot}"], "stages": ["ci"], "paths": ["**"], "fix": "Fix it."}
        url, _ = self.team_rules({"version": 1, "checks": {"team-lint": lint}}, {})
        self.repo.write_config({"version": 2, "checks": NO_SPEC, "sources": [
            {"name": "house-rules", "url": self.repo.url, "ref": "main"}, {"name": "team-rules", "url": url, "ref": "main"}]})
        cause = "house-rules: team-rules ruleset.json: the file holds text that cannot be printed or passed to a program"
        proc, report = self.repo.report("run", "--stage", "ci", "--index")
        self.assertEqual((proc.returncode, report["error"]["cause"]), (2, cause), proc.stderr)
        with self.subTest("a key that cannot be printed, which a field check would repeat"):
            url, _ = self.team_rules({"version": 1, "\ud800": True}, {})
            self.repo.write_config(dict(self.repo.config, sources=[self.repo.config["sources"][0],
                                                                   {"name": "team-rules", "url": url, "ref": "main"}]))
            proc = self.repo.run("run", "--stage", "ci", "--index")
            self.assertEqual((proc.returncode, proc.stderr), (2, f"repository checks: {cause}\n"))

    def test_profile_that_no_layer_defines_stops_the_run(self):
        self.repo.configure(NO_SPEC, profiles=["haskell"])
        proc = self.repo.run("run", "--stage", "pre-commit")
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (2, "", (
            "repository checks: house-rules: profile haskell is defined by no layer (house-rules)\n")))


class StatusTest(RunnerCase):
    def test_status_prints_the_effective_configuration_and_cache_state(self):
        cache = self.repo.path.parent / "status-cache"
        self.repo.env["HOUSE_RULES_CACHE"] = str(cache)
        self.repo.spec()
        self.repo.configure({"spec-docs": {"stages": ["pre-push", "ci"], "reason": "Slow corpus."},
                             "lint": check(["git", "--version"], ["ci"])},
                            budgets={"pre-push": {"seconds": 30, "reason": "Large pushes."}})
        prepare = shlex.join([sys.executable, str(SCRIPT), "prepare"])
        lint = json.dumps(self.repo.config["checks"]["lint"], separators=(", ", ": "))
        configuration = ["pre-commit: whitespace", "pre-push: spec-docs", "ci: whitespace, spec-docs, lint", "settings:",
                         '  checks.spec-docs.stages = ["pre-push", "ci"]  from repository; replaces house-rules '
                         "(reason: Slow corpus.)",
                         f"  checks.lint = {lint}  from repository (reason: A synthetic repository check.)",
                         '  budgets.pre-push = {"seconds": 30, "reason": "Large pushes."}  from repository '
                         "(reason: Large pushes.)"]
        revision = cache / "revisions" / self.repo.main
        before = self.repo.run("status")  # status never fetches, and nothing is cached yet
        self.assertEqual(before.stdout.splitlines(), [
            f"repository checks: {NEED}{self.repo.url}: not asked (status never fetches); run: {prepare}",
            f"checks: unavailable until the layers are in the cache (run: {prepare})"])
        self.assertEqual(self.repo.run("run", "--stage", "ci", "--index", "--only", "whitespace").returncode, 0)
        answered = age_answer(cache, self.repo.url)  # past the reuse window: status uses the last answer, offline
        after = self.repo.run("status").stdout.splitlines()
        self.assertEqual(after[:4], [
            f"warning: not asked (status never fetches); using house-rules main as last answered {answered}, "
            f"{self.repo.main}",
            f"house-rules: repository {self.repo.root}, configuration house-rules.json (index)",
            f"house-rules: layer house-rules {self.repo.url} ref main -> {self.repo.main} (offline, fetched {answered})",
            f"revision: in the cache at {revision}"])
        self.assertRegex(after[4], r"\Aenvironment: spec checker environment not built at " +
                         re.escape(str(cache / "environments")) + r"/[0-9a-f]{64} \(run: " + re.escape(prepare) + r"\)\Z")
        self.assertEqual(after[5:], configuration)

    def test_status_stops_on_a_configuration_error_even_with_layers_cached(self):
        self.repo.configure(NO_SPEC)
        self.assertEqual(self.repo.run("prepare").returncode, 0)
        self.repo.configure(NO_SPEC, profiles=["haskell"])
        proc = self.repo.run("status")
        self.assertEqual((proc.returncode, proc.stdout), (2, ""), proc.stderr)
        self.assertIn("profile haskell is defined by no layer", proc.stderr)

    def test_record_of_another_version_is_ignored(self):
        """Only `house-rules exec` writes the record; the runner ignores one it cannot read or of another version and
        resolves itself."""
        self.repo.configure(NO_SPEC)
        self.assertEqual(self.repo.run("prepare").returncode, 0)
        for value in ("not json", json.dumps([]), json.dumps({"layers": []}), json.dumps({"version": 2, "layers": []})):
            with self.subTest(value=value):
                proc = self.repo.run("status", "--session", env=dict(self.repo.env, HOUSE_RULES_RESOLVED=value))
                self.assertEqual((proc.returncode, proc.stderr), (0, ""), proc.stdout)
                self.assertTrue(proc.stdout.startswith("repository checks: not ready (House Rules "), proc.stdout)

    def test_session_status_line(self):
        install = shlex.join([sys.executable, str(SCRIPT), "install"])
        prepare = shlex.join([sys.executable, str(SCRIPT), "prepare"])
        main = self.repo.main[:7]
        self.repo.env["HOUSE_RULES_CACHE"] = str(self.repo.path.parent / "session-cache")
        hooks = Path(self.repo.root) / ".git/hooks"

        def install_hooks(mode):
            hooks.mkdir(parents=True, exist_ok=True)
            for name in ("pre-commit", "pre-push"):
                (hooks / name).write_text(
                    "#!/bin/sh\n# house-rules:repository-checks:begin\n# house-rules:repository-checks:end\n")
                (hooks / name).chmod(mode)

        # Reused while the answer prepare wrote is younger than the reuse window, offline from it afterwards.
        prepared = re.escape(f"House Rules {main}, ") + "(?:reused|offline)" + re.escape(
            f" branch main of {self.repo.url}, cached ") + TIME
        cases = [
            ("unmanaged repository without configuration", lambda: None, ""),
            ("managed repository without configuration", lambda: self.repo.write(".agents/rules.md", "# Rules\n"),
             re.escape("repository checks: not installed; run `house-rules init`, review and stage house-rules.json "
                       f"(git add house-rules.json), then run: house-rules exec {RUNNER} install\n")),
            ("no hooks and main not fetched yet", lambda: self.repo.configure(NO_SPEC),
             re.escape(f"repository checks: not ready: no hook block in pre-commit, pre-push (run: {install}); "
                       f"{NEED}{self.repo.url}: not asked (status never fetches); run: {prepare}\n")),
            ("hooks installed, main prepared", lambda: (install_hooks(0o755), self.repo.run("prepare")),
             re.escape("repository checks: ready (") + prepared + re.escape(", hooks installed)\n")),
            ("hook files not executable, so Git ignores them", lambda: install_hooks(0o644),
             re.escape("repository checks: not ready (") + prepared + re.escape(
                 f"): hook file pre-commit, pre-push not executable "
                 f"(run: chmod +x {hooks / 'pre-commit'} {hooks / 'pre-push'})\n")),
        ]
        for name, setup, expected in cases:
            with self.subTest(name):
                setup()
                proc = self.repo.run("status", "--session")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertRegex(proc.stdout, r"\A" + expected + r"\Z")


    def test_staged_configuration_that_cannot_be_read_is_a_failure_not_an_absent_file(self):
        """A configuration the index lists but whose blob is missing stops status and prepare with Git's message;
        the session line prints that failure and exits 0."""
        self.repo.configure(NO_SPEC)
        blob = self.repo.git("rev-parse", ":house-rules.json")
        (self.repo.path / ".git/objects" / blob[:2] / blob[2:]).unlink()
        for command in ("status", "prepare"):
            self.assertPreparationFailure(self.repo.run(command), "git cat-file blob failed", "house-rules.json")
        session = self.repo.run("status", "--session")
        self.assertEqual(session.returncode, 0, session.stderr)
        self.assertIn("git cat-file blob failed", session.stdout)


    def test_directory_or_submodule_named_like_the_configuration_is_no_configuration(self):
        """Only a file at exactly house-rules.json is the configuration, as for `run`: a folder of that name or a
        submodule there leaves the repository unadopted for status, the session line and prepare."""
        self.repo.write("house-rules.json/child.txt", "not the configuration\n")
        self.repo.stage("house-rules.json/child.txt")
        submodule = self.repo.commit()  # any commit identity serves as the submodule's commit
        other = Repo(Path(tempfile.mkdtemp(dir=str(self.folder))), self.house_rules, self.cache)
        other.git("update-index", "--add", "--cacheinfo", f"160000,{submodule},house-rules.json")
        for repo in (self.repo, other):
            status = repo.run("status")
            self.assertEqual((status.returncode, status.stdout, status.stderr), (0, (
                "repository checks: no house-rules.json in the index; this repository has not adopted repository "
                "checks\n"), ""))
            self.assertEqual(repo.run("status", "--session").stdout, "")
            self.assertPreparationFailure(repo.run("prepare"), "no house-rules.json in the index; run `house-rules init`, "
                                          "review and stage house-rules.json (git add house-rules.json), then run "
                                          f"`house-rules exec {RUNNER} install`")

    def test_unstaged_configuration_is_reviewed_and_staged_not_initialized_again(self):
        """Right after `house-rules init` the file is in the working tree only; `init` would refuse to run again."""
        self.repo.write(".agents/rules.md", "# Rules\n")
        self.repo.write("house-rules.json", "{}\n")
        self.assertPreparationFailure(self.repo.run("prepare"), (
            "repository checks: no house-rules.json in the index; review house-rules.json and stage it (git add "
            f"house-rules.json), then run `house-rules exec {RUNNER} install`"))
        self.assertEqual(self.repo.run("status", "--session").stdout, (
            "repository checks: not installed; review house-rules.json and stage it (git add house-rules.json), then "
            f"run: house-rules exec {RUNNER} install\n"))


if __name__ == "__main__":
    unittest.main()
