from prompt_test_support import (
    Path,
    hashlib,
    io,
    json,
    os,
    shutil,
    re,
    subprocess,
    sys,
    tempfile,
    unittest,
    patch,
    prompt,
    SCRIPT,
    ROOT,
    invoke_prompt,
)

class PromptTest(unittest.TestCase):
    def run_prompt(self, *args, text="", script=SCRIPT, cwd=None):
        if cwd is not None:
            return subprocess.run([sys.executable, str(script), *args], stdin=None, input=text,
                                  capture_output=True, text=True, timeout=5, cwd=cwd)
        result = invoke_prompt(args, script.parents[3], text.encode())
        result.stdout, result.stderr = result.stdout.decode(), result.stderr.decode()
        return result

    def fixture(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        script = root / "skills/pr-ready/scripts/prompt.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, script)
        return root, script

    def assert_failure(self, result, message):
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn(message, result.stderr)

    def test_every_role_expands_with_scoped_code_change_rules(self):
        roles = sorted((ROOT / "prompts/roles").glob("*.md"))
        authoring_roles = {"implementer", "fixer"}
        narrow_roles = {"auditor", "reviewer"}
        self.assertEqual({role.stem for role in roles}, {
            "advisor", "audit-fixer", "audit-gap-check", "audit-map", "audit-rater",
            "audit-relations", "audit-reproducer", "audit-triager",
            "auditor", "checker", "fixer", "implementer", "reviewer", "triager",
        })
        shared_skills = {p.name: p for p in (ROOT / "prompts/skills").glob("*.md")}
        common_skills = [p for name, p in shared_skills.items()
                         if name not in ("test-discipline.md", "local-builds.md")]
        for role in roles:
            with self.subTest(role=role.name):
                result = self.run_prompt(str(role.relative_to(ROOT)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotRegex(result.stdout, r"(?m)^@rule ")
                for rule in common_skills:
                    self.assertEqual(result.stdout.count(rule.read_text()), 1)
                if role.stem in authoring_roles:
                    self.assertEqual(result.stdout.count(shared_skills["test-discipline.md"].read_text()), 1)
                    self.assertEqual(result.stdout.count(shared_skills["local-builds.md"].read_text()), 1)
                    self.assertEqual(result.stdout.count((ROOT / "rules/git.md").read_text()), 1)
                elif role.stem in narrow_roles:
                    self.assertEqual(result.stdout.count(shared_skills["test-discipline.md"].read_text()), 0)
                    self.assertEqual(result.stdout.count(shared_skills["local-builds.md"].read_text()), 0)
                    self.assertEqual(result.stdout.count((ROOT / "rules/git.md").read_text()), 0)
                else:
                    self.assertEqual(result.stdout.count(shared_skills["test-discipline.md"].read_text()), 1)
                    self.assertEqual(result.stdout.count(shared_skills["local-builds.md"].read_text()), 0)
                    self.assertEqual(result.stdout.count((ROOT / "rules/git.md").read_text()), 1)

    def test_checker_uses_shared_classes_with_cost_exception_once(self):
        role = ROOT / "prompts/roles/checker.md"
        result = self.run_prompt(str(role.relative_to(ROOT)))
        self.assertEqual(result.returncode, 0, result.stderr)
        classes = (ROOT / "prompts/util/triage-classes.md").read_text()
        self.assertEqual(result.stdout.count(classes), 1)
        self.assertIn("FIX-NOW even if the fix adds an index", result.stdout)
        for duplicate in ("only FIX-NOW items block", "new mechanism", "nitpicks are dropped"):
            self.assertNotIn(duplicate, role.read_text())

    def test_triage_roles_expand_shared_obligations_once(self):
        owner = "prompts/util/triage-rules.md"
        for role in ("triager", "audit-triager", "checker"):
            for args in ((), ("--session",)):
                with self.subTest(role=role, args=args):
                    result = self.run_prompt(*args, "--list", f"prompts/roles/{role}.md")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.splitlines().count(owner), 1)
                    expanded = self.run_prompt(*args, f"prompts/roles/{role}.md")
                    self.assertEqual(expanded.returncode, 0, expanded.stderr)
                    self.assertEqual(expanded.stdout.count((ROOT / owner).read_text()), 1)

    def test_panel_roles_have_identical_leading_include_graphs(self):
        heads = [(ROOT / f"prompts/roles/{role}.md").read_text().split("\n\n", 1)[0].splitlines()
                 for role in ("reviewer", "triager")]
        self.assertEqual(heads[0], heads[1])
        self.assertEqual(len(heads[0]), 12)
        for line in heads[0]:
            self.assertIsNotNone(prompt.INCLUDE.fullmatch(line))

    def test_panel_role_sections_and_stdin_keep_complete_expansion(self):
        shared = ["prompts/util/panel-loading.md", "rules/writing.md",
                  "rules/priority-labels.md", "prompts/util/finding-rules.md",
                  "prompts/util/cost-defect.md", "prompts/util/cost-and-design.md",
                  "prompts/util/external-writes.md", "prompts/skills/code-canon.md",
                  "prompts/skills/rust-canon.md", "prompts/skills/native-first.md", "prompts/skills/no-fortification.md",
                  "prompts/skills/naming-defaults.md"]
        own = {"reviewer": ["prompts/util/code-intel-review.md", "prompts/util/review-bar.md", "prompts/util/review-report.md"],
               "triager": ["prompts/util/triage-classes.md", "prompts/util/triage-rules.md",
                           "prompts/util/issue-report.md", "prompts/skills/test-discipline.md",
                           "rules/git.md", "prompts/util/issue-form.md"]}
        for role in own:
            with self.subTest(role=role):
                path = f"prompts/roles/{role}.md"
                whole, used = prompt.expand(file=path)
                self.assertEqual(used, [path, *shared, *own[role]])
                common, instructions, split_used = prompt.expand_role(path)
                self.assertEqual(common + instructions, whole)
                self.assertEqual(split_used, used)
                result = self.run_prompt(text=f"@rule house-rules:{path}\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, whole)

    def test_role_split_preserves_newlines_and_suppresses_repeated_includes(self):
        root, _ = self.fixture()
        (root / "shared.md").write_bytes(b"Shared\r\n")
        role = "prompts/roles/reviewer.md"
        (root / role).parent.mkdir(parents=True)
        for text in (b"@rule house-rules:shared.md\r\n\r\nOwn\r\n@rule house-rules:shared.md\n",
                     b"Own\n@rule house-rules:shared.md", b"@rule house-rules:shared.md", b""):
            with self.subTest(text=text):
                (root / role).write_bytes(text)
                common, instructions, used = prompt.expand_role(role, root=root)
                whole, expected_used = prompt.expand(file=role, root=root)
                self.assertEqual(common + instructions, whole)
                self.assertEqual(used, expected_used)

    def test_preparer_context_refuses_unknown_role(self):
        with self.assertRaisesRegex(prompt.PromptError, "role.*unknown"):
            prompt.preparer_context({"role": "unknown", "full": False, "documentation": False})

    def test_stdin_preserves_whole_files_titles_and_newlines(self):
        root, script = self.fixture()
        (root / "child.md").write_bytes(b"Title\r\n\r\nBody")
        result = subprocess.run(
            [sys.executable, str(script)], stdin=None, input=b"Before\r\n@rule house-rules:child.md\r\nAfter\n",
            capture_output=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"Before\r\nTitle\r\n\r\nBodyAfter\n")

    def test_file_argument_is_repo_relative_and_independent_of_cwd(self):
        root, script = self.fixture()
        (root / "entry.md").write_text("Heading\n\n@rule house-rules:child.md\n")
        (root / "child.md").write_text("Body\n")
        result = self.run_prompt("entry.md", script=script, cwd="/")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Heading\n\nBody\n")

    def test_list_is_depth_first_first_include_order(self):
        root, script = self.fixture()
        (root / "entry.md").write_text("@rule house-rules:a.md\n@rule house-rules:b.md\n")
        (root / "a.md").write_text("@rule house-rules:b.md\n")
        (root / "b.md").write_text("Body\n")
        result = self.run_prompt("--list", "entry.md", script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "entry.md\na.md\nb.md\n")
        stdin = self.run_prompt("--list", text="@rule house-rules:a.md\n", script=script)
        self.assertEqual(stdin.stdout, "a.md\nb.md\n")

    def test_missing_include_fails_without_partial_output(self):
        self.assert_failure(self.run_prompt(text="Before\n@rule house-rules:missing.md\n"),
                            "missing.md")

    def test_empty_include_fails(self):
        self.assert_failure(self.run_prompt(text="@rule house-rules:\n"), "root")

    def test_nul_include_fails_without_partial_output(self):
        for path in ("/outside\x00.md", "child\x00.md"):
            for args in ((), ("--list",)):
                with self.subTest(path=path, args=args):
                    self.assert_failure(
                        self.run_prompt(*args, text="@rule house-rules:" + path + "\n"),
                        "NUL",
                    )

    def test_missing_input_file_fails(self):
        self.assert_failure(self.run_prompt("missing.md"), "missing.md")

    def test_section_reference_fails(self):
        for path in ("rules/core.md#prime-rules", "missing.md#section"):
            with self.subTest(path=path):
                self.assert_failure(self.run_prompt(text="@rule house-rules:" + path + "\n"),
                                    "section")

    def test_outside_root_fails(self):
        for path in ("../outside.md", "/etc/passwd"):
            with self.subTest(path=path):
                self.assert_failure(self.run_prompt(text="@rule house-rules:" + path + "\n"),
                                    "root")

    def test_symlink_outside_root_fails(self):
        root, script = self.fixture()
        (root / "escape.md").symlink_to(root.parent / "outside.md")
        self.assert_failure(self.run_prompt(text="@rule house-rules:escape.md\n", script=script),
                            "root")

    def test_cycle_fails_without_partial_output(self):
        root, script = self.fixture()
        (root / "a.md").write_text("Before\n@rule house-rules:b.md\n")
        (root / "b.md").write_text("@rule house-rules:a.md\n")
        self.assert_failure(self.run_prompt("a.md", script=script), "cycle")
        self.assert_failure(self.run_prompt("--list", "a.md", script=script), "cycle")

    def test_only_exact_include_lines_expand(self):
        original = " @rule house-rules:missing.md\nText @rule house-rules:missing.md\n"
        result = self.run_prompt(text=original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, original)

    def test_same_input_is_byte_identical(self):
        text = "@rule house-rules:INDEX.md\n"
        first = self.run_prompt(text=text)
        second = self.run_prompt(text=text)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_skills_and_util_are_leaf_files(self):
        for folder in ("skills", "util"):
            for path in (ROOT / "prompts" / folder).glob("*.md"):
                self.assertNotRegex(path.read_text(), r"(?m)^@rule ")


class CompleteWorkerPackTest(unittest.TestCase):
    def run_prompt(self, *args, text="", script=SCRIPT):
        if script != SCRIPT:
            return PromptTest.run_prompt(self, *args, text=text, script=script)
        entry = next((arg for arg in args if not arg.startswith("--")), None)
        result, used = prompt.expand(text, file=entry, session="--session" in args)
        output = "".join(path + "\n" for path in used) if "--list" in args else result
        return subprocess.CompletedProcess(args, 0, output, "")

    fixture = PromptTest.fixture
    assert_failure = PromptTest.assert_failure
    shared = ("rules/writing.md", "rules/priority-labels.md")

    def test_stdin_role_text_has_the_same_loading_header_as_file_input(self):
        for role in sorted((ROOT / "prompts/roles").glob("*.md")):
            for session in (False, True):
                args = ("--session",) if session else ()
                with self.subTest(role=role.stem, session=session):
                    result = PromptTest.run_prompt(self, *args, text=role.read_text())
                    expected = self.run_prompt(*args, role.relative_to(ROOT).as_posix())
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(result.stdout.startswith(
                        "Loading path: session" if session else "Loading path: compiled shared rules"))
                    self.assertEqual(result.stdout, expected.stdout)

    def test_both_loading_paths_preserve_roles_and_every_review_lens(self):
        for role in sorted((ROOT / "prompts/roles").glob("*.md")):
            for session in (False, True):
                args = ("--session",) if session else ()
                entry = str(role.relative_to(ROOT))
                with self.subTest(role=role.stem, session=session):
                    result = self.run_prompt(*args, entry)
                    used = self.run_prompt(*args, "--list", entry)
                    self.assertIn("Loading path: session" if session else
                                  "Loading path: compiled shared rules", result.stdout)
                    first_text = next(line for line in role.read_text().splitlines()
                                      if line and not line.startswith("@rule "))
                    self.assertIn(first_text, result.stdout)
                    for owner in self.shared:
                        self.assertEqual(used.stdout.splitlines().count(owner), 0 if session else 1)
                        self.assertEqual(result.stdout.count((ROOT / owner).read_text()),
                                         0 if session else 1)
                    self.assertNotIn("rules/session-writing.md", used.stdout)
                    self.assertNotIn("skills/agent-lanes/", used.stdout)
        for lens in sorted((ROOT / "prompts/lenses").glob("*.md")):
            source = ("@rule house-rules:prompts/roles/reviewer.md\n"
                      f"@rule house-rules:{lens.relative_to(ROOT).as_posix()}\n")
            for session in (False, True):
                with self.subTest(lens=lens.stem, session=session):
                    args = ("--session",) if session else ()
                    result = self.run_prompt(*args, text=source)
                    # A lens may include another lens; compare its expanded text.
                    expansion = prompt.Expansion(prompt.WorkingTree(ROOT), session=session)
                    body = expansion.visit(lens.relative_to(ROOT).as_posix())
                    self.assertEqual(result.stdout.count(body), 1)
                    for owner in self.shared:
                        self.assertEqual(result.stdout.count((ROOT / owner).read_text()),
                                         0 if session else 1)

    def test_session_omits_rules_directory_and_still_rejects_missing_owners(self):
        root, script = self.fixture()
        (root / "rules").mkdir()
        for owner in self.shared:
            path = root / owner
            path.write_text(f"{owner}\n")
        (root / "rules/other.md").write_text("Other rule\n")
        source = "".join(f"@rule house-rules:{owner}\n" for owner in self.shared)
        source += "@rule house-rules:rules/other.md\n"
        result = self.run_prompt("--session", text=source, script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Loading path: session; shared rules come from the live "
                         "House Rules index.\n\n")
        used = self.run_prompt("--session", "--list", text=source, script=script)
        self.assertEqual(used.stdout, "")
        for owner in self.shared:
            path = root / owner
            content = path.read_text()
            path.unlink()
            for args in ((), ("--session",), ("--session", "--list")):
                with self.subTest(owner=owner, args=args):
                    self.assert_failure(self.run_prompt(*args, text=source, script=script), owner)
            path.write_text(content)

    def test_rule_citations_resolve_through_pack_or_declared_session_owners(self):
        index = (ROOT / "INDEX.md").read_text().split("## Always load", 1)[1].split("## Load when", 1)[0]
        declared = set(re.findall(r"\((rules/[^)]+)\)", index))
        self.assertTrue(set(self.shared).issubset(declared))
        # Resolve links at their source; compiled text does not retain source directories.
        for role in (ROOT / "prompts/roles").glob("*.md"):
            for session in (False, True):
                args = ("--session",) if session else ()
                used = self.run_prompt(*args, "--list", str(role.relative_to(ROOT)))
                expanded = set(used.stdout.splitlines())
                available = expanded | (declared if session else set())
                for name in expanded:
                    path = ROOT / name
                    text = path.read_text()
                    targets = set(re.findall(r"rules/[a-z-]+\.md", text))
                    for target in re.findall(r"\[[^]]+\]\(([^)#]+)(?:#[^)]*)?\)", text):
                        if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                            continue
                        resolved = (path.parent / target).resolve()
                        if resolved.is_relative_to(ROOT):
                            targets.add(str(resolved.relative_to(ROOT)))
                    for target in targets:
                        with self.subTest(role=role.stem, session=session, source=name, target=target):
                            self.assertIn(target, available)
                            self.assertTrue((ROOT / target).is_file())

    def test_shared_rule_text_has_one_owner_and_session_instructions_stay_separate(self):
        samples = {
            "rules/writing.md": ("Support claims with evidence.",
                                 "Label claims `FACT`, `ASSUMPTION`, `ESTIMATE`, `ASSESSMENT` or `DECISION`."),
            "rules/git.md": ("Stage explicit files.", "Never use `git add -A`.",
                             "Agents push to our own fork only after local review rounds "
                             "that apply the same rules as Warden."),
            "rules/priority-labels.md": tuple(f"Classify P{i} as" for i in range(4)),
            "rules/session-writing.md": ("Questions the operator must answer come after the explanation.",
                                         "In chat, show a local file's absolute path as the link text."),
        }
        for owner, sentences in samples.items():
            for sentence in sentences:
                owners = [str(p.relative_to(ROOT)) for folder in ("rules", "skills", "prompts")
                          for p in (ROOT / folder).rglob("*.md")
                          if sentence in " ".join(p.read_text().split())]
                with self.subTest(sentence=sentence):
                    self.assertEqual(owners, [owner])
        for role in (ROOT / "prompts/roles").glob("*.md"):
            result = self.run_prompt(str(role.relative_to(ROOT)))
            self.assertNotIn("Questions the operator must answer", result.stdout)
            self.assertNotIn("In chat, show a local file", result.stdout)

    def test_all_roles_use_supplied_parts_and_checker_has_its_own_identity(self):
        for role in (ROOT / "prompts/roles").glob("*.md"):
            result = self.run_prompt(str(role.relative_to(ROOT)))
            for clause in ("repository rules part", "task part", "work item's Decisions and Pre-flight",
                           "has no rules of its own", "report that absence once"):
                with self.subTest(role=role.stem, clause=clause):
                    self.assertIn(clause, result.stdout)
            self.assertNotIn("do not load House Rules", result.stdout)
            self.assertNotIn("Follow the repository's AGENTS.md", result.stdout)
            self.assertNotIn("rule files supplied or named", result.stdout)
        checker = (ROOT / "prompts/roles/checker.md").read_text()
        self.assertTrue(checker.startswith("You are the CHECKER"))
        self.assertNotIn("You are the TRIAGER", checker)

    def test_review_boundaries_and_worker_merge_gate_survive_both_variants(self):
        for session in (False, True):
            args = ("--session",) if session else ()
            reviewer = self.run_prompt(*args, "prompts/roles/reviewer.md")
            self.assertIn("Warden reviewers run no builds or tests.", reviewer.stdout)
            self.assertIn("read-only", reviewer.stdout)
            self.assertIn("model provider", reviewer.stdout)
            self.assertIn("at most one targeted test", reviewer.stdout)
            for role in ("implementer", "fixer"):
                result = self.run_prompt(*args, f"prompts/roles/{role}.md")
                self.assertIn("In a repository without PR CI", result.stdout)
                self.assertIn("full declared local gate on the pinned toolchain", result.stdout)
                self.assertNotIn("Merge eligibility follows pr-ready", result.stdout)

    def test_cost_definition_reaches_all_three_roles_once(self):
        owner = ROOT / "prompts/util/cost-defect.md"
        self.assertTrue(owner.is_file())
        definition = owner.read_text()
        self.assertIn("A cost defect is work per operation", definition)
        self.assertNotIn("A cost defect is work per operation",
                         (ROOT / "prompts/util/triage-classes.md").read_text())
        for role in ("reviewer", "triager", "checker"):
            for args in ((), ("--session",)):
                result = self.run_prompt(*args, f"prompts/roles/{role}.md")
                self.assertEqual(result.stdout.count(definition), 1)


class CollectionAcceptanceTest(unittest.TestCase):
    def test_collection_is_at_repository_root(self):
        self.assertTrue((ROOT / "prompts/README.md").is_file())
        self.assertFalse((ROOT / "skills/pr-ready/prompts").exists())
        result = PromptTest().run_prompt("prompts/roles/reviewer.md", cwd="/")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_code_change_rules_are_skills_without_common_folder(self):
        self.assertFalse((ROOT / "prompts/common").exists())
        self.assertTrue((ROOT / "prompts/util").is_dir())
        self.assertFalse((ROOT / "prompts/utils").exists())

    def test_lenses_are_pure_prompts_and_config_covers_every_lens(self):
        config = SCRIPT.with_name("review-panel.lenses")
        rows = [line.split() for line in config.read_text().splitlines() if line.strip()]
        lenses = sorted((ROOT / "prompts/lenses").glob("*.md"))
        self.assertEqual(sorted(row[0] for row in rows), sorted(p.stem for p in lenses))
        for path in lenses:
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(), r"(?m)^(---|lens:|family:|sandbox:)")

    def test_issue_report_and_form_expand_once_for_checker_and_triager(self):
        contract_path = ROOT / "prompts/util/issue-report.md"
        form_path = ROOT / "prompts/util/issue-form.md"
        self.assertTrue(contract_path.is_file())
        self.assertTrue(form_path.is_file())
        contract = contract_path.read_text()
        form = form_path.read_text()
        for role in ("checker", "triager"):
            with self.subTest(role=role):
                includes = PromptTest().run_prompt("--list", f"prompts/roles/{role}.md")
                self.assertEqual(includes.returncode, 0, includes.stderr)
                listed = includes.stdout.splitlines()
                self.assertNotIn("skills/operator-writing/references/github-text.md", listed)
                self.assertEqual(listed.count("prompts/util/issue-report.md"), 1)
                self.assertEqual(listed.count("prompts/util/issue-form.md"), 1)
                result = PromptTest().run_prompt(f"prompts/roles/{role}.md")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count(contract), 1)
                self.assertEqual(result.stdout.count(form), 1)

    def test_role_prompts_include_only_files_warden_stages(self):
        # Warden stages only prompts/, rules/ and skills/pr-ready/ from the qualified commit; an
        # include outside them fails Warden's preparation (2026-10-06: every triager failed this way).
        for role in sorted((ROOT / "prompts/roles").glob("*.md")):
            with self.subTest(role=role.name):
                includes = PromptTest().run_prompt("--list", f"prompts/roles/{role.name}")
                self.assertEqual(includes.returncode, 0, includes.stderr)
                for path in includes.stdout.split():
                    self.assertTrue(path.startswith(("prompts/", "rules/", "skills/pr-ready/")), path)

    def test_checker_includes_check_round_instructions_once(self):
        result = PromptTest().run_prompt("prompts/roles/checker.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        check_round = (ROOT / "prompts/util/check-round.md").read_text()
        self.assertEqual(result.stdout.count(check_round), 1)


class RuleOwnershipTest(unittest.TestCase):
    root = SCRIPT.parents[3]

    def text(self, path):
        return " ".join((self.root / path).read_text().split())

    def test_design_findings_reach_review_roles_once(self):
        design = self.text("prompts/util/cost-and-design.md")
        for role in ("triager", "checker", "reviewer"):
            with self.subTest(role=role):
                result = PromptTest().run_prompt(f"prompts/roles/{role}.md")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(" ".join(result.stdout.split()).count(design), 1)

    def test_premise_check_has_one_home_in_design_lens_packs(self):
        check = self.text("prompts/util/premise-check.md")
        for lens in ("design-spec", "design"):
            source = ("@rule house-rules:prompts/roles/reviewer.md\n"
                      f"@rule house-rules:prompts/lenses/{lens}.md\n")
            for session in (False, True):
                with self.subTest(lens=lens, session=session):
                    result, _ = prompt.expand(source, session=session)
                    self.assertEqual(" ".join(result.split()).count(check), 1)

    def test_lenses_need_no_forbidden_skill_loads(self):
        for path in (ROOT / "prompts/lenses").glob("*.md"):
            with self.subTest(path=path.name):
                self.assertNotIn("@rule house-rules:skills/spec-writing/", path.read_text())
        design = self.text("prompts/lenses/design-spec.md")
        self.assertIn("@rule house-rules:prompts/lenses/naming-readability.md", design)

    def test_document_review_roles_get_readability_from_staged_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            for folder in ("prompts", "rules", "skills/pr-ready"):
                shutil.copytree(ROOT / folder, stage / folder)
            script = stage / "skills/pr-ready/scripts/prompt.py"
            for role in ("reviewer", "triager", "checker"):
                with self.subTest(role=role):
                    text = (f"@rule house-rules:prompts/roles/{role}.md\n"
                            "@rule house-rules:prompts/lenses/naming-readability.md\n")
                    listed = PromptTest().run_prompt("--list", text=text, script=script, cwd=stage)
                    self.assertEqual(listed.returncode, 0, listed.stderr)
                    self.assertEqual(listed.stdout.splitlines().count("prompts/lenses/naming-readability.md"), 1)
            skill = PromptTest().run_prompt(text="@rule house-rules:skills/spec-writing/SKILL.md\n",
                                            script=script, cwd=stage)
            self.assertEqual(skill.returncode, 2)

    def test_repair_order_has_one_home_and_reaches_every_role_once(self):
        canon = self.text("prompts/skills/no-fortification.md")
        for role in (ROOT / "prompts/roles").glob("*.md"):
            with self.subTest(role=role.name):
                result = PromptTest().run_prompt(str(role.relative_to(ROOT)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(" ".join(result.stdout.split()).count(canon), 1)
        self.assertIn("../prompts/skills/no-fortification.md", self.text("rules/outcome.md"))

    def test_external_write_prohibition_reaches_every_role_once(self):
        contract = (ROOT / "prompts/util/external-writes.md").read_text()
        for role in (ROOT / "prompts/roles").glob("*.md"):
            with self.subTest(role=role.name):
                result = PromptTest().run_prompt(str(role.relative_to(ROOT)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count(contract), 1)


class AnsweredRestoreTest(unittest.TestCase):
    def text(self, path):
        return " ".join((ROOT / path).read_text().split())

    def test_cost_canon_pointer_resolves(self):
        source = ROOT / "prompts/util/cost-and-design.md"
        rules = self.text("prompts/util/cost-and-design.md")
        for target in ("../skills/native-first.md", "../skills/no-fortification.md"):
            with self.subTest(target=target):
                self.assertIn(target, rules)
                self.assertTrue((source.parent / target).is_file())


class RuleIndexTest(unittest.TestCase):
    def test_index_contains_only_purpose_precedence_and_load_lines(self):
        purpose = {
            "House Rules provides shared operating rules and task-specific skills.",
            "This file is its index.",
            "- Repository instructions and explicit operator choices override House Rules when they conflict.",
            "- Both stay subject to the host instruction hierarchy, permissions, access, and approval controls.",
            "- A repository override may tighten or loosen any House Rules rule, including a security rule, and names the rule it changes.",
            "At session start and after every reset or compaction, read these files in full:",
        }
        section = ""
        for line in (ROOT / "INDEX.md").read_text().splitlines():
            if line.startswith("## "):
                section = line[3:]
            if not line or line.startswith("#") or line in purpose:
                continue
            with self.subTest(line=line):
                if section == "Always load":
                    self.assertRegex(line, r"^- \[[^]]+\]\(rules/(?:core|outcome|delivery|writing|git|priority-labels|session-writing)\.md\)$")
                else:
                    self.assertRegex(line, r"^- [^:]+: load \[[^]]+\]\([^)]+\)\.$")


    def test_index_loads_every_skill_and_rule_file_with_resolving_relative_links(self):
        index = (ROOT / "INDEX.md").read_text()
        targets = re.findall(r"\[[^]]+\]\(([^)]+)\)", index)
        required = {"rules/core.md", "rules/outcome.md", "rules/delivery.md", "rules/writing.md",
                    "rules/git.md", "rules/priority-labels.md", "rules/session-writing.md",
                    "rules/opsec.md", "rules/operator-assets.md", "rules/session-context.md",
                    "rules/specifications.md", "prompts/skills/code-canon.md",
                    "prompts/skills/local-builds.md", "STRUCTURE.md", "PREFERENCES.md"}
        required.update(str(path.relative_to(ROOT))
                        for path in (ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual(set(targets), required)
        self.assertEqual(len(targets), len(required))
        for target in targets:
            with self.subTest(target=target):
                self.assertFalse(Path(target).is_absolute())
                self.assertNotRegex(target, r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
                self.assertTrue((ROOT / target).is_file())



class ProfilePackTest(unittest.TestCase):
    def test_profiles_compile_flat_and_prefix_cache_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_a = root / "repo-a"
            repo_b = root / "repo-b"
            for repo, body in ((repo_a, "# Alpha repo rules\n"), (repo_b, "# Beta repo rules\n")):
                repo.mkdir()
                (repo / ".agents").mkdir()
                (repo / ".agents" / "rules.md").write_text(body, encoding="utf-8")
                for git_args in (["init", "-q", "-b", "main"], ["config", "user.name", "Test"],
                                 ["config", "user.email", "test@example.com"], ["add", ".agents/rules.md"],
                                 ["commit", "-qm", "init"]):
                    subprocess.run(["git", *git_args], cwd=repo, check=True, stdin=subprocess.DEVNULL)
            task_a = root / "task-a.md"
            task_b = root / "task-b.md"
            task_a.write_text("# Task Alpha\nAudit auth.\n\n", encoding="utf-8")
            task_b.write_text("\n", encoding="utf-8")

            with prompt.Commit(repo_a, "HEAD") as target_a, prompt.Commit(repo_b, "HEAD") as target_b:
                pack_a, man_a = prompt.build_profile_pack(
                    prompt.WorkingTree(ROOT), profile="security_audit", tier="frontier",
                    tasks=[(str(task_a), "inline")], target=target_a)
                pack_b, man_b = prompt.build_profile_pack(
                    prompt.WorkingTree(ROOT), profile="security_audit", tier="frontier",
                    tasks=[(str(task_b), "inline")], target=target_b)
            text_a = pack_a.decode("utf-8")
            mod_paths = [m["path"] for m in man_a["modules"]]
            self.assertEqual(man_a["prefix"]["sha256"], man_b["prefix"]["sha256"])
            self.assertTrue(text_a.startswith("# Core rules"))
            self.assertNotIn("House Rules revision:", text_a)
            self.assertNotRegex(text_a, r"(?m)^@rule ")
            self.assertNotIn("rules/writing.md", mod_paths)
            self.assertNotIn("rules/priority-labels.md", mod_paths)
            self.assertNotIn("rules/outcome.md", mod_paths)
            self.assertNotIn("prompts/skills/test-discipline.md", mod_paths)
            self.assertNotIn("rules/operator-assets.md", mod_paths)
            self.assertNotIn("rules/session-context.md", mod_paths)
            self.assertTrue(pack_a.endswith(task_a.read_bytes()))
            self.assertTrue(pack_b.endswith(b"\n\n"))
            self.assertEqual(man_a["tasks"][0]["sha256"], hashlib.sha256(task_a.read_bytes()).hexdigest())
            self.assertEqual(man_b["tasks"][0]["sha256"], hashlib.sha256(task_b.read_bytes()).hexdigest())
            self.assertLess(text_a.index("Repository rules (<target>/.agents/rules.md at "),
                            text_a.index("# Task Alpha"))

    def test_profile_cli_nested_exclude_list_refusal_and_agents_base_triggers(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            cli = PromptTest().run_prompt(
                "--profile", "security_audit", "--tier", "mid",
                "--include", "prompts/lenses/waste.md",
                "--exclude", "prompts/skills/test-discipline.md",
                "--manifest", str(manifest_path),
            )
            self.assertEqual(cli.returncode, 0, cli.stderr)
            manifest = json.loads(manifest_path.read_text())
            self.assertEqual(manifest["format"], 2)
            self.assertEqual(manifest["excluded"], ["prompts/skills/test-discipline.md"])
            self.assertNotIn("prompts/skills/test-discipline.md", [m["path"] for m in manifest["modules"]])
            self.assertLess(len(cli.stdout), len(PromptTest().run_prompt(
                "--profile", "security_audit", "--tier", "mid", "--include", "prompts/lenses/waste.md").stdout))
            PromptTest().assert_failure(
                PromptTest().run_prompt("--profile", "security_audit", "--list", "--manifest", str(manifest_path)),
                "--list",
            )

        _, man_f = prompt.build_profile_pack(prompt.WorkingTree(ROOT), profile="security_audit", tier="frontier")
        mid, man_m = prompt.build_profile_pack(prompt.WorkingTree(ROOT), profile="security_audit", tier="mid")
        self.assertNotIn("skills/reasoning-moves/SKILL.md", [m["path"] for m in man_f["modules"]])
        self.assertIn("skills/reasoning-moves/SKILL.md", [m["path"] for m in man_m["modules"]])
        self.assertEqual(len(mid), man_m["pack"]["bytes"])

        agents, man_ag = prompt.build_profile_pack(
            prompt.WorkingTree(ROOT), profile="agents_base", tier="frontier")
        ag_text = agents.decode("utf-8")
        ag_paths = [m["path"] for m in man_ag["modules"]]
        expected_precedence = [
            line.strip()
            for line in (ROOT / "INDEX.md").read_text().split("## Always load", 1)[0].splitlines()
            if line.strip().startswith("- ")
        ]
        self.assertIn("## Instruction precedence", ag_text)
        precedence_block = ag_text.split("## Instruction precedence\n\n", 1)[1].split("\n\n#", 1)[0]
        self.assertEqual(precedence_block.splitlines(), expected_precedence)
        self.assertIn("## Available skills and task rules (load only when triggered)", ag_text)
        self.assertIn("prompts/skills/local-builds.md", ag_text)
        for mandatory in ("rules/core.md", "rules/outcome.md", "rules/delivery.md", "rules/writing.md",
                          "rules/git.md", "rules/priority-labels.md", "rules/session-writing.md"):
            self.assertIn(mandatory, ag_paths)
        self.assertNotIn("rules/session-context.md", ag_paths)
        self.assertEqual([m["section"] for m in man_ag["modules"]][-1], "triggers")

    def _init_git(self, repo):
        for git_args in (["init", "-q", "-b", "main"], ["config", "user.name", "Test"],
                         ["config", "user.email", "test@example.com"], ["add", "."],
                         ["commit", "-qm", "init"]):
            subprocess.run(["git", *git_args], cwd=repo, check=True, stdin=subprocess.DEVNULL)

    def test_profile_pack_preserves_target_rules_and_task_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            (target / ".agents").mkdir(parents=True)
            (target / ".agents" / "rules.md").write_text("    indented code block\n", encoding="utf-8")
            (target / "AGENTS.md").write_text("   \n", encoding="utf-8")
            (target / "CONTEXT.md").write_text("SECRET CONTEXT SHOULD NOT APPEAR\n", encoding="utf-8")
            empty_target = root / "empty-target"
            empty_target.mkdir()
            (empty_target / "README.md").write_text("hi\n", encoding="utf-8")
            for repo in (target, empty_target):
                self._init_git(repo)

            task1, task2 = root / "task1.md", root / "task2.md"
            task1.write_bytes(b"First paragraph\n\n")
            task2.write_bytes(b"Second task")
            with prompt.Commit(target, "HEAD") as tc, prompt.Commit(empty_target, "HEAD") as ec:
                pack, man = prompt.build_profile_pack(
                    prompt.WorkingTree(ROOT), profile="edit_and_test", tier="frontier",
                    tasks=[(str(task1), "first"), (str(task2), "second")], target=tc)
                empty_pack, _ = prompt.build_profile_pack(
                    prompt.WorkingTree(ROOT), profile="pr_review", tier="frontier", target=ec)

            text = pack.decode("utf-8")
            self.assertIn("    indented code block\n", text)
            self.assertIn("Repository rules (<target>/AGENTS.md at ", text)
            self.assertNotIn("SECRET CONTEXT SHOULD NOT APPEAR", text)
            self.assertIn("First paragraph\n\nSecond task\n", text)
            self.assertNotIn("First paragraph\n\n\nSecond task", text)
            self.assertEqual(man["tasks"][0]["bytes"], len(b"First paragraph\n\n"))
            self.assertEqual(man["tasks"][0]["sha256"], hashlib.sha256(b"First paragraph\n\n").hexdigest())
            edit_mods = [m["path"] for m in man["modules"]]
            self.assertNotIn("rules/writing.md", edit_mods)
            self.assertNotIn("rules/priority-labels.md", edit_mods)
            self.assertNotIn("rules/outcome.md", edit_mods)
            self.assertNotIn("rules/operator-assets.md", edit_mods)
            self.assertNotIn("rules/session-context.md", edit_mods)
            self.assertIn("Repository rules: this repository has no rules of its own.\n", empty_pack.decode("utf-8"))

    def run_prompt(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True)

    def test_every_worker_compiles_and_its_manifest_states_how_to_launch_it(self):
        workers = json.loads((ROOT / "prompts/packs.json").read_text())["workers"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "house-rules"
            for name in ("prompts", "rules", "skills/pr-ready/scripts/prompt.py"):
                source, target = ROOT / name, repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                (shutil.copytree if source.is_dir() else shutil.copyfile)(source, target)
            for args in (["init", "-q"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com",
                                                        "commit", "-qm", "init"]):
                subprocess.run(["git", "-C", str(repo), *args], stdin=subprocess.DEVNULL, check=True)
            base = ("--rev", "HEAD", "--repo", str(repo), "--no-target")
            for name, entry in workers.items():
                with self.subTest(worker=name):
                    out = root / name
                    result = self.run_prompt(*base, "--worker", name, "--out", str(out))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    manifest = json.loads((out / "manifest.json").read_text())
                    self.assertEqual(manifest["worker"], {"name": name, "access": entry["access"],
                                                          "tool_profile": entry["tool_profile"],
                                                          "omitted": entry.get("omit", [])})
                    pack = (out / "pack.txt").read_text()
                    for path in entry.get("omit", []):
                        self.assertNotIn((ROOT / path).read_text(), pack)
                    if name in ("coder", "fixer", "plain"):
                        self.assertEqual(pack.count((ROOT / "prompts/util/source-check.md").read_text()), 1)
                    self.assertEqual(manifest["pack"]["sha256"],
                                     hashlib.sha256((out / "pack.txt").read_bytes()).hexdigest())
            tools = (ROOT / "prompts/util/code-intel-review.md").read_text()
            role = self.run_prompt(*base, "--role", "reviewer").stdout
            self.assertIn((ROOT / "rules/writing.md").read_text(), role)  # The review service's packs stay whole.
            self.assertIn(tools, self.run_prompt(*base, "--worker", "reviewer").stdout)
            bare = self.run_prompt(*base, "--worker", "reviewer", "--no-tools", "--out", str(root / "bare"))
            self.assertEqual(bare.returncode, 0, bare.stderr)
            self.assertNotIn(tools, (root / "bare/pack.txt").read_text())
            self.assertIsNone(json.loads((root / "bare/manifest.json").read_text())["worker"]["tool_profile"])
            for extra, message in ((("--role", "reviewer", "--no-tools"), "--no-tools requires --worker"),
                                   (("--worker", "nobody"), "unknown worker 'nobody'"),
                                   (("--worker", "plain", "--role", "reviewer"), "cannot be combined"),
                                   (("--worker", "triager", "--budget-bytes", "100"), "available budget is 100")):
                with self.subTest(refused=extra):
                    result = self.run_prompt(*base, *extra)
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    self.assertIn(message, result.stderr)

    def test_profile_pack_provenance_and_cli_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sec_mid = [m["path"] for m in prompt.build_profile_pack(
                prompt.WorkingTree(ROOT), profile="security_audit", tier="mid")[1]["modules"]]
            sec_local = [m["path"] for m in prompt.build_profile_pack(
                prompt.WorkingTree(ROOT), profile="security_audit", tier="local")[1]["modules"]]
            pr_mods = [m["path"] for m in prompt.build_profile_pack(
                prompt.WorkingTree(ROOT), profile="pr_review", tier="frontier")[1]["modules"]]
            arch_mods = [m["path"] for m in prompt.build_profile_pack(
                prompt.WorkingTree(ROOT), profile="arch_inventory", tier="frontier")[1]["modules"]]
            for mods in (sec_mid, sec_local):
                self.assertIn("prompts/util/static-review.md", mods)
                self.assertIn("prompts/util/cost-and-design.md", mods)
                self.assertIn("prompts/skills/native-first.md", mods)
            self.assertNotIn("skills/failure-forensics/SKILL.md", sec_local)
            self.assertIn("prompts/util/static-review.md", pr_mods)
            self.assertIn("prompts/util/static-review.md", arch_mods)
            for forbidden in ("rules/writing.md", "rules/priority-labels.md", "rules/outcome.md", "prompts/skills/test-discipline.md"):
                self.assertNotIn(forbidden, pr_mods)
                self.assertNotIn(forbidden, arch_mods)
            for prof in ("security_audit", "pr_review", "edit_and_test", "arch_inventory"):
                for tier_name in prompt.PROFILE_TIERS:
                    compiled_text = prompt.build_profile_pack(
                        prompt.WorkingTree(ROOT), profile=prof, tier=tier_name)[0].decode("utf-8")
                    for marker in ("rules/writing.md", "skills/operator-writing/SKILL.md", "check_public_infra_leaks.py"):
                        self.assertNotIn(marker, compiled_text)

            for args, err_fragment in (
                (("--profile", "pr_review"), "--task"),
                (("--profile", "security_audit", "--target", str(ROOT), "--no-target"), "--no-target"),
                (("--profile", "security_audit", "--out", str(root / "out")), "--rev"),
            ):
                PromptTest().assert_failure(
                    PromptTest().run_prompt(*args, text="piped task\n" if err_fragment == "--task" else ""),
                    err_fragment,
                )

            other_repo = root / "other-hr"
            shutil.copytree(ROOT / "prompts", other_repo / "prompts")
            shutil.copytree(ROOT / "rules", other_repo / "rules")
            (other_repo / "skills" / "pr-ready" / "scripts").mkdir(parents=True)
            (other_repo / "skills" / "pr-ready" / "scripts" / "prompt.py").write_text("# stale\n", encoding="utf-8")
            alt_man = root / "alt-manifest.json"
            cli = PromptTest().run_prompt(
                "--profile", "security_audit", "--repo", str(other_repo), "--manifest", str(alt_man),
            )
            self.assertEqual(cli.returncode, 0, cli.stderr)
            self.assertEqual(
                json.loads(alt_man.read_text())["compiler"]["sha256"],
                hashlib.sha256((ROOT / "skills/pr-ready/scripts/prompt.py").read_bytes()).hexdigest(),
            )

    def test_registered_pr_review_requires_base_and_specifications(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixtures = ROOT / "skills/spec-writing/scripts/fixtures/miniature"
            reg_repo = root / "reg-repo"
            (reg_repo / "docs/example").mkdir(parents=True)
            for name in ("ENTITIES.json", "DOCUMENTS.json"):
                shutil.copyfile(fixtures / name, reg_repo / "docs" / name)
            manifest = json.loads((reg_repo / "docs/DOCUMENTS.json").read_text(encoding="utf-8"))
            manifest["documents"][0].pop("approval", None)
            manifest["documents"][0]["status"] = "draft"
            (reg_repo / "docs/DOCUMENTS.json").write_text(json.dumps(manifest), encoding="utf-8")
            for name in ("acceptance.md", "settings.md"):
                shutil.copyfile(fixtures / name, reg_repo / "docs/example" / name)
            spec = prompt.importlib.util.spec_from_file_location("_test_spec_docs", ROOT / prompt.DOC_TOOL)
            checker = prompt.importlib.util.module_from_spec(spec)
            sys.modules["_test_spec_docs"] = checker
            self.addCleanup(sys.modules.pop, "_test_spec_docs", None)
            spec.loader.exec_module(checker)
            corpus = checker.load_corpus({p.relative_to(reg_repo).as_posix(): p.read_bytes()
                                          for p in reg_repo.rglob("*") if p.is_file()})
            for nav_path, nav_bytes in checker.generate_navigation(corpus).items():
                dest = reg_repo / nav_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(nav_bytes)
            self._init_git(reg_repo)
            base_rev = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=reg_repo, text=True, stdin=subprocess.DEVNULL
            ).strip()
            assign = root / "assign.json"
            assign.write_text('{"version": 1, "sections": ["example-demo#acceptance"], "required_test_reviews": ["example-demo#test-stale-revision"]}\n', encoding="utf-8")
            with prompt.Commit(reg_repo, "HEAD") as rc:
                with self.assertRaisesRegex(prompt.PromptError, "--target-base"):
                    prompt.build_profile_pack(
                        prompt.WorkingTree(ROOT), profile="pr_review", tier="frontier",
                        target=rc, assignment=assign.read_bytes())
                with self.assertRaisesRegex(prompt.PromptError, "--exclude|cannot exclude"):
                    prompt.build_profile_pack(
                        prompt.WorkingTree(ROOT), profile="pr_review", tier="frontier",
                        excludes=["rules/specifications.md"],
                        target=rc, assignment=assign.read_bytes(), target_base=base_rev)
                reg_pack, reg_man = prompt.build_profile_pack(
                    prompt.WorkingTree(ROOT), profile="pr_review", tier="frontier",
                    target=rc, assignment=assign.read_bytes(), target_base=base_rev)
            reg_text = reg_pack.decode("utf-8")
            spec_payload = prompt.flatten_relative_links(
                (ROOT / "rules/specifications.md").read_text(encoding="utf-8")
            ).strip()
            self.assertIn("rules/specifications.md", [m["path"] for m in reg_man["modules"]])
            self.assertIn(spec_payload, reg_text)
            self.assertNotIn("rules/writing.md", reg_text)
            self.assertLess(reg_text.index(spec_payload), reg_text.index("# Mandatory documentation context"))

    def test_consolidated_two_slot_lenses_deduplicate_includes_and_plan(self):
        norm_file = lambda p: " ".join((ROOT / p).read_text(encoding="utf-8").split())
        targeted = norm_file("prompts/util/targeted-lens.md")
        procedure = norm_file("prompts/util/review-procedure.md")
        premise = norm_file("prompts/util/premise-check.md")
        for lens, expected_extra in (
            ("correctness-security-concurrency", [
                "prompts/lenses/correctness-security.md",
                "prompts/lenses/concurrency-restarts.md",
            ]),
            ("spec-architecture-quality", [
                "prompts/lenses/spec.md",
                "prompts/lenses/waste.md",
                "prompts/lenses/design.md",
                "prompts/lenses/naming-readability.md",
            ]),
        ):
            with self.subTest(lens=lens):
                listed = PromptTest().run_prompt("--list", f"prompts/lenses/{lens}.md")
                self.assertEqual(listed.returncode, 0, listed.stderr)
                lines = listed.stdout.splitlines()
                self.assertEqual(lines.count("prompts/util/targeted-lens.md"), 1)
                self.assertEqual(lines.count("prompts/util/review-procedure.md"), 1)
                for path in expected_extra:
                    self.assertEqual(lines.count(path), 1)
                expanded, _ = prompt.expand(file=f"prompts/lenses/{lens}.md")
                norm = " ".join(expanded.split())
                self.assertEqual(norm.count(targeted), 1)
                self.assertEqual(norm.count(procedure), 1)
                if lens == "spec-architecture-quality":
                    self.assertEqual(norm.count(premise), 1)
        plan = prompt.review_plan(["correctness-security-concurrency", "spec-architecture-quality"])
        self.assertEqual(plan, [
            {"id": "correctness-security-concurrency", "responsibilities": ["technical", "failure/recovery"]},
            {"id": "spec-architecture-quality", "responsibilities": ["technical", "readability", "design/cost", "whole-scenario"]},
        ])


if __name__ == "__main__":
    unittest.main()
