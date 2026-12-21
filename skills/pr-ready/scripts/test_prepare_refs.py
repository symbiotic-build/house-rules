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


class PrepareTests(PrepareFixture, unittest.TestCase):
    def test_context_preparation_does_not_execute_the_live_compiler(self):
        scripts = self.root / "live-scripts"
        scripts.mkdir()
        shutil.copyfile(SCRIPT, scripts / "prepare.py")
        (scripts / "prompt.py").write_text("print('DIRTY COMPILER CANARY')\nraise RuntimeError('live import')\n")
        result = subprocess.run([sys.executable, "-B", str(scripts / "prepare.py"),
                                 "review", str(self.repo), "--context-only", "--base", "origin/trunk",
                                 "--no-fetch"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("DIRTY COMPILER CANARY", result.stdout)
        self.assertIn("# 3. Pull request and issue", result.stdout)

    def test_null_pr_and_issue_bodies_are_empty(self):
        for pr_body in (None, "Refs #2"):
            with self.subTest(pr_body=pr_body):
                self.github(self.pr(pr_body), [self.issue(2, None)])
                prompt = self.review(issue=["2"])
                self.assertIn("Change title", prompt)
                self.assertIn("Requirement 2", prompt)
                # Inspect PR/issue context, not the review instructions ("None.").
                context = prompt.split("# 3. Pull request and issue", 1)[1]
                self.assertNotIn("None", context)

    def test_null_github_users_keep_maintainer_comments(self):
        comment = self.comment(1, body="Deleted maintainer requirement")
        comment["user"] = None
        self.github(self.pr("Change"), pr_comments=[comment], review_comments=[comment], reviews=[comment])
        prompt = self.review()
        self.assertIn("Maintainer comment by unknown", prompt)
        self.assertIn("Deleted maintainer requirement", prompt)
        self.assertIn("unknown", prompt.split("# 1. Review pack")[0])

    def test_git_and_gh_are_noninteractive(self):
        self.fixtures.write_text(json.dumps({"pr view": {"synthetic": True}}))
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unchanged fixture must run in-process")):
            self.assertEqual(prepare.gh_json(self.repo, "pr", "view"), {"synthetic": True})
        stub = "#!" + sys.executable + "\n" + "import os, sys\nprint(os.environ.get('GIT_TERMINAL_PROMPT'), os.environ.get('GH_PROMPT_DISABLED'), sys.stdin.read())\n"
        (self.binaries / "git").write_text(stub)
        (self.binaries / "git").chmod(0o755)
        (self.binaries / "gh").write_text("#!" + sys.executable + "\nimport json, os, sys\n"
                                           "print(json.dumps([os.environ.get('GIT_TERMINAL_PROMPT'), os.environ.get('GH_PROMPT_DISABLED'), sys.stdin.read()]))\n")
        with mock.patch.dict(os.environ, {"GIT_TERMINAL_PROMPT": "1", "GH_PROMPT_DISABLED": "0"}):
            with self.subTest(cli="git"):
                self.assertEqual(prepare.run(self.repo, "git", "fetch").stdout.strip(), "0 1")
            with self.subTest(cli="gh"):
                self.assertEqual(prepare.gh_json(self.repo, "pr", "view"), ["0", "1", ""])

    def test_non_utf8_paths_keep_the_actual_diff(self):
        path = os.fsdecode(b"src/non-utf8-\xff.py")
        # Build the real Git tree directly: macOS cannot create this filesystem name.
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], stdin=None, cwd=self.repo,
                              input=b"unique_non_utf8_marker = 1\n", capture_output=True, check=True).stdout.strip()
        subprocess.run(["git", "update-index", "-z", "--index-info"], stdin=None, cwd=self.repo,
                       input=b"100644 " + blob + b"\t" + os.fsencode(path) + b"\0", check=True)
        self.git(self.repo, "commit", "-m", "Non UTF8 filename")
        files = prepare.changed_files(self.repo, "origin/trunk...HEAD")
        self.assertEqual(files[0][2], path)
        for mode in ("structured", "diff", "pack"):
            with self.subTest(mode=mode):
                output = prepare.change_part(self.repo, "origin/trunk...HEAD", files,
                                             "https://github.com/example/project", "HEAD", mode)
                self.assertIn(" (shown whole)\n" if mode == "structured" else "@@ -", output)
                self.assertIn("%FF.py", output)
                output.encode("utf-8")
                if mode != "pack":
                    self.assertIn("unique_non_utf8_marker = 1", output)

    def test_explicit_missing_pr_or_issue_is_an_error(self):
        self.github()
        fixtures = json.loads(self.fixtures.read_text())
        fixtures["pr view missing-branch --json url,title,body"] = {"_error": "no pull requests found"}
        fixtures["api --method GET repos/example/project/issues/77"] = {"_error": "HTTP 404: Not Found"}
        self.fixtures.write_text(json.dumps(fixtures))
        for selector, value in (("--pr", "missing-branch"), ("--issue", "77")):
            with self.subTest(selector=selector):
                code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", selector, value)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn(value, err)
        self.assertIn("# 1. Review pack", self.review())

    def test_briefs_list_files_without_reading_stack_manifests(self):
        for path in ("Cargo.toml", "CMakeLists.txt", "tests/test_core.py", "docs/guide.md"):
            self.write(self.repo, path, "invalid manifest contents\n")
        self.commit(self.repo, "Mixed change")
        for command in ("fix", "pr"):
            with self.subTest(command=command):
                code, out, err = self.invoke(command, str(self.repo), "--base", "origin/trunk", "--no-fetch")
                self.assertEqual(code, 0, err)
                for entry in ("source: Cargo.toml", "source: CMakeLists.txt", "test: tests/test_core.py", "docs: docs/guide.md"):
                    self.assertIn(entry, out)
                self.assertIn("declared gates in AGENTS.md and the rules file it points to", out)
                self.assertNotIn("cargo test", out)
                self.assertNotIn("ctest", out)
                self.assertNotIn("pytest", out)

    def test_changed_paths_are_literal_in_every_format(self):
        paths = ["prepar[e].py", "prepare.py", ":(glob)*.py", "star*.py", "starx.py",
                 "question?.py", "questionx.py", "-option.py", "tab\tname.py", "line\nname.py"]
        for n, path in enumerate(paths):
            self.write(self.repo, path, f"unique_marker_{n} = {n}\n")
        self.commit(self.repo, "Literal paths")
        files = prepare.changed_files(self.repo, "origin/trunk...HEAD")
        for mode in ("structured", "diff", "pack"):
            for n, path in enumerate(paths):
                with self.subTest(mode=mode, path=path):
                    selected = [row for row in files if row[2] == path]
                    output = prepare.change_part(self.repo, "origin/trunk...HEAD", selected, None, "HEAD", mode)
                    if mode == "structured":
                        self.assertEqual(output.count(" (shown whole)\n"), 1)
                    else:
                        self.assertEqual(output.count("@@ -"), 1)
                    if mode != "pack":
                        self.assertIn(f"unique_marker_{n} = {n}", output)
                        self.assertEqual(len(re.findall(r"unique_marker_\d+ =", output)), 1)

    def test_oxford_comma_issue_lists(self):
        self.assertEqual(prepare.issue_refs("Resolves #2, #3, and #4"), ["#2", "#3", "#4"])


    def test_qualified_issue_references_ignore_paths_and_anchors(self):
        cases = (
            ("Tracked in example-org/example-repo#267.", ["example-org/example-repo#267"]),
            ("(see owner/repo#12)", ["owner/repo#12"]),
            ("https://github.com/o/r/blob/abc/skills/design-flow/SKILL.md#5-implement", []),
            ("[guide](skills/design-flow/SKILL.md#5)", []),
            ("docs/a/b.md#3 and ../x/y.md#4", []),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(prepare.issue_refs(text), expected)

    def test_large_diff_memory_is_bounded_before_pack_fallback(self):
        self.write(self.repo, "large.py", "# " + "x" * 12_000_000 + "\n")
        self.commit(self.repo, "Large line")
        for mode, cap in (("pack", None), ("structured", None), ("structured", 2_000_000_000)):
            with self.subTest(mode=mode, cap=cap):
                tracemalloc.start()
                try:
                    prompt = self.review(format=mode, **({"full_file_cap": cap} if cap else {}))
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                self.assertLess(peak, 6_000_000, f"peak memory: {peak}")
                self.assertIn("Touched functions", prompt)
                self.assertNotIn("x" * 1000, prompt)

    def test_context_budget_reserves_compiled_parts_and_keeps_trim_notices(self):
        self.write(self.repo, "docs/spec.md", "Spec\n" + "s" * 10_000)
        self.commit(self.repo, "Design: docs/spec.md")
        baseline = self.review(context_only=True, format="pack")
        overhead = 2000
        with mock.patch.object(prepare, "CODEX_LIMIT", len(baseline) + 1000):
            result = self.review(context_only=True, format="pack", compiled_chars=overhead)
            self.assertLessEqual(len(result) + overhead, prepare.CODEX_LIMIT)
            self.assertIn("Size guard: trimmed R1 (spec)", result)

    def test_lens_settings_read_plain_config_and_fail_visible(self):
        config = self.root / "review-panel.lenses"
        config.write_text("generalist-a b read-only\n")
        self.assertEqual(prepare.lens_settings("generalist-a", config), ("b", "read-only"))
        for text in ("generalist-a b read-only\ngeneralist-a a read-only\n",
                     "generalist-a b\n", "generalist-a z read-only\n",
                     "generalist-a b workspace-write\n", "other a read-only\n"):
            with self.subTest(config=text):
                config.write_text(text)
                with self.assertRaises(prepare.PrepareError):
                    prepare.lens_settings("generalist-a", config)
        config.unlink()
        with self.assertRaises(prepare.PrepareError):
            prepare.lens_settings("generalist-a", config)

    def test_review_requires_lens_config_without_emitting_prompt(self):
        with mock.patch.object(prepare, "HERE", self.root):
            code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch")
            self.assertEqual(code, 1, err)
            self.assertEqual(out, "")
            self.assertIn("review-panel.lenses", err)

    def test_review_preserves_whole_role_and_lens_files(self):
        from prompt import Expansion, WorkingTree, expand

        root = SCRIPT.parents[3]
        for role in ("reviewer", "triager"):
            with self.subTest(role=role):
                result = self.review(role=role, lens=None)
                common = result.split("# 1. Review pack\n", 1)[1].split("# 3. Pull request and issue\n", 1)[0]
                instructions = result.split("# 7. Lens instructions\n", 1)[1]
                path = f"prompts/roles/{role}.md"
                whole, _ = expand(file=path)
                # Expand the body independently to check its exact position, not
                # merely that all role paragraphs occur somewhere in the pack.
                body = "\n" + (root / path).read_text().split("\n\n", 1)[1]
                own = Expansion(WorkingTree(root)).render(body)
                expected = own
                if role == "reviewer":
                    lens, _ = expand(file="prompts/lenses/generalist-a.md")
                    expected = own.rstrip("\n") + "\n\n" + lens
                # The preparer appends one framing newline after its last part.
                self.assertEqual(instructions, expected + "\n")
                blocks = lambda text: Counter(part.strip() for part in re.split(r"\n\s*\n", text) if part.strip())
                self.assertEqual(blocks(common + own), blocks(whole))
                self.assertNotRegex(result, r"(?m)^@rule ")
                omitted = {"test-discipline.md", "local-builds.md"} if role == "reviewer" else {"local-builds.md"}
                for rule in (root / "prompts/skills").glob("*.md"):
                    self.assertEqual(result.count(rule.read_text()), 0 if rule.name in omitted else 1)

    def test_panel_roles_share_part_one_across_lenses_and_check_rounds(self):
        from prompt import expand_role

        expected_shared = expand_role("prompts/roles/reviewer.md")[0]
        self.assertEqual(expected_shared, expand_role("prompts/roles/triager.md")[0])
        self.add_review_change()
        since = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.repo, "src/core.py", "def action():\n    return 3\n")
        self.commit(self.repo, "Fix behavior")
        shared, triager_instructions = [], []
        for check in (None, since):
            for kwargs in ({"lens": "generalist-a"}, {"lens": "correctness-security"},
                           {"role": "triager", "lens": None, **({"round": 2} if check else {})}):
                with self.subTest(since=check, **kwargs):
                    result = self.review(since=check, **kwargs)
                    shared.append(result.split("# 1. Review pack\n", 1)[1].split(
                        "# 3. Pull request and issue\n", 1)[0])
                    if kwargs.get("role") == "triager":
                        triager_instructions.append(result.split("# 7. Lens instructions\n", 1)[1])
        self.assertEqual(triager_instructions[0], triager_instructions[1])
        self.assertEqual(shared, [expected_shared + "\n\n"] * len(shared))

    def test_full_and_check_reviews_include_target_rules_before_requirements(self):
        self.add_review_change()
        since = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.repo, "AGENTS.md", "Local repository gate.\n")
        self.commit(self.repo, "Add repo rules")
        head = self.git(self.repo, "rev-parse", "HEAD")
        for check in (None, since):
            for role_kwargs in ({"lens": "generalist-a"},
                                {"role": "triager", "lens": None, **({"round": 2} if check else {})}):
                with self.subTest(check=bool(check), **role_kwargs):
                    prompt_text = self.review(since=check, **role_kwargs)
                    task = prompt_text.split("# 3. Pull request and issue\n", 1)[1].split("# 4. Requirements\n", 1)[0]
                    self.assertIn(f"Repository rules (<target>/AGENTS.md at {head[:12]}):\nLocal repository gate.", task)
        context_only = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--context-only")[1]
        self.assertNotIn("Repository rules (", context_only)

    def test_standalone_triager_round_budget_flags_and_validation(self):
        self.add_review_change()
        since = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.repo, "src/core.py", "def action():\n    return 4\n")
        self.commit(self.repo, "Fix round")
        extra_code, extra_out, extra_err = self.invoke(
            "review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
            "--role", "triager", "--since", since, "--round", "4", "--max-rounds", "3", "--max-extra-rounds", "3",
        )
        self.assertEqual(extra_code, 0, extra_err)
        self.assertIn(
            "Round budget: round 4 of 3 normal + 3 extra (hard cap 6); phase: extra round.",
            extra_out,
        )
        final_code, final_out, final_err = self.invoke(
            "review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
            "--role", "triager", "--since", since, "--round", "6",
        )
        self.assertEqual(final_code, 0, final_err)
        self.assertIn(
            "Round budget: round 6 of 3 normal + 3 extra (hard cap 6); phase: final budget round.",
            final_out,
        )
        for bad_args, message in (
            (["--role", "triager", "--since", since], "--role triager with --since requires --round"),
            (["--max-rounds", "3"], "--max-rounds and --max-extra-rounds require --round"),
            (["--round", "4", "--max-extra-rounds", "-1"], "--max-extra-rounds must be between 0 and 3"),
            (["--round", "4", "--max-rounds", "4"], "--max-rounds must be at most 3"),
            (["--round", "4", "--max-extra-rounds", "4"], "--max-extra-rounds must be between 0 and 3"),
            (["--round", "7"], "--round 7 exceeds the maximum authorized round budget (6)"),
        ):
            with self.subTest(bad_args=bad_args):
                code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", *bad_args)
                self.assertNotEqual(code, 0)
                self.assertEqual(out, "")
                self.assertIn(message, err)

    def test_triager_refuses_lens_reviewers_and_unknown_roles(self):
        for options, message in ((["--role", "triager", "--lens", "generic"], "--lens"),
                                 (["--role", "triager", "--reviewers", "generalist-a"], "--reviewers"),
                                 (["--role", "unknown"], "invalid choice")):
            with self.subTest(options=options):
                result = subprocess.run([sys.executable, "-B", str(SCRIPT), "review", str(self.repo),
                                         "--base", "origin/trunk", "--no-fetch", *options],
                                        capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)

    def test_triager_needs_no_lens_files_or_settings_in_any_format(self):
        from prompt import expand_role

        tool = self.root / "tool"
        scripts = tool / "skills/pr-ready/scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(SCRIPT.with_name("prompt.py"), scripts / "prompt.py")
        for folder in ("prompts", "rules"):
            shutil.copytree(SCRIPT.parents[3] / folder, tool / folder)
        shutil.rmtree(tool / "prompts/lenses")
        own = expand_role("prompts/roles/triager.md", root=tool)[1]
        with mock.patch.object(prepare, "HERE", scripts):
            for mode in ("structured", "pack", "diff"):
                with self.subTest(mode=mode):
                    code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk",
                                                 "--no-fetch", "--role", "triager", "--format", mode)
                    self.assertEqual(code, 0, err)
                    if mode == "structured":
                        instructions = out.split("# 7. Lens instructions\n", 1)[1]
                        self.assertEqual(instructions, own + "\n")
                    else:
                        instructions = out.split("# 2. Instructions\n", 1)[1].split(
                            "# 3. Pull request and issue\n", 1)[0]
                        self.assertEqual(instructions, own + "\n\n")
                    self.assertNotRegex(out, r"(?m)^@rule ")

    def test_service_check_round_rule_removal_preserves_role_instructions(self):
        from prompt import expand_role

        tool = self.root / "tool"
        scripts = tool / "skills/pr-ready/scripts"
        scripts.mkdir(parents=True)
        for name in ("prompt.py", "review-panel.lenses"):
            shutil.copyfile(SCRIPT.with_name(name), scripts / name)
        for folder in ("prompts", "rules"):
            shutil.copytree(SCRIPT.parents[3] / folder, tool / folder)
        since = self.git(self.repo, "rev-parse", "HEAD")
        baseline = self.review(since=since)
        role = tool / "prompts/roles/reviewer.md"
        role.write_text("".join(line for line in role.read_text().splitlines(keepends=True)
                                if not line.startswith("@rule house-rules:rules/")))
        with mock.patch.object(prepare, "HERE", scripts):
            result = self.review(since=since)
        common = result.split("# 1. Review pack\n", 1)[1].split("# 3. Pull request and issue\n", 1)[0]
        expected_shared = expand_role("prompts/roles/reviewer.md", root=tool)[0]
        self.assertEqual(common, expected_shared + "\n\n")
        self.assertEqual(result.split("# 7. Lens instructions\n", 1)[1],
                         baseline.split("# 7. Lens instructions\n", 1)[1])

    def test_missing_prompt_include_fails_without_emitting_review(self):
        # Exercise the actual compiler boundary rather than an in-process mock.
        tool = self.root / "tool"
        scripts = tool / "skills/pr-ready/scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(SCRIPT.with_name("prompt.py"), scripts / "prompt.py")
        shutil.copyfile(SCRIPT.with_name("review-panel.lenses"), scripts / "review-panel.lenses")
        self.write(tool, "prompts/roles/reviewer.md", "@rule house-rules:missing-rule.md\n")
        with mock.patch.object(prepare, "HERE", scripts):
            code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk",
                                         "--no-fetch")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("missing-rule.md", err)

    def test_pr_design_and_summary_precedence_with_optional_gh(self):
        self.add_review_change()
        summary = self.root / "summary.txt"
        summary.write_text("Round task override")
        pr = {"url": "https://github.com/example/project/pull/1", "title": "Change title",
              "body": "PR body\nDesign: docs/design.md [§2, §20]\n"}
        self.github(pr)
        prompt = self.review(pr="1", summary=str(summary), tests="AT1", format="pack")
        self.assertIn("Round task override", prompt)
        self.assertIn("R1. Design/spec docs/design.md — Full document", prompt)
        self.assertIn("## 20 Other\nUnselected section", prompt)
        self.assertIn("Title: Change title", prompt)
        with mock.patch.object(prepare.shutil, "which", return_value=None):
            with self.assertRaisesRegex(prepare.PrepareError, "explicitly requested PR/issue"):
                self.review(pr="1")
            prompt = self.review()
        self.assertIn("Implement behavior", prompt)

    def test_issue_forms_repeatable_cli_comments_associations_bots_and_order(self):
        self.add_review_change()
        issues = [self.issue(n, owner_repo="other/project" if n == 3 else "example/project") for n in range(2, 7)]
        self.github(self.pr("Closes #2; Refs other/project#3; Fixes https://github.com/example/project/issues/4; Resolves #5; Refs #2"),
                    issues, pr_comments=[self.comment(6, "OWNER"), self.comment(2, "CONTRIBUTOR"),
                                         self.comment(3, login="automation[bot]"), self.comment(4, user_type="Bot")],
                    review_comments=[self.comment(7, "COLLABORATOR")], reviews=[self.comment(8, "MEMBER")],
                    issue_comments={2: [[self.comment(5, "MEMBER")], [self.comment(1, "OWNER")]]})
        code, prompt, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--pr", "1",
                                        "--issue", "6", "--issue", "example/project#2")
        self.assertEqual(code, 0, err)
        requirements = prompt.split("# 4. Requirements")[1].split("# 5. Change")[0]
        for n in range(2, 7):
            self.assertIn(f"Issue #{n}: Requirement {n} (labels: acceptance)", requirements)
        for n in (2, 3, 4):
            self.assertNotIn(f"Comment body {n}", prompt)
        positions = [requirements.index(f"Comment body {n}") for n in (1, 5, 6, 7, 8)]
        self.assertEqual(positions, sorted(positions))
        self.assertLess(requirements.index("Design/spec"), requirements.index("Issue #"))
        self.assertLess(requirements.index("Issue #"), requirements.index("Maintainer comment"))
        self.assertLess(requirements.index("Maintainer comment"), requirements.index("PR description (author claims)"))
        calls = [json.loads(line) for line in self.gh_log.read_text().splitlines()]
        self.assertEqual(sum(call[-1] == "repos/example/project/issues/2" for call in calls), 1)

    def test_custom_test_prefix_and_local_issue_without_pr(self):
        self.write(self.repo, "docs/design.md", "## 1 Behavior\nRequired\n## Tests\n| AT2 | Custom test |\n| PT3 | Default test |\n")
        self.commit(self.repo, "Implement AT2 PT3")
        self.github(issues=[self.issue(2, "Design: docs/design.md [§1]\nAT2")])
        code, prompt, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
                                        "--issue", "2", "--test-prefix", "AT", "--format", "pack")
        self.assertEqual(code, 0, err)
        requirements = prompt.split("# 4. Requirements")[1].split("# 5. Change")[0]
        self.assertIn("| AT2 | Custom test |", requirements)
        self.assertIn("| PT3 | Default test |", requirements)
        self.assertIn("Issue #2", requirements)
        self.assertNotIn("Commit message", requirements)

    def test_size_guard_trims_in_authority_order_largest_first(self):
        self.write(self.repo, "docs/spec.md", "## 1 Small\n" + "s" * 1000 + "\n## 2 Large\n" + "l" * 8000)
        self.commit(self.repo, "Requirements §1, §2")
        self.github(self.pr("Design: docs/spec.md [§1, §2]\nRefs #2"), [self.issue(2, "i" * 7000)],
                    pr_comments=[self.comment(1, body="c" * 5000)])
        full = self.review(format="pack")
        self.assertIn("c" * 5000, full)
        for reduction, expected in [(1000, ["comment"]), (6000, ["comment", "issue"]),
                                     (14000, ["comment", "issue", "spec"])]:
            with self.subTest(reduction=reduction), mock.patch.object(prepare, "CODEX_LIMIT", len(full) - reduction):
                prompt = self.review(format="pack")
                top = prompt.split("# 1. Review pack")[0]
                trimmed = re.findall(r"Size guard: trimmed R\d+ \((\w+)\)", top)
                self.assertEqual(trimmed, expected)
                self.assertLessEqual(len(prompt), len(full) - reduction)
                if "spec" in expected:
                    self.assertIn("trimmed R1 (spec)", top)
                self.assertIn("PR description (author claims)", prompt)
                self.assertIn("s" * 1000, prompt)

    def test_codex_size_guard_counts_entire_prompt_and_preserves_context(self):
        self.write(self.repo, "large.py", "# " + "x" * 800_001 + "\n")
        self.commit(self.repo, "Large change")
        prompt = self.review()
        self.assertTrue(prompt.startswith("Size guard:"))
        self.assertIn("# 1. Review pack", prompt)
        self.assertIn("Large change", prompt)
        self.assertNotIn("```diff", prompt)
        self.assertIn("Touched functions", prompt)
        # Guard includes task/spec overhead, not just the raw diff size.
        summary = self.root / "summary.txt"
        summary.write_text("s" * 800_001)
        with self.assertRaisesRegex(prepare.PrepareError, "limit 800,000 characters"):
            self.review(summary=str(summary))
        self.assertEqual(summary.read_text(), "s" * 800_001)

    def test_irreducible_prompt_fails_with_limit_final_size_and_trim_history(self):
        self.write(self.repo, "docs/spec.md", "## 1 Behavior\n" + "x" * 1000)
        self.commit(self.repo, "Requirements §1")
        self.github(self.pr("Design: docs/spec.md [§1]\nRefs #2"),
                    [self.issue(2, "i" * 1000)],
                    pr_comments=[self.comment(1, body="c" * 1000)])
        summary = self.root / "summary.txt"
        summary.write_text("s" * (prepare.CODEX_LIMIT + 1))
        code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk",
                                     "--no-fetch", "--summary", str(summary))
        self.assertEqual(code, 1, err)
        self.assertEqual(out, "")
        self.assertIn("limit 800,000 characters", err)
        final_size = re.search(r"final size ([\d,]+) characters", err)
        self.assertIsNotNone(final_size, err)
        self.assertGreater(int(final_size[1].replace(",", "")), prepare.CODEX_LIMIT)
        self.assertIn("change part uses pack", err)
        self.assertEqual(re.findall(r"trimmed R\d+ \((\w+)\)", err),
                         ["comment", "issue", "spec"])
        self.assertIn("docs/spec.md", err)




class DocumentReferenceTests(PrepareFixture, unittest.TestCase):
    def test_size_guard_counts_emitted_escaped_spec_and_newline(self):
        path = self.repo / "spec.md"
        path.write_bytes(b"## 1 Behavior\n" + b"\xff" * 300_000)
        self.commit(self.repo, "Add spec")
        code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--spec", "spec.md")
        self.assertEqual(code, 0, err)
        self.assertLessEqual(len(out), prepare.CODEX_LIMIT)
        self.assertIn("trimmed R1 (spec)", out)
        self.assertIn(r"\xff", out)
        # The final newline is part of the measured emitted representation too.
        with mock.patch.object(prepare, "CODEX_LIMIT", len(out) - 1):
            code, smaller, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch", "--spec", "spec.md")
        self.assertEqual(code, 0, err)
        self.assertLessEqual(len(smaller), len(out) - 1)

    def test_oversized_spec_fails_without_reading_blob_or_claiming_missing_sections(self):
        self.write(self.repo, "docs/spec.md", "## 2 Small\nNeeded\n## 3 Appendix\n" + "x" * 2_000_001)
        self.commit(self.repo, "Add large spec")
        real_run = prepare.run
        def no_blob_read(repo, *args):
            if args[:2] == ("git", "show") and args[2].endswith(":docs/spec.md"):
                self.fail("oversized spec blob was read")
            return real_run(repo, *args)
        with mock.patch.object(prepare, "run", side_effect=no_blob_read) as calls:
            for selector in ([], ["--spec", "docs/spec.md"]):
                code, prompt, err = self.invoke("review", str(self.repo), "--base", "origin/trunk",
                                                "--no-fetch", "--tests", "PT1", *selector)
                self.assertEqual(code, 1, err)
                self.assertEqual(prompt, "")
                self.assertIn("docs/spec.md", err)
                self.assertIn(f"{(self.repo / 'docs/spec.md').stat().st_size:,} bytes", err)
                self.assertIn("2,000,000 bytes", err)
                self.assertNotIn("not found", err)
        self.assertTrue(any(call.args[1:3] == ("git", "cat-file") and "-s" in call.args for call in calls.call_args_list))

    def test_markdown_mentions_match_whole_paths_only(self):
        for path in ("README.md", "docs/named.md", "docs/design.md"):
            self.write(self.repo, path, "## 1 Behavior\n" + path)
        self.commit(self.repo, "Add docs")
        for mention in ("docs/README.md", "prefix/docs/named.md", "prefix+docs/named.md", "docs/named.md/extra", "https://[invalid/docs/named.md", "https://github.com/example/project/blob/main/prefix/docs/named.md"):
            with self.subTest(mention=mention):
                self.github(self.pr("See " + mention))
                self.assertIn("Design/spec docs/design.md", self.review())
        for mention in ("`docs/named.md`", "[design](docs/named.md#1)", "https://github.com/example/project/blob/main/docs/named.md", "https://raw.githubusercontent.com/example/project/main/docs/named.md", "https://gitlab.com/example/project/-/blob/main/docs/named.md"):
            with self.subTest(mention=mention):
                self.github(self.pr("See " + mention))
                self.assertIn("Design/spec docs/named.md", self.review())

    def test_repository_url_specs_resolve_host_routes_and_complete_refs(self):
        for path in ("docs/named.md", "docs/design.md"):
            self.write(self.repo, path, "## 1 Behavior\n" + path)
        self.commit(self.repo, "Add docs")
        self.git(self.repo, "branch", "-m", "work")
        self.git(self.repo, "branch", "feature/topic")
        self.git(self.repo, "update-ref", "refs/remotes/origin/release/topic", "HEAD")
        self.git(self.repo, "tag", "version/topic")
        routes = ("https://github.com/example/project/blob/",
                  "https://www.github.com/example/project/raw/",
                  "https://gitlab.com/group/subgroup/project/-/blob/",
                  "https://www.gitlab.com/group/subgroup/project/-/raw/",
                  "https://raw.githubusercontent.com/example/project/",
                  "https://bitbucket.org/example/project/src/")
        for route in routes:
            for ref in ("main", "feature/topic", "feature%2Ftopic", "release/topic", "version/topic"):
                with self.subTest(route=route, ref=ref):
                    path = prepare.discover_spec(self.repo, "HEAD", None,
                                                 [route + ref + "/docs/named.md#L1"], [])
                    self.assertEqual(path, "docs/named.md")

    def test_unresolved_repository_url_specs_are_visible_without_suffix_matches(self):
        for path in ("docs/named.md", "docs/design.md"):
            self.write(self.repo, path, "## 1 Behavior\n" + path)
        self.commit(self.repo, "Add docs")
        self.git(self.repo, "branch", "-m", "work")
        self.git(self.repo, "branch", "feature/topic")
        for tail in ("main/prefix/docs/named.md", "unknown/topic/docs/named.md",
                     "feature/topic/prefix/docs/named.md", "main/docs/absent.md"):
            with self.subTest(tail=tail):
                url = "https://gitlab.com/group/subgroup/project/-/blob/" + tail
                self.github(self.pr("See " + url))
                prompt = self.review()
                self.assertIn("not found: " + url, prompt.split("# 1. Review pack")[0])
                self.assertIn("Design/spec docs/design.md", prompt)
                self.assertNotIn("Design/spec docs/named.md", prompt)

    def test_prefixed_and_sentence_final_markdown_paths_are_whole_tokens(self):
        for path in ("docs/named.md", "docs/design.md"):
            self.write(self.repo, path, "## 1 Behavior\n" + path)
        self.commit(self.repo, "Add docs")
        files = [("1", "0", "docs/design.md")]
        for mention in ("./docs/named.md", "/docs/named.md", "docs/named.md."):
            with self.subTest(mention=mention):
                self.assertEqual(prepare.discover_spec(self.repo, "HEAD", None,
                                                       ["See " + mention], files), "docs/named.md")
        for mention in ("prefix/docs/named.md", "//docs/named.md", "../docs/named.md",
                        "docs/named.md.extra"):
            with self.subTest(mention=mention):
                self.assertEqual(prepare.discover_spec(self.repo, "HEAD", None,
                                                       ["See " + mention], files), "docs/design.md")

    def test_prefixed_design_paths_outrank_ordinary_mentions(self):
        for path in ("docs/other.md", "docs/spec.md"):
            self.write(self.repo, path, "## 1 Behavior\n" + path)
        self.commit(self.repo, "Add docs")
        for prefix in ("", "./", "/"):
            design = f"Design: {prefix}docs/spec.md [§1]"
            for texts in (["See docs/other.md\n" + design], ["See docs/other.md", design]):
                with self.subTest(prefix=prefix, texts=texts):
                    self.assertEqual(prepare.discover_spec(self.repo, "HEAD", None,
                                                           texts, []), "docs/spec.md")

    def test_hyphens_are_part_of_acceptance_ids(self):
        self.write(self.repo, "docs/spec.md", "## Tests\n| AT1-case | Extended ID |\n| AT1 | Exact ID |\n| AT10 | Other ID |\n")
        self.commit(self.repo, "Implement AT1-case")
        prompt = self.review(tests="AT1", test_prefix="AT", format="pack")
        requirements = prompt.split("# 4. Requirements")[1].split("# 5. Change")[0]
        self.assertIn("| AT1 | Exact ID |", requirements)
        self.assertIn("| AT1-case |", requirements)
        self.assertIn("| AT10 |", requirements)
        self.assertNotIn("not found:", prompt)
        self.write(self.repo, "docs/spec.md", "## Tests\n| AT1-case | Extended ID |\n| AT10 | Other ID |\n")
        self.commit(self.repo, "Remove exact acceptance ID")
        prompt = self.review(tests="AT1", test_prefix="AT")
        self.assertIn("not found: AT1", prompt.split("# 1. Review pack")[0])
        prompt = self.review(test_prefix="AT", spec="absent.md")
        self.assertNotIn("AT1", prompt.split("# 1. Review pack")[0])

    def test_spec_selection_reads_no_unselected_documents(self):
        for path in ("README.md", "docs/spec.md", "docs/other.md"):
            self.write(self.repo, path, "## 1 Behavior\nRequired\n")
        self.commit(self.repo, "Baseline documents")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.write(self.repo, "src/core.py", "pass\n")
        self.commit(self.repo, "Implement §1")
        with mock.patch.object(prepare, "run", wraps=prepare.run) as calls:
            prompt = self.review()
        self.assertNotIn("Design/spec", prompt)
        self.assertFalse(any(c.args[1:3] == ("git", "show") and c.args[3].endswith(".md")
                             for c in calls.call_args_list))
        self.git(self.repo, "commit", "--allow-empty", "-m", "Requirements\n\nDesign: docs/spec.md [§1]")
        self.github(self.pr("See README.md"))
        with mock.patch.object(prepare, "run", wraps=prepare.run) as calls:
            prompt = self.review()
        self.assertIn("Design/spec docs/spec.md", prompt)
        reads = [c.args[3] for c in calls.call_args_list
                 if c.args[1:3] == ("git", "show") and c.args[3].endswith(".md")]
        self.assertEqual(reads, [self.git(self.repo, "rev-parse", "HEAD") + ":docs/spec.md"])

    def test_nonexistent_named_specs_do_not_hide_real_tree_paths(self):
        self.add_review_change()
        files = prepare.changed_files(self.repo, "origin/trunk...HEAD")
        for text in ("See changelog.md", "Design: absent.md [§2]"):
            with self.subTest(text=text):
                self.assertEqual(prepare.discover_spec(self.repo, "HEAD", None, [text], files), "docs/design.md")
        self.assertIsNone(prepare.discover_spec(self.repo, "HEAD", "absent.md", [], files))

    def test_spec_is_preserved_whole_despite_section_and_test_references(self):
        doc = b"# Design\r\n\r\n## 1 Scope ##\r\nOutside content\r\n## 2 Behavior\r\nRequired behavior\r\n### 2.1 Detail\r\n```python\r\n# Not a heading\r\n```\r\n## Tests\r\n| PT1 | One |\r\n| PT10 | Ten |\r\nTail without newline"
        path = "docs/spec.md"
        self.write(self.repo, path, "")
        (self.repo / path).write_bytes(doc)
        self.commit(self.repo, "Implement §2\n\n§2.1 (Old title) and PT1")
        head = self.git(self.repo, "rev-parse", "HEAD")
        files = prepare.changed_files(self.repo, "origin/trunk...HEAD")
        for spec, tests, reference, commit_text in (
            (path, None, "", ""),
            (None, None, "Design: docs/spec.md [§1–§2.1]\n§2 (Stale title)", ""),
            (path, "PT1", "PT1", ""),
            (None, None, "PT1", ""),
            (None, None, "", "Implement §2.1 (Old title) and PT1"),
        ):
            with self.subTest(spec=spec, tests=tests, reference=reference, commit=commit_text):
                args = argparse.Namespace(spec=spec, tests=tests, test_prefix="PT")
                missing, notices = [], []
                entries = prepare.requirement_entries(
                    self.repo, args, {}, [], [], [reference],
                    [(head, commit_text)] if commit_text else [], files,
                    None, head, missing, notices,
                )
                specs = [entry for entry in entries if entry["category"] == "spec"]
                self.assertEqual(len(specs), 1)
                self.assertEqual(specs[0]["body"], doc.decode())
                self.assertIn("docs/spec.md:1", specs[0]["link"])
                self.assertEqual(missing, [])
                self.assertEqual(notices, [])
                self.github(self.pr(reference))
                self.assertIn(doc.decode(), self.review(spec=spec, tests=tests, format="pack"))

    def test_explicit_spec_section_selectors_fail_without_prompt(self):
        self.add_review_change()
        for selector in ("2", "2,20", "Verification", ""):
            with self.subTest(selector=selector):
                spec = "docs/design.md#" + selector
                with self.assertRaisesRegex(prepare.PrepareError, "section selectors"):
                    prepare.discover_spec(self.repo, "HEAD", spec, [], [])
                code, out, err = self.invoke(
                    "review", str(self.repo), "--base", "origin/trunk", "--no-fetch",
                    "--spec", spec,
                )
                self.assertEqual(code, 1, err)
                self.assertEqual(out, "")
                self.assertIn("section selectors", err)

    def test_requirements_order_whole_spec_acceptance_ids_sort_and_lockfiles(self):
        self.add_review_change()
        prompt = self.review(spec="docs/design.md", tests="AT1")
        positions = [prompt.index(f"# {n}. {title}") for n, title in (
            (1, "Review pack"), (3, "Pull request and issue"), (4, "Requirements"), (5, "Change"),
            (7, "Lens instructions"))]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("R1. Design/spec docs/design.md — Full document — [docs/design.md:1]",
                      prompt[positions[2]:positions[3]])
        # The changed spec is shown whole in part 5, and part 4 points to it.
        spec = prompt[positions[2]:positions[4]]
        self.assertIn("### 2.1 Detail", spec)
        self.assertIn("# Not a heading", spec)
        self.assertIn("| AT1-case | Included row |", spec)
        self.assertIn("not found: AT1", prompt)
        self.assertIn("Excluded row", spec)
        self.assertIn("Unselected section", spec)
        files = prepare.changed_files(self.repo, "origin/trunk...HEAD")
        self.assertEqual([prepare.kind(f[2]) for f in files], ["source", "source", "source", "test", "docs"])
        change = prompt[positions[3]:positions[4]]
        self.assertIn("Cargo.lock — source +1/-0", change)
        self.assertIn("(lockfile: listed only)", change)
        self.assertNotIn("LOCK_ONLY_MARKER", change)
        self.assertIn("odd name.py", change)
        self.assertIn("Implement behavior", prompt)

    def test_diff_has_only_spec_index_pack_has_hunks_and_cli_defaults(self):
        self.add_review_change()
        diff = self.review(spec="docs/design.md", format="diff")
        spec = diff.split("# 4. Requirements", 1)[1].split("# 5. Change", 1)[0]
        self.assertIn("R1. Design/spec docs/design.md — Full document", spec)
        self.assertNotIn("Required behavior", spec)
        self.assertIn("```diff", diff)
        pack = self.review(cli="grok")
        self.assertIn("Touched functions (hunk headers)", pack)
        self.assertNotIn("```diff", pack)
        self.assertNotIn("+    return 2", pack)
        self.assertIn("```diff", self.review(cli="kimi", format="structured"))

    def test_missing_specs_or_tests_report_at_top(self):
        self.add_review_change()
        for spec, expected in (("docs/design.md", "MISSING"), ("absent.md", "absent.md, MISSING")):
            with self.subTest(spec=spec):
                prompt = self.review(spec=spec, tests="MISSING")
                self.assertTrue(prompt.startswith("not found: " + expected))
                self.assertIn("# 5. Change", prompt)

    def test_references_from_all_sources_include_one_whole_spec(self):
        self.write(self.repo, "docs/spec.md", "# Design\n## 3A.2.5 First\nFirst requirement\n## 3A.2.5a Middle\nMiddle requirement\n## 3A.2.6 Last\nLast requirement\n## 3A.5 Other\nOther requirement\n## 9 Outside\nExcluded requirement\n## Tests\n| PT1 | One |\n| PT10 | Ten |\n| PT2 | Two |\n")
        self.commit(self.repo, "Implement §3A.5\n\nAcceptance PT2")
        for dash in ("–", "-"):
            with self.subTest(dash=dash):
                self.github(self.pr(f"Refs #2\nDesign: docs/spec.md [§3A.2.5{dash}§3A.2.6]\nPT1"),
                            [self.issue(2, "Also §3A.5 and PT2")])
                prompt = self.review(format="pack")
                requirements = prompt.split("# 4. Requirements")[1].split("# 5. Change")[0]
                self.assertIn("R1. Design/spec docs/spec.md — Full document", requirements)
                self.assertEqual(requirements.count((self.repo / "docs/spec.md").read_text()), 1)
                self.assertIn("| PT1 | One |", requirements)
                self.assertIn("| PT2 | Two |", requirements)
                self.assertIn("| PT10 | Ten |", requirements)
                self.assertIn("Excluded requirement", requirements)
                self.assertNotIn("not found:", prompt)

    def test_document_discovery_uses_only_named_or_edited_documents(self):
        for path, body in {
            "docs/other.md": "## 3A.5 Shared\nWrong tie\n",
            "docs/specs/right.md": "## 3A.5 Shared\nPreferred tie\n## 3A.6 More\nMatched two\n",
            "docs/design/wrong.md": "## 8 Wrong\nIrrelevant\n",
            "docs/named.md": "## 3A.5 Shared\nNamed document\n",
        }.items():
            self.write(self.repo, path, body)
        self.commit(self.repo, "Base docs")
        self.git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.write(self.repo, "src/core.py", "pass\n")
        self.commit(self.repo, "Implement §3A.5 and §3A.6")
        prompt = self.review()
        self.assertNotIn("Design/spec", prompt)
        self.github(self.pr("Refs #2"), [self.issue(2, "See [design](docs/named.md): §3A.5")])
        self.assertIn("Design/spec docs/named.md", self.review())
        self.github(self.pr("See [design](https://github.com/example/project/blob/main/docs/named.md): §3A.5"))
        self.assertIn("Design/spec docs/named.md", self.review())
        self.assertIn("Design/spec docs/other.md", self.review(spec="docs/other.md"))
        self.write(self.repo, "docs/design/wrong.md", "## 3A.5 Shared\nEdited design\n")
        self.commit(self.repo, "Update design")
        self.github()
        self.assertIn("Design/spec docs/design/wrong.md", self.review())

    def test_unresolved_references_are_reported_without_dropping_found_content(self):
        self.write(self.repo, "docs/spec.md", "## 3A.5 Found\nKnown requirement\n## Tests\n| PT4 | Known test |\n| PT400 | Different test |\n")
        self.commit(self.repo, "Implement §3A.5")
        self.github(self.pr("Design: docs/spec.md [§3A.5–§3A.9]\nPT4 PT40\nRefs #77"))
        fixtures = json.loads(self.fixtures.read_text())
        fixtures["api --method GET repos/example/project/issues/77"] = {"_error": "HTTP 404: Not Found"}
        self.fixtures.write_text(json.dumps(fixtures))
        prompt = self.review()
        top = prompt.split("# 1. Review pack")[0]
        for ref in ("PT40", "#77"):
            self.assertIn(ref, top)
        self.assertIn("Known requirement", prompt)
        self.assertIn("| PT4 | Known test |", prompt)
        self.assertNotIn("GitHub context unavailable", prompt)

    def test_no_gh_and_network_failure_keep_local_commits_spec_and_missing_issues(self):
        self.write(self.repo, "docs/spec.md", "## 2 Behavior\nLocal requirement\n## Tests\n| PT1 | Test requirement |\n")
        self.commit(self.repo, "Implement §2\n\nPT1 Full commit body")
        self.github(self.pr("PR body must be skipped"))
        with mock.patch.object(prepare.shutil, "which", return_value=None):
            prompt = self.review(spec="docs/spec.md")
        top = prompt.split("# 1. Review pack")[0]
        self.assertIn("sources 2–4", top)
        self.assertIn("gh is not installed", top)
        self.assertIn("Local requirement", prompt)
        self.assertIn("Full commit body", prompt)
        self.assertIn("Commit message", prompt)
        fixtures = json.loads(self.fixtures.read_text())
        fixtures["pr view --json url,title,body"] = {"_error": "network unavailable"}
        self.fixtures.write_text(json.dumps(fixtures))
        prompt = self.review()
        self.assertTrue(prompt.startswith("GitHub context unavailable"))
        self.assertIn("network unavailable", prompt)
        self.assertIn("Full commit body", prompt)
        self.assertNotIn("PR body must be skipped", prompt)

    def test_later_network_failure_keeps_already_collected_references(self):
        self.write(self.repo, "docs/spec.md", "## 2 Known\nLocal requirement\n")
        self.commit(self.repo, "Change")
        self.github(self.pr("Design: docs/spec.md [§2, §9]\nPT40\nRefs #2"), [self.issue(2)])
        fixtures = json.loads(self.fixtures.read_text())
        fixtures["api --method GET --paginate --slurp repos/example/project/issues/2/comments?per_page=100"] = {
            "_error": "network unavailable"}
        self.fixtures.write_text(json.dumps(fixtures))
        prompt = self.review()
        top = prompt.split("# 1. Review pack")[0]
        for token in ("PT40", "network unavailable", "issues/2/comments"):
            self.assertIn(token, top)
        self.assertIn("Local requirement", prompt)
        requirements = prompt.split("# 4. Requirements")[1].split("# 5. Change")[0]
        self.assertIn("PR description", requirements)
        self.assertIn("Issue #2", requirements)
        self.assertNotIn("#2", top)




class BaseResolutionTests(PrepareFixture, unittest.TestCase):
    def test_no_fetch_still_merges_resolved_base(self):
        self.write(self.repo, "feature.py", "pass\n")
        self.commit(self.repo, "Feature")
        feature = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.origin, "base.py", "pass\n")
        self.commit(self.origin, "Base")
        self.git(self.repo, "fetch", "origin")
        for command in ("fix", "pr"):
            for status, flags in (("owned", ()), ("external", ("--update",)), ("unknown", ("--update",))):
                with self.subTest(command=command, status=status), mock.patch.object(
                    prepare, "ownership", return_value=status + " example/project"
                ), mock.patch.object(prepare, "run", wraps=prepare.run) as calls:
                    self.git(self.repo, "checkout", "-B", "feature", feature)
                    code, out, err = self.invoke(command, str(self.repo), "--base", "origin/trunk", "--no-fetch", *flags)
                    self.assertEqual(code, 0, err)
                    self.assertEqual(self.git(self.repo, "rev-list", "--count", "HEAD..origin/trunk"), "0")
                    self.assertFalse(any(c.args[1:3] in (("git", "fetch"), ("git", "ls-remote")) for c in calls.call_args_list))

    def test_offline_uses_cached_default_and_skips_merge_for_all_commands(self):
        self.git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.git(self.repo, "remote", "set-url", "origin", str(self.root / "offline"))
        for command in ("review", "fix", "pr"):
            with self.subTest(command=command), mock.patch.object(prepare, "update") as update:
                code, out, err = self.invoke(command, str(self.repo))
                self.assertEqual(code, 0, err)
                head = self.git(self.repo, "rev-parse", "HEAD") if command == "review" else "HEAD"
                expected_range = (self.git(self.repo, "merge-base", "origin/trunk", head) + ".." + head
                                  if command == "review" else f"origin/trunk...{head}")
                self.assertIn(expected_range, out)
                self.assertIn("cached", err)
                update.assert_not_called()

    def test_failed_fetch_preserves_selected_base_and_skips_merge(self):
        original = prepare.run
        def fail_fetch(repo, *args):
            if args[:2] == ("git", "fetch"):
                return subprocess.CompletedProcess(args, 1, "", "network unavailable")
            return original(repo, *args)
        for command in ("review", "fix", "pr"):
            with self.subTest(command=command), mock.patch.object(prepare, "run", side_effect=fail_fetch), mock.patch.object(prepare, "update") as update:
                code, out, err = self.invoke(command, str(self.repo), "--base", "origin/trunk")
                self.assertEqual(code, 0, err)
                head = self.git(self.repo, "rev-parse", "HEAD") if command == "review" else "HEAD"
                expected_range = (self.git(self.repo, "merge-base", "origin/trunk", head) + ".." + head
                                  if command == "review" else f"origin/trunk...{head}")
                self.assertIn(expected_range, out)
                self.assertIn("cached", err)
                update.assert_not_called()

    def test_explicit_local_base_never_fetches(self):
        with mock.patch.object(prepare, "run", wraps=prepare.run) as calls:
            code, out, err = self.invoke("fix", str(self.repo), "--base", "HEAD")
        self.assertEqual(code, 0, err)
        self.assertFalse(any(c.args[1:3] == ("git", "fetch") for c in calls.call_args_list))

    def test_no_fetch_uses_the_supplied_base_without_network(self):
        with mock.patch.object(prepare, "run", wraps=prepare.run) as calls:
            code, out, err = self.invoke("review", str(self.repo), "--base", "origin/trunk", "--no-fetch")
        self.assertEqual(code, 0, err)
        self.assertFalse(any(c.args[1:3] in (("git", "fetch"), ("git", "ls-remote")) for c in calls.call_args_list))
        code, out, err = self.invoke("review", str(self.repo), "--no-fetch")
        self.assertEqual(code, 1)
        self.assertIn("--no-fetch requires --base", err)

    def test_rewritten_remote_default_is_fetched(self):
        self.git(self.origin, "checkout", "--orphan", "replacement")
        self.write(self.origin, "new.py", "pass\n")
        self.commit(self.origin, "Rewritten default")
        self.git(self.origin, "branch", "-M", "trunk")
        base = prepare.resolve_base(self.repo)[0]
        self.assertEqual(self.git(self.repo, "rev-parse", base), self.git(self.origin, "rev-parse", "HEAD"))

    def test_upstream_skill_documents_unknown_ownership_without_merging(self):
        skill = (SCRIPT.parents[2] / "upstream-contribution" / "SKILL.md").read_text()
        section = " ".join(skill.split("## 5.")[1].split("## 6.")[0].split())
        self.assertIn("external repositories or unknown ownership", section)
        self.assertIn("report how many commits the branch is behind without merging", section)
        self.assertIn("--update` forces a base merge", section)
        self.assertIn("Only confirmed owned repositories merge by default", section)
        self.assertIn("preparing a brief posts nothing", section)

    def test_remote_default_overrides_stale_local_head_and_is_fetched(self):
        self.git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.write(self.origin, "upstream.txt", "new upstream\n")
        self.commit(self.origin, "Upstream advances")
        base, remote, fresh = prepare.resolve_base(self.repo)
        self.assertEqual((base, remote, fresh), ("origin/trunk", "origin", True))
        self.assertEqual(self.git(self.repo, "rev-parse", base), self.git(self.origin, "rev-parse", "HEAD"))

    def test_fork_prefers_upstream_and_explicit_base_wins(self):
        upstream = self.root / "upstream"
        self.git(self.root, "clone", str(self.origin), str(upstream))
        self.git(upstream, "branch", "-m", "stable")
        self.git(self.repo, "remote", "add", "upstream", str(upstream))
        self.assertEqual(prepare.resolve_base(self.repo), ("upstream/stable", "upstream", True))
        self.assertEqual(prepare.resolve_base(self.repo, "origin/trunk"), ("origin/trunk", "origin", True))

    def test_fallback_main_when_remote_head_is_unadvertised(self):
        self.git(self.origin, "branch", "-m", "main")
        bare = self.root / "bare"
        self.git(self.root, "clone", "--bare", str(self.origin), str(bare))
        self.git(bare, "symbolic-ref", "HEAD", "refs/heads/missing")
        self.git(self.repo, "remote", "set-url", "origin", str(bare))
        self.assertEqual(prepare.resolve_base(self.repo), ("origin/main", "origin", True))

    def test_local_checkout_without_remote_accepts_explicit_base(self):
        self.git(self.repo, "remote", "remove", "origin")
        self.assertEqual(prepare.resolve_base(self.repo, "HEAD"), ("HEAD", None, True))
        with self.assertRaisesRegex(prepare.PrepareError, "specify --base"):
            prepare.resolve_base(self.repo)

    def test_web_links_use_base_remote_and_head_sha(self):
        head = self.git(self.repo, "rev-parse", "HEAD")
        for remote, route in [("git@github.com:example/project.git", "/blob/"),
                              ("ssh://git@gitlab.com/example/group/project.git", "/-/blob/")]:
            self.git(self.repo, "remote", "set-url", "origin", remote)
            url = prepare.web_remote(self.repo, "origin")
            result = prepare.link(url, head, "src/has space.py", 3)
            self.assertIn(f"{route}{head}/src/has%20space.py#L3", result)
        self.assertEqual(prepare.link(None, head, "src/a.py", 3), "src/a.py:3")

    def test_fix_merge_conflict_stops_and_leaves_merge_in_progress(self):
        self.write(self.repo, "src/core.py", "feature change\n")
        self.commit(self.repo, "Feature")
        self.write(self.origin, "src/core.py", "base change\n")
        self.commit(self.origin, "Base")
        code, out, err = self.invoke("fix", str(self.repo), "--update")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("range: origin/trunk...HEAD", err)
        self.assertIn("merge left in progress", err)
        self.assertIn("src/core.py", err)
        self.git(self.repo, "rev-parse", "--verify", "MERGE_HEAD")

    def test_external_fix_and_pr_report_behind_without_merging(self):
        self.write(self.repo, "feature.py", "pass\n")
        self.commit(self.repo, "Feature")
        feature = self.git(self.repo, "rev-parse", "HEAD")
        for n in range(2):
            self.write(self.origin, "upstream.py", f"value = {n}\n")
            self.commit(self.origin, f"Base {n}")
        for command in ("fix", "pr"):
            with self.subTest(command=command), mock.patch.object(
                prepare, "ownership", return_value="external example/project"
            ) as ownership:
                code, out, err = self.invoke(command, str(self.repo))
                self.assertEqual(code, 0, err)
                self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), feature)
                self.assertEqual(self.git(self.repo, "rev-list", "--count", "HEAD..origin/trunk"), "2")
                self.assertIn("2 commit(s) behind origin/trunk", out)
                self.assertIn("operator", out)
                self.assertIn("--update", out)
                ownership.assert_called_once_with(self.repo.resolve(), "origin")

    def test_owned_and_explicit_external_updates_merge_for_fix_and_pr(self):
        self.write(self.repo, "feature.py", "pass\n")
        self.commit(self.repo, "Feature")
        feature = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.origin, "upstream.py", "pass\n")
        self.commit(self.origin, "Base")
        for command in ("fix", "pr"):
            for status, flags in (("owned", ()), ("external", ("--update",))):
                with self.subTest(command=command, status=status), mock.patch.object(
                    prepare, "ownership", return_value=status + " example/project"
                ) as ownership:
                    self.git(self.repo, "checkout", "-B", f"{command}-{status}", feature)
                    code, out, err = self.invoke(command, str(self.repo), *flags)
                    self.assertEqual(code, 0, err)
                    self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^1"), feature)
                    self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^2"), self.git(self.origin, "rev-parse", "HEAD"))
                    ownership.assert_called_once_with(self.repo.resolve(), "origin")

    def test_unknown_ownership_skips_merge_reports_behind_and_update_forces(self):
        self.write(self.repo, "feature.py", "pass\n")
        self.commit(self.repo, "Feature")
        feature = self.git(self.repo, "rev-parse", "HEAD")
        for n in range(2):
            self.write(self.origin, "upstream.py", f"value = {n}\n")
            self.commit(self.origin, f"Base {n}")
        (self.binaries / "gh").write_text("#!/bin/sh\necho 'network unavailable' >&2\nexit 2\n")
        for command in ("fix", "pr"):
            for unavailable in (True, False):
                with self.subTest(command=command, no_gh=unavailable), mock.patch.object(
                    prepare, "web_remote", return_value="https://github.com/example/project"
                ), mock.patch.object(prepare.shutil, "which", return_value=None if unavailable else str(self.binaries / "gh")):
                    self.git(self.repo, "checkout", "-B", "feature", feature)
                    code, out, err = self.invoke(command, str(self.repo))
                    self.assertEqual(code, 0, err)
                    self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), feature)
                    self.assertIn("unknown", out)
                    self.assertIn("2 commit(s) behind origin/trunk", out)
                    self.assertIn("Base merge skipped", out)
                    self.assertIn("--update", out)
                    code, out, err = self.invoke(command, str(self.repo), "--update")
                    self.assertEqual(code, 0, err)
                    self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^1"), feature)
                    self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^2"),
                                     self.git(self.origin, "rev-parse", "HEAD"))

    def test_fix_merges_without_rebasing_and_lists_reviews_without_running_tests(self):
        self.write(self.repo, "tests/test_feature.py", "raise RuntimeError('must not run')\n")
        self.commit(self.repo, "Feature")
        feature = self.git(self.repo, "rev-parse", "HEAD")
        self.write(self.origin, "upstream.py", "pass\n")
        self.commit(self.origin, "Base")
        code, out, err = self.invoke("fix", str(self.repo), "--update", "--reviews", "review-a.md", "review-b.md")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^1"), feature)
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^2"), self.git(self.origin, "rev-parse", "HEAD"))
        self.assertIn("test: tests/test_feature.py", out)
        self.assertIn("declared gates", out)
        self.assertNotIn("pytest", out)
        self.assertIn("review-a.md\nreview-b.md", out)

    def test_pr_brief_works_without_gh_and_classifies_owned_external(self):
        self.write(self.repo, "tests/test_new.py", "assert True\n")
        self.commit(self.repo, "Add regression")
        with mock.patch.object(prepare.shutil, "which", return_value=None):
            code, out, err = self.invoke("pr", str(self.repo))
        self.assertEqual(code, 0, err)
        self.assertIn("## Commits", out)
        self.assertIn("Add regression", out)
        self.assertIn("unknown", out)
        self.assertIn("Nothing is posted without operator approval", out)
        self.git(self.repo, "remote", "set-url", "origin", "https://github.com/example/project.git")
        for status, returncode in [("owned", 0), ("external", 1)]:
            with mock.patch.object(prepare.shutil, "which", return_value="gh"), mock.patch.object(
                prepare, "run", return_value=subprocess.CompletedProcess([], returncode, status + " example/project\n", "")
            ) as run:
                with mock.patch.object(prepare, "web_remote", return_value="https://github.com/example/project"):
                    self.assertEqual(prepare.ownership(self.repo, "origin"), status + " example/project")
                self.assertTrue(run.call_args.args[2].endswith("repo-ownership.sh"))

    def test_review_includes_diff_telemetry_and_test_bloat_red_flags(self):
        self.write(self.repo, "src/core.py", "def ok():\n    return 1\n")
        self.write(self.repo, "tests/test_monolith.py",
                   "def test_giant():\n" + "".join("    x = 1\n" for _ in range(125)))
        self.commit(self.repo, "Add monolithic test")
        out = self.review()
        self.assertIn("Diff telemetry (", out)
        self.assertIn("TEST_MONOLITH", out)
        self.assertIn("Automated hygiene and test-discipline red flags", out)


def load_tests(loader, tests, pattern):
    PrepareTests.setUpClass()
    return tests


if __name__ == "__main__":
    unittest.main()
