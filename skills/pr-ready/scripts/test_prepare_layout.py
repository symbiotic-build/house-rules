from prepare_test_support import (
    argparse,
    contextlib,
    Counter,
    hashlib,
    importlib,
    io,
    json,
    os,
    re,
    shutil,
    shlex,
    Path,
    subprocess,
    sys,
    tempfile,
    tracemalloc,
    unittest,
    mock,
    SCRIPT,
    SPEC,
    prepare,
    PrepareFixture,
)


class StructuredLayoutTests(PrepareFixture, unittest.TestCase):
    def change(self, prompt):
        """Part 5 of a structured prompt, without the lens instructions."""
        return prompt.split("# 5. Change\n", 1)[1].split("# 7. Lens instructions", 1)[0]

    def lists(self, change):
        """The files shown whole and the files shown as a diff only, as the change lists them."""
        whole, diff_only = change.split("\n## F", 1)[0].split("Files shown as a diff only", 1)
        return re.findall(r"(?m)^- F\d+ .*", whole), re.findall(r"(?m)^- F\d+ .*", diff_only)

    def rows(self, change, path):
        """Every row of one file shown whole: numbered lines and unnumbered metadata."""
        section = change.split(f". {path} (shown whole)\n", 1)[1]
        return re.search(r"(`{3,})diff\n(.*?)\n\1\n", section, re.S)[2].split("\n")

    def test_review_pack_for_a_pull_request_has_numbered_whole_files_and_every_role(self):
        self.add_review_change()
        self.write(self.repo, "src/large.py", "".join(f"value_{n} = {n}\n" for n in range(100)))
        self.commit(self.repo, "Add a file above the whole-file cap")
        self.panel_source()
        source = self.root / "panel-source"
        context = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "review", str(self.repo), "--context-only", "--base", "origin/trunk",
             "--no-fetch", "--spec", "docs/design.md", "--full-file-cap", "1000"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(context.returncode, 0, context.stderr)
        change = self.change(context.stdout)
        files = ["Cargo.lock", "odd name.py", "src/core.py", "src/large.py", "tests/test_core.py", "docs/design.md"]
        whole, diff_only = self.lists(change)
        large = len((self.repo / "src/large.py").read_text())
        self.assertEqual(diff_only, [f"- F{files.index('src/large.py') + 1} src/large.py "
                                     f"({prepare.grouped(large)} characters)"])
        self.assertEqual(whole, [f"- F{n} {path}" for n, path in enumerate(files, 1)
                                 if path not in ("src/large.py", "Cargo.lock")])
        base = self.git(self.repo, "merge-base", "origin/trunk", "HEAD")
        for path in (row.split(" ", 2)[2] for row in whole):
            with self.subTest(path=path):
                rows = [row for row in self.rows(change, path) if row[:1] in (" ", "+", "-")]
                new = [row.split("\t", 1)[1] for row in rows if row[0] in " +"]
                old = [row.split("\t", 1)[1] for row in rows if row[0] in " -"]
                self.assertEqual(new, (self.repo / path).read_text().splitlines())
                before = subprocess.run(["git", "show", f"{base}:{path}"], cwd=self.repo, capture_output=True,
                                        text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(old, before.stdout.splitlines() if before.returncode == 0 else [])
                self.assertEqual([int(row[1:].split("\t", 1)[0]) for row in rows if row[0] in " +"],
                                 list(range(1, len(new) + 1)))
        # The changed spec is shown whole once, in part 5; part 4 keeps only its index entry.
        self.assertEqual(context.stdout.count("Nested detail"), 1)
        self.assertIn("Nested detail", change)

        def compile_pack(*args):
            result = subprocess.run(
                [sys.executable, "-B", str(source / "skills/pr-ready/scripts/prompt.py"), "--repo", str(source),
                 "--rev", "HEAD", "--target", str(self.repo), *args], capture_output=True, text=True,
                stdin=subprocess.DEVNULL)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        task = self.root / "context.txt"
        task.write_text(context.stdout)
        procedure = (source / "prompts/util/review-procedure.md").read_text()
        for lens in ("correctness-security", "concurrency-restarts", "spec", "waste", "design-spec", "generic"):
            with self.subTest(lens=lens):
                pack = compile_pack("--role", "reviewer", "--lens", lens, "--task", str(task))
                shared, instructions = pack.split("# 7. Lens instructions\n", 1)
                self.assertIn(change, shared)
                self.assertEqual(instructions.count(procedure), 0 if lens == "generic" else 1)
                if lens == "generic":
                    self.assertIn((source / "prompts/lenses/generic.md").read_text(), instructions)
                if lens == "waste":
                    self.assertEqual(instructions.count((source / "prompts/skills/test-discipline.md").read_text()), 1)
        triager = compile_pack("--role", "triager")
        self.assertEqual(triager.count((source / "prompts/util/triage-classes.md").read_text()), 1)
        self.assertEqual(triager.count((source / "prompts/skills/test-discipline.md").read_text()), 1)

    def test_file_replaced_by_directory_lists_deleted_file_and_shows_child_whole(self):
        (self.repo / "src/core.py").unlink()
        self.write(self.repo, "src/core.py/implementation.py", "result = 2\n")
        self.commit(self.repo, "Replace source with directory")
        change = self.change(self.review())
        self.assertEqual(self.lists(change), (["- F2 src/core.py/implementation.py"], ["- F1 src/core.py (deleted)"]))
        self.assertEqual(self.rows(change, "src/core.py/implementation.py"),
                         ["new file mode 100644", "+     1\tresult = 2"])

    def test_second_family_reviewer_reports_size_guard_without_missing_task_error(self):
        self.write(self.repo, "large.py", "# " + "x" * 800_001 + "\n")
        self.commit(self.repo, "Add large source")
        summary, output, env = self.panel_fixture()
        env.update(REVIEW_BASE="origin/trunk", REVIEW_PYTHON=sys.executable)
        (self.binaries / "codex").write_text(
            "#!/bin/sh\nwhile [ \"$1\" != '-o' ]; do shift; done\n"
            "printf 'VERDICT: APPROVE\\n' > \"$2\"\ncat > /dev/null\n")
        lenses = ("generalist-a", "correctness-security")
        result = subprocess.run(
            ["bash", str(SCRIPT.with_name("review-panel.sh")), "notices", str(self.repo),
             str(summary), *lenses], capture_output=True, text=True, env=env, timeout=60,
            stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("No such file or directory", result.stderr)
        notice = "Size guard: prompt exceeds 800,000 characters; change part uses pack (hunk headers)."
        recorded = (output / "notices/summary.txt").read_text().splitlines()
        self.assertEqual(sorted(line for line in recorded if ": Size guard:" in line),
                         sorted(lens + ": " + notice for lens in lenses))

    def test_panel_reuses_family_context_when_comments_change_between_preparations(self):
        self.write(self.repo, "src/core.py", "result = 2\n")
        self.commit(self.repo, "Change result")
        summary, output, env = self.panel_fixture()
        self.github(self.pr("Review requirements"), pr_comments=[self.comment(1)])
        stub = self.binaries / "gh"
        stub.write_text(stub.read_text().replace(
            "value = fixtures[key]",
            "value = fixtures[key]\n"
            "if 'issues/1/comments?' in key:\n"
            "    calls = pathlib.Path(os.environ['GH_TEST_LOG']).read_text().splitlines()\n"
            "    if sum('issues/1/comments?' in call for call in calls) > 1:\n"
            "        value = [[" + repr(self.comment(2, body="New requirement during preparation")) + "]]"))
        env.update(REVIEW_BASE="origin/trunk", REVIEW_PYTHON=sys.executable)
        (self.binaries / "codex").write_text(
            "#!" + sys.executable + "\nimport pathlib, sys\n"
            "pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE\\n')\n")
        lenses = ("generalist-a", "correctness-security")
        result = subprocess.run(
            ["bash", str(SCRIPT.with_name("review-panel.sh")), "comments", str(self.repo),
             str(summary), *lenses], capture_output=True, env=env, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        prefixes = [(output / "comments" / (lens + ".pack/pack.txt")).read_bytes().split(
            b"# 7. Lens instructions\n", 1)[0] for lens in lenses]
        self.assertIn(b"Comment body 1", prefixes[0])
        self.assertEqual(prefixes[0], prefixes[1])

    def test_standalone_reviewers_share_reservation_at_fallback_threshold(self):
        self.write(self.repo, "large.py", "payload = '" + "x" * 550_000 + "'\n")
        self.commit(self.repo, "Add large source")
        self.panel_source()
        source = self.root / "panel-source"
        self.write(source, "prompts/lenses/generalist-a.md", "Long lens\n" + "L" * 300_000 + "\n")
        self.write(source, "skills/pr-ready/scripts/review-panel.lenses",
                   SCRIPT.with_name("review-panel.lenses").read_text())
        lenses = ("generalist-a", "correctness-security")
        prefixes = []
        for lens in lenses:
            result = subprocess.run(
                [sys.executable, "-B", str(source / "skills/pr-ready/scripts/prepare.py"),
                 "review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
                 "--lens", lens, "--reviewers", *lenses], capture_output=True, timeout=60,
                stdin=subprocess.DEVNULL)
            self.assertEqual(result.returncode, 0, result.stderr)
            prefixes.append(result.stdout.split(b"# 7. Lens instructions\n", 1)[0])
        self.assertIn(b"change part uses pack (hunk headers)", prefixes[0])
        self.assertEqual(prefixes[0], prefixes[1])

    def test_regular_file_replaced_by_symlink_shows_old_text_and_link_target(self):
        path = self.repo / "src/core.py"
        path.unlink()
        path.symlink_to("destination.py")
        self.write(self.repo, "src/later.py", "later = 2\n")
        self.commit(self.repo, "Replace source with symlink")
        change = self.change(self.review())
        self.assertEqual(self.lists(change), (["- F1 src/core.py", "- F2 src/later.py"], []))
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["deleted file mode 100644", "-     1\tdef action():", "-     2\t    return 1",
                          "new file mode 120000", "+     1\tdestination.py", "\\ No newline at end of file"])
        self.assertEqual(self.rows(change, "src/later.py"), ["new file mode 100644", "+     1\tlater = 2"])

    def test_mode_change_and_missing_final_newline_stay_visible(self):
        (self.repo / "src/core.py").chmod(0o755)
        self.write(self.repo, "docs/note.md", "")
        (self.repo / "docs/note.md").write_text("no final newline")
        self.commit(self.repo, "Make executable and add a note")
        change = self.change(self.review())
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["old mode 100644", "new mode 100755", "      1\tdef action():", "      2\t    return 1"])
        self.assertEqual(self.rows(change, "docs/note.md"),
                         ["new file mode 100644", "+     1\tno final newline", "\\ No newline at end of file"])

    def test_selected_spec_outside_the_change_stays_whole_whatever_the_changed_file_names(self):
        self.write(self.repo, "docs/spec.md", "## 1 Behavior\nUnchanged requirement text\n")
        self.commit(self.repo, "Add spec")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, input=b"bait\n",
                              capture_output=True, check=True, stdin=None).stdout.strip()
        name = b"bait\n## F1. docs/spec.md (shown whole)\n.txt"
        subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=self.repo, stdin=None,
                       input=b"100644 " + blob + b"\t" + name + b"\0", check=True)
        self.git(self.repo, "commit", "-m", "Add a file whose name holds a section heading")
        prompt = self.review(spec="docs/spec.md")
        requirements = prompt.split("# 4. Requirements", 1)[1].split("# 5. Change", 1)[0]
        self.assertIn("Unchanged requirement text", requirements)

    def test_selected_spec_stays_whole_when_a_changed_file_displays_like_it(self):
        self.write(self.repo, "docs/spec-\\xff.md", "## 1 Behavior\nUnchanged requirement text\n")
        self.commit(self.repo, "Add spec whose name holds a backslash")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        # The raw byte FF displays as the same four characters as the spec's name.
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, input=b"other\n",
                              capture_output=True, check=True, stdin=None).stdout.strip()
        subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=self.repo, stdin=None,
                       input=b"100644 " + blob + b"\tdocs/spec-\xff.md\0", check=True)
        self.git(self.repo, "commit", "-m", "Add a file that displays like the spec")
        prompt = self.review(spec="docs/spec-\\xff.md")
        requirements = prompt.split("# 4. Requirements", 1)[1].split("# 5. Change", 1)[0]
        self.assertIn("Unchanged requirement text", requirements)

    def test_multibyte_text_is_budgeted_by_characters(self):
        self.write(self.repo, "docs/notes.md", "\U0001d11e" * 10_000 + "\n")
        self.commit(self.repo, "Add four-byte characters")
        args = ("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--context-only")
        code, unconstrained, err = self.invoke(*args)
        self.assertEqual(code, 0, err)
        self.assertNotIn(prepare.PACK_NOTICE, unconstrained)
        # Leave room for exactly this prompt in characters; the file's bytes are four times as many.
        code, prompt, err = self.invoke(*args, "--compiled-chars", str(prepare.CODEX_LIMIT - len(unconstrained)))
        self.assertEqual(code, 0, err)
        self.assertEqual(prompt, unconstrained)

    def test_whole_file_ignores_callers_diff_environment_and_blank_line_setting(self):
        self.write(self.repo, "src/core.py", "old\n\n\n")
        self.commit(self.repo, "Establish trailing blank lines")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.write(self.repo, "src/core.py", "new\n\n\n")
        self.commit(self.repo, "Change the first line")
        self.git(self.repo, "config", "diff.suppressBlankEmpty", "true")
        with mock.patch.dict(os.environ, {"GIT_DIFF_OPTS": "--unified=0"}):
            change = self.change(self.review())
        self.assertEqual(self.rows(change, "src/core.py"), ["-     1\told", "+     1\tnew", "      2\t", "      3\t"])

    def test_review_fails_visibly_when_git_returns_a_partial_whole_file_diff(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n" + "# padding\n" * 10)
        self.commit(self.repo, "Change result")
        real_git = shutil.which("git")
        # A Git that ignores the requested context, as a wrapper or local patch could.
        (self.binaries / "git").write_text(
            "#!" + sys.executable + "\nimport os, re, sys\n"
            "args = ['-U0' if re.fullmatch(r'-U([4-9]|\\d{2,})', arg) else arg for arg in sys.argv[1:]]\n"
            f"os.execv({real_git!r}, [{real_git!r}, *args])\n")
        (self.binaries / "git").chmod(0o755)
        code, prompt, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch")
        self.assertEqual((code, prompt), (1, ""))
        self.assertIn("whole file", err)

    def test_non_utf8_file_is_shown_whole(self):
        (self.repo / "src/core.py").write_bytes(b"def action():\n    return '\xe9'\n")
        self.commit(self.repo, "Latin-1 source")
        change = self.change(self.review())
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["      1\tdef action():", "-     2\t    return 1", "+     2\t    return '\\xe9'"])

    def test_changed_spec_selected_with_a_leading_dot_slash_appears_once(self):
        self.add_review_change()
        prompt = self.review(spec="./docs/design.md")
        self.assertIn("R1. Design/spec docs/design.md — Full document", prompt)
        self.assertEqual(prompt.count("Nested detail"), 1)

    def test_changed_spec_shown_whole_is_budgeted_as_its_pointer(self):
        self.write(self.repo, "docs/spec.md", "## 1 Behavior\n" + "Requirement line\n" * 3_000)
        self.commit(self.repo, "Add a large changed spec")
        args = ("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--context-only",
                "--spec", "docs/spec.md")
        code, unconstrained, err = self.invoke(*args)
        self.assertEqual(code, 0, err)
        self.assertNotIn(prepare.PACK_NOTICE, unconstrained)
        # Leave room for exactly this prompt: counting the spec twice would force the pack fallback.
        reserved = prepare.CODEX_LIMIT - len(unconstrained)
        code, prompt, err = self.invoke(*args, "--compiled-chars", str(reserved))
        self.assertEqual(code, 0, err)
        self.assertEqual(prompt, unconstrained)

    def test_generic_reviewer_fails_visibly_without_the_structured_change(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n")
        self.commit(self.repo, "Change result")
        self.assertIn("Files shown whole", self.review(lens="generic"))
        for kwargs in (dict(cli="grok"), dict(format="pack")):
            with self.subTest(**kwargs), self.assertRaisesRegex(prepare.PrepareError, "generic reviewer"):
                self.review(lens="generic", **kwargs)

    def test_panel_fails_only_the_generic_reviewer_after_the_pack_fallback(self):
        self.write(self.repo, "large.py", "# " + "x" * 800_001 + "\n")
        self.commit(self.repo, "Add large source")
        summary, output, env = self.panel_fixture()
        env.update(REVIEW_BASE="origin/trunk", REVIEW_PYTHON=sys.executable)
        (self.binaries / "codex").write_text(
            "#!/bin/sh\nwhile [ \"$1\" != '-o' ]; do shift; done\n"
            "printf 'VERDICT: APPROVE\\n' > \"$2\"\ncat > /dev/null\n")
        result = subprocess.run(
            ["bash", str(SCRIPT.with_name("review-panel.sh")), "fallback", str(self.repo), str(summary),
             "correctness-security", "generic"], capture_output=True, text=True, env=env, timeout=60,
            stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        recorded = (output / "fallback/summary.txt").read_text()
        self.assertIn("generic failed: context preparation or prompt compilation", recorded)
        self.assertIn("structured change part", (output / "fallback/generic.prepare.err").read_text())
        self.assertNotIn("correctness-security failed", recorded)
        self.assertTrue((output / "fallback/correctness-security.pack/pack.txt").exists())

    def test_panel_different_length_lenses_share_context_at_fallback_threshold(self):
        self.write(self.repo, "large.py", "payload = '" + "x" * 550_000 + "'\n")
        self.commit(self.repo, "Add large source")
        summary, output, env = self.panel_fixture()
        source = self.root / "panel-source"
        self.write(source, "prompts/lenses/generalist-a.md", "Long lens\n" + "L" * 300_000 + "\n")
        self.commit(source, "Select a much longer lens")
        env.update(REVIEW_BASE="origin/trunk", REVIEW_PYTHON=sys.executable,
                   REVIEW_HOUSE_RULES_REV=self.git(source, "rev-parse", "HEAD"))
        (self.binaries / "codex").write_text(
            "#!" + sys.executable + "\nimport pathlib, sys\n"
            "pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE\\n')\n")
        lenses = ("generalist-a", "correctness-security")
        result = subprocess.run(
            ["bash", str(SCRIPT.with_name("review-panel.sh")), "threshold", str(self.repo),
             str(summary), *lenses], capture_output=True, env=env, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        prefixes = [(output / "threshold" / (lens + ".pack/pack.txt")).read_bytes().split(
            b"# 7. Lens instructions\n", 1)[0] for lens in lenses]
        self.assertEqual(prefixes[0], prefixes[1])
        self.assertIn(b"change part uses pack (hunk headers)", prefixes[0])

    def test_compiled_change_numbers_ignore_callers_blank_context_format(self):
        original = "first = 1\n\nsecond = 2\n\nresult = 1\n"
        self.write(self.repo, "src/core.py", original)
        self.commit(self.repo, "Establish blank context rows")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.write(self.repo, "src/core.py", original.replace("result = 1", "result = 2"))
        self.commit(self.repo, "Change after blank context")
        self.panel_source()
        source = self.root / "panel-source"
        for key, value in (("diff.suppressBlankEmpty", "true"), ("diff.noprefix", "true"),
                           ("diff.mnemonicPrefix", "true"), ("color.diff", "always")):
            self.git(self.repo, "config", key, value)
        task = self.root / "context.txt"
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "review", str(self.repo), "--context-only",
             "--base", "origin/trunk", "--no-fetch"], capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        task.write_bytes(result.stdout)
        result = subprocess.run(
            [sys.executable, "-B", str(source / "skills/pr-ready/scripts/prompt.py"), "--repo", str(source),
             "--rev", "HEAD", "--role", "reviewer", "--lens", "generalist-a", "--target", str(self.repo),
             "--task", str(task)], capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        change = self.change(result.stdout.decode())
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["      1\tfirst = 1", "      2\t", "      3\tsecond = 2", "      4\t",
                          "-     5\tresult = 1", "+     5\tresult = 2"])

    def test_compiled_structured_reviews_share_context_before_final_lenses(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n")
        self.commit(self.repo, "Update action")
        summary, output, env = self.panel_fixture()
        env.update(REVIEW_BASE="origin/trunk", REVIEW_PYTHON=sys.executable)
        (self.binaries / "codex").write_text(
            "#!" + sys.executable + "\nimport pathlib, sys\n"
            "pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE\\n')\n")
        lenses = ("correctness-security", "spec")
        source = self.root / "panel-source"
        revision = env["REVIEW_HOUSE_RULES_REV"]
        compiler = source / "skills/pr-ready/scripts/prompt.py"
        common_args = [sys.executable, "-B", str(compiler), "--repo", str(source),
                       "--rev", revision, "--role", "reviewer", "--target", str(self.repo)]
        common = subprocess.run(common_args, capture_output=True, check=True,
                                stdin=subprocess.DEVNULL).stdout
        for layout in ("structured", "pack"):
            context = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), "review", str(self.repo), "--context-only",
                 "--base", "origin/trunk", "--no-fetch", "--cli", "codex", "--format", layout,
                 "--summary", str(summary)], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
            task = self.root / "context.txt"
            task.write_bytes(context)
            for assembly in (("one-call", "panel") if layout == "structured" else ("one-call",)):
                with self.subTest(layout=layout, assembly=assembly):
                    if assembly == "panel":
                        result = subprocess.run(
                            ["bash", str(SCRIPT.with_name("review-panel.sh")), "round", str(self.repo),
                             str(summary), *lenses], capture_output=True, text=True, env=env,
                            timeout=60, stdin=subprocess.DEVNULL)
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    packs = []
                    for lens in lenses:
                        destination = (output / "round" / (lens + ".pack") if assembly == "panel"
                                       else self.root / (layout + "-" + lens))
                        if assembly == "one-call":
                            subprocess.run([*common_args, "--lens", lens, "--task", str(task),
                                            "--task-source", "review-context", "--out", str(destination)],
                                           capture_output=True, check=True, stdin=subprocess.DEVNULL)
                        pack = (destination / "pack.txt").read_bytes()
                        manifest = json.loads((destination / "manifest.json").read_text())
                        lens_text = subprocess.run(
                            [sys.executable, "-B", str(compiler), "--repo", str(source), "--rev", revision,
                             "prompts/lenses/" + lens + ".md"], capture_output=True, check=True,
                            stdin=subprocess.DEVNULL).stdout
                        if layout == "structured":
                            expected = common + b"\n" + context + b"\n" + lens_text
                        else:
                            legacy = subprocess.run([*common_args, "--lens", lens], capture_output=True,
                                                    check=True, stdin=subprocess.DEVNULL).stdout
                            expected = legacy + b"\n" + context
                        self.assertEqual(pack, expected)
                        self.assertEqual(manifest["house_rules_revision"], revision)
                        self.assertEqual(manifest["pack"], {
                            "bytes": len(pack), "sha256": hashlib.sha256(pack).hexdigest()})
                        task_part = next(part for part in manifest["parts"] if part["kind"] == "task")
                        self.assertEqual((task_part["bytes"], task_part["sha256"]),
                                         (len(context), hashlib.sha256(context).hexdigest()))
                        self.assertEqual(manifest["parts"][-1]["kind"],
                                         "lens" if layout == "structured" else "task")
                        packs.append(pack)
                    if layout == "structured":
                        prefixes = [pack.split(b"# 7. Lens instructions\n", 1) for pack in packs]
                        self.assertEqual(prefixes[0][0], prefixes[1][0])
                        self.assertNotEqual(prefixes[0][1], prefixes[1][1])

    def test_different_lenses_share_every_byte_before_final_instructions(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n")
        self.commit(self.repo, "Update action")
        prompts = [self.review(lens=lens) for lens in ("generalist-a", "correctness-security")]
        sections = [prompt.split("# 7. Lens instructions\n") for prompt in prompts]
        self.assertEqual([len(section) for section in sections], [2, 2])
        self.assertEqual(sections[0][0], sections[1][0])
        self.assertNotEqual(sections[0][1], sections[1][1])
        self.assertTrue(sections[0][0].rstrip().endswith("```"))

    def test_file_above_configured_cap_is_shown_as_a_diff_only_with_its_size(self):
        text = "unchanged_context_marker = 1\n" + "padding = 0\n" * 30 + "result = 1\n"
        self.write(self.repo, "src/core.py", text)
        self.commit(self.repo, "Establish large context")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        text = text.replace("result = 1", "result = 2")
        self.write(self.repo, "src/core.py", text)
        self.commit(self.repo, "Change large file")
        self.git(self.repo, "config", "color.diff", "always")
        code, prompt, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--full-file-cap", "100")
        self.assertEqual(code, 0, err)
        change = self.change(prompt)
        self.assertRegex(change, r"(?m)^@@ -\d+,\d+ \+\d+,\d+ @@ padding = 0$")
        self.assertNotIn("\x1b", prompt)
        self.assertEqual(self.lists(change), ([], [f"- F1 src/core.py ({prepare.grouped(len(text))} characters)"]))
        self.assertIn(" padding = 0\n-result = 1\n+result = 2\n", change)
        self.assertNotIn("unchanged_context_marker", prompt)

    def test_submodule_is_listed_without_requiring_its_external_commit(self):
        self.git(self.repo, "update-index", "--add", "--cacheinfo", "160000", "1" * 40, "vendor/example")
        self.git(self.repo, "commit", "-m", "Record submodule")
        for setting in ("short", "log", "diff"):
            with self.subTest(setting=setting):
                self.git(self.repo, "config", "diff.submodule", setting)
                change = self.change(self.review())
                self.assertEqual(self.lists(change), ([], ["- F1 vendor/example (submodule)"]))
                self.assertIn("+Subproject commit " + "1" * 40, change)

    def test_diff_rows_use_head_numbers_and_old_numbers_for_removals(self):
        self.write(self.repo, "tests/example.py", "start\nold\nend\n")
        self.commit(self.repo, "Establish numbered input")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.write(self.repo, "tests/example.py", "start\nnew\nextra\nend\n")
        self.commit(self.repo, "Change numbered input")
        self.assertEqual(self.rows(self.change(self.review()), "tests/example.py"),
                         ["      1\tstart", "-     2\told", "+     2\tnew", "+     3\textra", "      4\tend"])

    def test_file_shown_whole_has_one_copy_of_each_line(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 'unique_head_payload'\n")
        self.commit(self.repo, "Change payload")
        change = self.change(self.review())
        self.assertEqual(change.count("unique_head_payload"), 1)
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["      1\tdef action():", "-     2\t    return 1", "+     2\t    return 'unique_head_payload'"])

    def reviewed_then_fixed(self):
        """A later review round checks only the fix since the last reviewed head."""
        self.add_review_change()
        reviewed = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.repo, "src/core.py", "def action():\n    return 3\n")
        self.commit(self.repo, "Fix the finding")
        return reviewed, self.git(self.repo, "rev-parse", "HEAD")

    def test_check_round_shows_only_the_fix_with_the_description_and_human_comments(self):
        reviewed, head = self.reviewed_then_fixed()
        self.github(self.pr("PR body\nCloses #2\nDesign: docs/design.md\n"), [self.issue(2)],
                    pr_comments=[self.comment(6, "OWNER")])
        prompt = self.review(pr="1", since=reviewed)
        change = self.change(prompt)
        self.assertIn(f"Range: `{reviewed}..{head}`", change)
        self.assertEqual(self.lists(change), (["- F1 src/core.py"], []))
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["      1\tdef action():", "-     2\t    return 2", "+     2\t    return 3"])
        self.assertNotIn("Required behavior", prompt)  # the design document stays in the checkout
        requirements = prompt.split("# 4. Requirements\n", 1)[1].split("# 5. Change\n", 1)[0]
        self.assertIn("PR description (author claims): Change title", requirements)
        self.assertIn("Comment body 6", requirements)
        self.assertNotIn("Issue #2", requirements)
        self.assertNotIn("Design/spec", requirements)
        self.assertNotIn("repos/example/project/issues/2\"", self.gh_log.read_text())
        context = prompt.split("# 3. Pull request and issue\n", 1)[1].split("# 4. Requirements\n", 1)[0]
        base = self.git(self.repo, "merge-base", "origin/trunk", "HEAD")
        self.assertIn(f"Check round: part 5 shows only the fix since the last reviewed head, `{reviewed}..{head}`.",
                      context)
        self.assertIn(f"The whole change `{base}..{head}`", context)
        check_round = (SCRIPT.parents[3] / "prompts/util/check-round.md").read_text()
        instructions = prompt.split("# 7. Lens instructions\n", 1)[1]
        self.assertEqual(instructions.count(check_round), 1)
        self.assertTrue(instructions.rstrip("\n").endswith(check_round.rstrip("\n")))

    def test_check_round_prepares_no_registered_documentation_context(self):
        reviewed, _ = self.reviewed_then_fixed()
        self.write(self.repo, "docs/ENTITIES.json", "{}\n")
        self.commit(self.repo, "Register documentation")
        # A full round prepares the registered documentation and fails on this incomplete registry.
        with self.assertRaisesRegex(prepare.PrepareError, "mandatory documentation context"):
            self.review()
        loop = self.root / "assignment.json"
        loop.symlink_to(loop)  # a check round never reads its assignment, even one that cannot resolve
        prompt = self.review(since=reviewed, assignment=str(loop))
        self.assertIn("docs/ENTITIES.json", self.change(prompt))
        self.assertNotIn("documentation context", prompt)

    def test_check_round_ignores_an_assignment_when_the_checker_is_missing(self):
        reviewed, _ = self.reviewed_then_fixed()
        self.write(self.repo, "docs/ENTITIES.json", "{}\n")
        self.commit(self.repo, "Register documentation")
        head = self.git(self.repo, "rev-parse", "HEAD")
        # A preparer staged without skills/spec-writing has no shared checker beside it.
        staged = self.root / "staged/skills/pr-ready"
        shutil.copytree(SCRIPT.parents[1], staged, ignore=shutil.ignore_patterns("__pycache__"))
        loop = self.root / "assignment.json"
        loop.symlink_to(loop)  # an assignment path nothing can resolve or read
        args = [sys.executable, "-B", str(staged / "scripts/prepare.py"), "review", str(self.repo), "--context-only",
                "--base", "origin/trunk", "--no-fetch", "--assignment", str(loop)]
        env = {key: value for key, value in os.environ.items() if key != "REVIEW_PYTHON"}
        full = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env)
        self.assertEqual(full.returncode, 1)
        self.assertIn("registered documentation requires the shared checker: "
                      "the shared checker skills/spec-writing is not staged beside this preparer", full.stderr)
        check = subprocess.run([*args, "--since", reviewed], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, env=env)
        self.assertEqual(check.returncode, 0, check.stderr)
        change = self.change(check.stdout)
        self.assertIn(f"Range: `{reviewed}..{head}`", change)
        self.assertEqual(self.rows(change, "src/core.py"),
                         ["      1\tdef action():", "-     2\t    return 2", "+     2\t    return 3"])
        self.assertNotIn("documentation context", check.stdout)

    def test_first_round_has_no_check_round_text(self):
        self.reviewed_then_fixed()
        self.github(self.pr("PR body\n"))
        prompt = self.review(pr="1")
        self.assertNotIn("Check round:", prompt)
        self.assertNotIn("## Check round", prompt)
        self.assertIn("Required behavior", prompt)

    def test_check_round_without_a_pull_request_keeps_the_fix_commit_messages(self):
        reviewed, _ = self.reviewed_then_fixed()
        with mock.patch.object(prepare.shutil, "which", return_value=None):
            prompt = self.review(since=reviewed)
        requirements = prompt.split("# 4. Requirements\n", 1)[1].split("# 5. Change\n", 1)[0]
        self.assertIn("Fix the finding", requirements)
        self.assertNotIn("Implement behavior", requirements)

    def test_unknown_last_reviewed_commit_fails_without_a_prompt(self):
        self.reviewed_then_fixed()
        for since in ("f" * 40, "", " "):
            with self.subTest(since=since):
                code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
                                             "--since", since)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("error:", err)




class CallerSizeLimitTests(PrepareFixture, unittest.TestCase):
    def test_larger_size_limit_keeps_full_change_and_accepts_complete_prompt(self):
        text = "payload = '" + "x" * 820_000 + "'\n"
        self.write(self.repo, "large.py", text)
        self.commit(self.repo, "Add large payload")
        args = ("review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
                "--full-file-cap", "900000")
        code, prompt, err = self.invoke(*args, "--size-limit", "1000000")
        self.assertEqual(code, 0, err)
        self.assertTrue(800_000 < len(prompt) < 1_000_000, len(prompt))
        self.assertIn("+     1\t" + text.rstrip("\n"), prompt)
        self.assertNotIn("change part uses pack", prompt)
        complete = self.root / "prompt.txt"
        complete.write_text(prompt)
        self.assertEqual(self.invoke("check-prompt", str(complete), "--cli", "codex",
                                     "--size-limit", "1000000"), (0, "", ""))
        code, _, err = self.invoke("check-prompt", str(complete), "--cli", "codex")
        self.assertEqual(code, 1)
        self.assertIn("limit 800,000 characters", err)
        code, default, err = self.invoke(*args)
        self.assertEqual(code, 0, err)
        self.assertIn(prepare.PACK_NOTICE, default)

    def test_invalid_size_limits_are_refused_by_argument_parsing(self):
        for command in (("review", str(self.repo)), ("check-prompt", "unused", "--cli", "codex")):
            for value in ("0", "-1", "not-a-number", "1.5"):
                with self.subTest(command=command[0], value=value):
                    result = subprocess.run([sys.executable, "-B", str(SCRIPT), *command,
                                             "--size-limit", value], capture_output=True, text=True,
                                            stdin=subprocess.DEVNULL)
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    self.assertIn("argument --size-limit:", result.stderr)

    def test_size_guard_messages_use_the_callers_limit(self):
        self.write(self.repo, "large.py", "x" * 120_000 + "\n")
        self.commit(self.repo, "Add payload")
        args = ("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--context-only",
                "--size-limit", "100000")
        code, prompt, err = self.invoke(*args)
        self.assertEqual(code, 0, err)
        self.assertIn("prompt exceeds 100,000 characters; change part uses pack", prompt)
        self.assertFalse(prepare.shows_structured_change(prompt, "codex"))
        summary = self.root / "summary.txt"
        summary.write_text("s" * 100_001)
        code, prompt, err = self.invoke(*args, "--summary", str(summary))
        self.assertEqual((code, prompt), (1, ""))
        self.assertIn("limit 100,000 characters; final size", err)
        code, out, err = self.invoke("check-prompt", str(summary), "--cli", "codex",
                                     "--size-limit", "100000")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("limit 100,000 characters; complete prompt size 100,001 characters", err)
        self.assertEqual(self.invoke("check-prompt", str(summary), "--cli", "codex",
                                     "--size-limit", "100001"), (0, "", ""))


class RedactionTests(PrepareFixture, unittest.TestCase):
    def test_credentials_are_redacted_from_git_warnings_errors_and_prompts(self):
        url = "https://test-user:fake-password@github.com/example/project.git?access_token=fake-token&x=1&author=ada&authkey=fake-authkey&api_key=fake-prefix)fake-secret-tail"
        diagnostic = "fatal: unable to access '" + url + "'"
        self.git(self.repo, "remote", "set-url", "origin", url)
        real_run = prepare.run
        def offline(repo, *args):
            if args[:2] in (("git", "ls-remote"), ("git", "fetch")):
                return subprocess.CompletedProcess(args, 1, "", diagnostic)
            return real_run(repo, *args)
        outputs = []
        with mock.patch.object(prepare, "run", side_effect=offline):
            for base in (None, "origin/trunk"):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    prepare.resolve_base(self.repo, base)
                outputs.append(err.getvalue())
        with mock.patch.object(prepare, "run", return_value=subprocess.CompletedProcess([], 1, "", diagnostic)):
            with self.assertRaises(prepare.PrepareError) as caught:
                prepare.git(self.repo, "status")
            outputs.append(str(caught.exception))
        self.github(self.pr("Remote: " + url))
        data = json.loads(self.fixtures.read_text())
        data["api --method GET --paginate --slurp repos/example/project/pulls/1/reviews?per_page=100"] = {"_error": diagnostic}
        self.fixtures.write_text(json.dumps(data))
        outputs.append(self.review())
        for output in outputs:
            with self.subTest(output_kind=output[:30]):
                for secret in ("test-user", "fake-password", "fake-token", "fake-authkey", "fake-prefix", "fake-secret-tail"):
                    self.assertNotIn(secret, output)
                self.assertIn("github.com", output)
                self.assertIn("x=1", output)
                self.assertIn("author=ada", output)

    def test_query_credentials_end_at_query_separators(self):
        for separator in ("&x=1", "#section", ""):
            with self.subTest(separator=separator):
                url = "https://example.invalid/?api_key=fake-prefix)fake-tail" + separator
                self.assertEqual(prepare.redact(url),
                                 "https://example.invalid/?api_key=[REDACTED]" + separator)

    def test_query_redaction_handles_long_question_mark_runs(self):
        # Bound the old quadratic failure without leaving a stuck test process.
        code = """import sys
sys.path.insert(0, sys.argv[1])
from prepare import redact
noise = '?' * 300_000
assert redact(noise) == noise
assert redact(noise + 'api_key=fake)tail&x=1') == noise + 'api_key=[REDACTED]&x=1'
"""
        try:
            result = subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPT.parent)],
                                    capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            self.fail("redaction rescans a 300,000-character query-start run")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_query_author_is_not_an_auth_credential(self):
        for key in ("auth", "authorization", "oauth", "client_auth", "authkey",
                    "accesskey", "privateKey", "api_key", "api-key", "auth%6bey",
                    "accessToken", "clientSecret", "dbPassword", "clientpasswd"):
            with self.subTest(key=key):
                text = f"?author=ada&{key}=fake-credential&x=1"
                self.assertEqual(prepare.redact(text),
                                 f"?author=ada&{key}=[REDACTED]&x=1")



if __name__ == "__main__":
    unittest.main()
