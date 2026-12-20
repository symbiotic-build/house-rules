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

class QuickReviewTests(PrepareFixture, unittest.TestCase):
    def test_quick_review_refuses_binary_changes_even_before_text(self):
        (self.repo / "blob.bin").write_bytes(bytes(range(256)) * 4)
        self.write(self.repo, "notes.md", "".join(f"line {i}\n" for i in range(400)))
        self.commit(self.repo, "Binary first, then text")
        result = self.run_quick()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("binary files", result.stderr)

    def test_quick_review_refuses_oversized_and_invalid_limits(self):
        self.write(self.repo, "notes.md", "".join(f"line {i}\n" for i in range(400)))
        self.commit(self.repo, "Large text change")
        oversized = self.run_quick()
        self.assertEqual(oversized.returncode, 2, oversized.stderr)
        self.assertIn("exceed 300", oversized.stderr)
        invalid = self.run_quick({"QUICK_REVIEW_MAX_LINES": "9223372036854775808"})
        self.assertEqual(invalid.returncode, 2, invalid.stderr)
        self.assertIn("whole number", invalid.stderr)


class PanelExecutionTests(PrepareFixture, unittest.TestCase):
    """Keep subprocess-heavy panel cases together to avoid competing preparations."""
    def test_panel_task_context_ignores_replacement_blobs_in_direct_and_streamed_reads(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n")
        self.commit(self.repo, "Change action")
        original = self.git(self.repo, "rev-parse", "HEAD:src/core.py")
        baseline = self.review(context_only=True, format="diff", cli="grok")
        replacement = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                     stdin=None, input=b"Replacement canary\n", capture_output=True,
                                     check=True, timeout=5).stdout.decode().strip()
        self.git(self.repo, "replace", original, replacement)
        self.assertEqual(self.review(context_only=True, format="diff", cli="grok"), baseline)
        self.assertEqual(prepare.git(self.repo, "show", "HEAD:src/core.py"), "def action():\n    return 2\n")

    def test_panel_pack_preparation_never_imports_checkout_hashlib(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        env["PYTHONPATH"] = str(self.repo)
        marker = self.root / "checkout-hashlib-executed"
        self.write(self.repo, "hashlib.py",
                   "from pathlib import Path\n"
                   f"Path({str(marker)!r}).write_text('checkout module executed')\n"
                   "raise RuntimeError('checkout hashlib imported')\n")
        stub = self.binaries / "codex"
        stub.write_text("#!/bin/sh\n"
                        "while [ \"$1\" != '-o' ]; do shift; done\n"
                        "printf 'VERDICT: APPROVE\\n' > \"$2\"\n"
                        "cat > /dev/null\n")
        stub.chmod(0o755)
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "isolated",
                                 str(self.repo), str(summary), "generalist-a"],
                                cwd=self.repo, capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertFalse(marker.exists(), result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pack = output / "isolated" / "generalist-a.pack"
        self.assertIn(summary.read_bytes(), (pack / "pack.txt").read_bytes())
        self.assertEqual(json.loads((pack / "manifest.json").read_text())["house_rules_revision"],
                         env["REVIEW_HOUSE_RULES_REV"])

    def test_panel_keeps_first_commit_when_head_moves_before_context(self):
        summary, output, env = self.panel_fixture()
        # The added rule file selects rule-preservation; both families use the local stub below.
        Path(env["REVIEW_PANEL_CONF"]).write_text("a = codex test-model - high\nb = codex test-model - high\n")
        env["REVIEW_BASE"] = "origin/trunk"
        self.write(self.repo, "AGENTS.md", "FIRST RULES\n")
        self.write(self.repo, "docs/spec.md", "FIRST SPEC\n")
        self.write(self.repo, "src/core.py", "first_change = 2\n")
        self.commit(self.repo, "First title\n\nDesign: docs/spec.md")
        first = self.git(self.repo, "rev-parse", "HEAD")
        real_git = shutil.which("git")
        # Metadata selection starts after target-rule compilation. Move HEAD once at
        # that boundary without sleeps or concurrent timing; the rule-preservation
        # reviewer, selected for the added rule file, reaches the boundary too.
        wrapper = self.binaries / "git"
        moved = self.binaries / "head-moved"
        wrapper.write_text("#!" + sys.executable + "\n" +
                          "import os, pathlib, subprocess, sys\n" +
                          "args = sys.argv[1:]\n" +
                          f"moved = pathlib.Path({str(moved)!r})\n" +
                          "if args[-1:] == [':(literal)docs/ENTITIES.json'] and not moved.exists():\n" +
                          "    moved.touch()\n" +
                          f"    repo = pathlib.Path({str(self.repo)!r})\n" +
                          "    for path, body in [('AGENTS.md', 'SECOND RULES\\n'), " +
                          "('docs/spec.md', 'SECOND SPEC\\n'), ('src/core.py', 'second_change = 3\\n')]:\n" +
                          "        (repo / path).write_text(body)\n" +
                          f"    subprocess.run([{real_git!r}, '-C', str(repo), 'add', " +
                          "'AGENTS.md', 'docs/spec.md', 'src/core.py'], check=True, timeout=5, stdin=subprocess.DEVNULL)\n" +
                          f"    subprocess.run([{real_git!r}, '-C', str(repo), 'commit', '-m', " +
                          "'Second title\\n\\nDesign: docs/spec.md'], check=True, timeout=5, " +
                          "stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)\n" +
                          f"os.execv({real_git!r}, [{real_git!r}, *args])\n")
        wrapper.chmod(0o755)
        stub = self.binaries / "codex"
        stub.write_text("#!/bin/sh\n"
                        "while [ \"$1\" != '-o' ]; do shift; done\n"
                        "printf 'VERDICT: APPROVE\\n' > \"$2\"\n"
                        "cat > /dev/null\n")
        stub.chmod(0o755)
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "moving-head",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        second = self.git(self.repo, "rev-parse", "HEAD")
        self.assertNotEqual(first, second)
        pack = output / "moving-head" / "generalist-a.pack"
        manifest = json.loads((pack / "manifest.json").read_text())
        self.assertEqual(manifest["target"]["commit"], first)
        prompt = (pack / "pack.txt").read_text()
        self.assertIn("FIRST RULES", prompt)
        comparison_base = self.git(self.repo, "merge-base", "origin/trunk", first)
        self.assertIn(f"Range: `{comparison_base}..{first}`; head: `{first}`", prompt)
        self.assertIn("Title: First title", prompt)
        self.assertIn("FIRST SPEC", prompt)
        self.assertIn("first_change = 2", prompt)
        self.assertIn("Commit message " + first[:12], prompt)
        self.assertNotIn(second, prompt)
        for canary in ("SECOND RULES", "SECOND SPEC", "Second title", "second_change"):
            self.assertNotIn(canary, prompt)

    def test_panel_prompts_come_from_named_commit_and_manifest_matches_sent_bytes(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        stub = self.binaries / "codex"
        stub.write_text("#!/usr/bin/env python3\nimport pathlib, sys\n"
                        "args = sys.argv[1:]\n"
                        "data = sys.stdin.buffer.read()\n"
                        "pathlib.Path(args[args.index('-o') + 1]).with_suffix('.sent').write_bytes(data)\n"
                        "pathlib.Path(args[args.index('-o') + 1]).write_text('VERDICT: APPROVE')\n")
        stub.chmod(0o755)
        source = Path(env["REVIEW_HOUSE_RULES_REPO"])
        role = source / "prompts/roles/reviewer.md"
        role.write_text("DIRTY PANEL CANARY")
        for round_name in ("pinned", "branch", "replacement"):
            if round_name == "branch":
                self.commit(source, "Dirty role")
                self.git(source, "checkout", "-b", "other")
            if round_name == "replacement":
                compiler = source / "skills/pr-ready/scripts/prompt.py"
                original = self.git(source, "rev-parse", env["REVIEW_HOUSE_RULES_REV"] + ":skills/pr-ready/scripts/prompt.py")
                compiler.write_text("print('REPLACEMENT COMPILER CANARY')\n" + compiler.read_text())
                self.commit(source, "Replacement compiler")
                substitute = self.git(source, "rev-parse", "HEAD:skills/pr-ready/scripts/prompt.py")
                self.git(source, "replace", original, substitute)
                real_git = shutil.which("git")
                log = self.root / "extraction.log"
                recorder = self.binaries / "git"
                recorder.write_text("#!" + sys.executable + "\nimport json, os, sys\n"
                                    f"with open({str(log)!r}, 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                                    f"os.execv({real_git!r}, ['git', *sys.argv[1:]])\n")
                recorder.chmod(0o755)
            result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), round_name,
                                     str(self.repo), str(summary), "generalist-a"],
                                    capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
            self.assertEqual(result.returncode, 0, result.stderr)
            pack = output / round_name / "generalist-a.pack"
            data = (pack / "pack.txt").read_bytes()
            manifest = json.loads((pack / "manifest.json").read_text())
            self.assertEqual(manifest["house_rules_revision"], env["REVIEW_HOUSE_RULES_REV"])
            self.assertEqual(data, (output / round_name / "generalist-a.attempt-1.sent").read_bytes())
            self.assertEqual(manifest["pack"]["sha256"], __import__('hashlib').sha256(data).hexdigest())
            self.assertNotIn(b"DIRTY PANEL CANARY", data)
            self.assertIn(b"Repository rules: this repository has no rules of its own.", data)
            self.assertFalse((output / round_name / "generalist-a.task").exists())
            self.assertFalse((output / round_name / "lenses.conf").exists())
            if round_name == "replacement":
                calls = [json.loads(line) for line in log.read_text().splitlines()]
                extractions = [c for c in calls if "show" in c and
                               c[-1] == env["REVIEW_HOUSE_RULES_REV"] + ":skills/pr-ready/scripts/prompt.py"]
                self.assertEqual(len(extractions), 1, calls)
                self.assertEqual(extractions[0][0], "--no-replace-objects")
                self.assertEqual((output / round_name / "compiler.py").read_bytes(), SCRIPT.with_name("prompt.py").read_bytes())
    def test_codex_panel_compiles_each_requested_path_once_before_publication(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        summary.write_text("Review literal @rule house-rules:missing.md\nUnicode: café\n")
        stub = self.binaries / "codex"
        stub.write_text("#!/usr/bin/env python3\nimport pathlib, sys\n"
                        "args = sys.argv[1:]\n"
                        "pathlib.Path(args[args.index('-o') + 1]).with_suffix('.sent').write_bytes(sys.stdin.buffer.read())\n"
                        "pathlib.Path(args[args.index('-o') + 1]).write_text('VERDICT: APPROVE')\n")
        stub.chmod(0o755)
        real_git = shutil.which("git")
        log = self.root / "compilation.log"
        wrapper = self.binaries / "git"
        wrapper.write_text("#!" + sys.executable + "\nimport json, os, sys\n"
                           f"with open({str(log)!r}, 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                           f"os.execv({real_git!r}, ['git', *sys.argv[1:]])\n")
        wrapper.chmod(0o755)
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "single-compile",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        panel = output / "single-compile"
        data = (panel / "generalist-a.pack/pack.txt").read_bytes()
        manifest = json.loads((panel / "generalist-a.pack/manifest.json").read_text())
        self.assertEqual(data, (panel / "generalist-a.attempt-1.sent").read_bytes())
        self.assertIn(summary.read_bytes(), data)
        self.assertEqual(manifest["pack"], {"bytes": len(data), "sha256": __import__('hashlib').sha256(data).hexdigest()})
        task = next(part for part in manifest["parts"] if part["kind"] == "task")
        task_end = data.index(b"\n# 7. Lens instructions\n\n") + len(b"\n# 7. Lens instructions\n\n")
        task_bytes = data[task_end - task["bytes"]:task_end]
        self.assertEqual(task["source"], "review-panel-generalist-a")
        self.assertEqual(task["sha256"], __import__('hashlib').sha256(task_bytes).hexdigest())
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        lookups = [(c[c.index("-C") + 1], c[-1]) for c in calls
                   if "ls-tree" in c and c[-1].startswith(":(literal)")]
        expected = {(env["REVIEW_HOUSE_RULES_REPO"], ":(literal)" + p)
                    for p in ["skills/pr-ready/scripts/prompt.py", *[e["path"] for e in manifest["files"]]]}
        expected |= {(str(self.repo), ":(literal)" + p) for p in
                     ("AGENTS.md", ".agents/rules.md", "docs/ENTITIES.json", "docs/DOCUMENTS.json")}
        self.assertEqual(len(lookups), len(expected), lookups)
        self.assertEqual(set(lookups), expected)
        self.assertEqual(sum("--batch" in c for c in calls), 1, calls)
    def test_panel_size_budget_includes_pinned_rules_and_target_rules(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        summary.write_text("s" * (prepare.CODEX_LIMIT - 10_000))
        self.write(self.repo, "AGENTS.md", "Local rules\n" + "r" * 20_000)
        self.commit(self.repo, "Local rules")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "rules-size",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("context preparation", (output / "rules-size/summary.txt").read_text())
        self.assertIn("800,000", (output / "rules-size/generalist-a.prepare.err").read_text())
        self.assertFalse((output / "rules-size/generalist-a.attempt-1.err").exists())

    def test_panel_checks_complete_prompt_before_dispatch(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        source = Path(env["REVIEW_HOUSE_RULES_REPO"])
        compiler = source / "skills/pr-ready/scripts/prompt.py"
        compiler.write_text(compiler.read_text().replace(
            '    manifest["pack"] = fingerprint(pack)',
            '    if tasks:\n        pack += b"x" * 800_001\n    manifest["pack"] = fingerprint(pack)'))
        self.commit(source, "Inject oversized final prompt")
        env["REVIEW_HOUSE_RULES_REV"] = self.git(source, "rev-parse", "HEAD")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "final-size",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("complete prompt size", (output / "final-size/summary.txt").read_text())
        self.assertIn("800,000", (output / "final-size/generalist-a.prepare.err").read_text())
        self.assertFalse((output / "final-size/generalist-a.attempt-1.err").exists())

    def test_panel_oversized_prompt_is_preparation_failure_without_reviewer(self):
        summary, output, env = self.panel_fixture()
        summary.write_text("s" * (prepare.CODEX_LIMIT + 1))
        env["REVIEW_BASE"] = "origin/trunk"
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "round",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("context preparation", (output / "round" / "summary.txt").read_text())
        self.assertIn("800,000", (output / "round" / "generalist-a.prepare.err").read_text())
        self.assertFalse((output / "round" / "generalist-a.prompt").exists())
        self.assertFalse((output / "round" / "generalist-a.pack").exists())
        self.assertFalse((output / "round" / "generalist-a.attempt-1.err").exists())
    def test_panel_logs_size_guard_after_missing_reference(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        self.write(self.repo, "large.py", "# " + "x" * 800_001 + "\n")
        self.commit(self.repo, "Implement PT999")
        subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "round",
                        str(self.repo), str(summary), "generalist-a"],
                       capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        prompt = (output / "round" / "generalist-a.prompt").read_text()
        self.assertIn("not found: PT999", prompt)
        notice = next(line for line in prompt.splitlines() if line.startswith("Size guard:"))
        self.assertIn("generalist-a: " + notice, (output / "round" / "summary.txt").read_text())

    def test_codex_reviewers_ignore_user_configuration(self):
        """User Codex configuration starts MCP servers, plugins and hooks in every reviewer."""
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        argv = self.root / "codex-argv.json"
        (self.binaries / "codex").write_text("#!" + sys.executable + "\n" + f"""import json, pathlib, sys
pathlib.Path({str(argv)!r}).write_text(json.dumps(sys.argv[1:]))
sys.stdin.read()
pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE\\n')
""")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "no-user-config",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, timeout=60, env=env,
                                stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = json.loads(argv.read_text())
        self.assertIn("--ignore-user-config", args)
        self.assertEqual(args[args.index("--disable") + 1], "shell_snapshot")

    def test_panel_reviewer_cli_failure_returns_nonzero(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        Path(env["REVIEW_PANEL_CONF"]).write_text(
            "a = codex test-model - high\nb = grok test-model - high\nc = kimi test-model\n")
        # Valid JSON must not hide Grok's failing exit status during text extraction.
        (self.binaries / "grok").write_text('#!/bin/sh\nif [ "$1" = inspect ]; then printf "  MCP Servers (1)\n  \342\224\224 chrome-devtools (stdio)  ~/.claude.json [claude] [disabled]\n\n  Hooks (0)\n  \342\224\224 (none)\n"; exit 0; fi\nprintf \'{"text":"partial"}\\n\'\nexit 99\n')
        for family in ("a", "b", "c"):
            with self.subTest(family=family):
                result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), family,
                                         str(self.repo), str(summary), "generalist-" + family],
                                        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("failed: reviewer CLI (exit 99", (output / family / "summary.txt").read_text())

    def test_panel_refuses_grok_with_enabled_hook_or_mcp(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        for listing in ("  MCP Servers (1)\\n  \\342\\224\\224 tracker (stdio)  .mcp.json\\n\\n  Hooks (0)\\n  \\342\\224\\224 (none)\\n",
                        "  MCP Servers (0)\\n  \\342\\224\\224 (none)\\n\\n  Hooks (1)\\n  \\342\\224\\224 command matcher=*  user\\n",
                        "unparseable\\n"):
            with self.subTest(listing=listing):
                (self.binaries / "grok").write_text(
                    '#!/bin/sh\nif [ "$1" = inspect ]; then printf "' + listing + '"; exit 0; fi\n'
                    'echo "reviewer must not run" >&2\nexit 99\n')
                result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "b",
                                         str(self.repo), str(summary), "generalist-b"],
                                        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                self.assertNotEqual(result.returncode, 0)
                recorded = (output / "b" / "summary.txt").read_text()
                self.assertIn("Grok would load an enabled hook or MCP server", recorded)

    def test_panel_preparation_failure_returns_nonzero(self):
        summary, output, env = self.panel_fixture(summary_exists=False)
        env["REVIEW_BASE"] = "origin/trunk"
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "round", str(self.repo), str(summary)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("context preparation", (output / "round" / "summary.txt").read_text())

    def test_panel_resolves_and_fetches_once(self):
        summary, output, env = self.panel_fixture(summary_exists=False)
        real_git = prepare.shutil.which("git")
        log = self.root / "git.log"
        wrapper = self.binaries / "git"
        wrapper.write_text("#!" + sys.executable + "\nimport os, sys, json\n"
                           + f"with open({str(log)!r}, 'a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                           + f"os.execv({real_git!r}, [{real_git!r}, *sys.argv[1:]])\n")
        wrapper.chmod(0o755)
        env.pop("REVIEW_BASE", None)
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "round", str(self.repo), str(summary)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(sum(c[0] == "fetch" for c in calls), 1, result.stderr)
        self.assertEqual(sum(c[0] == "ls-remote" for c in calls), 1, result.stderr)

    def test_panel_dispatches_family_from_plain_lens_config(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        kit = self.root / "kit"
        scripts = kit / "skills/pr-ready/scripts"
        shutil.copytree(SCRIPT.parent, scripts)
        shutil.copytree(SCRIPT.parents[3] / "prompts", kit / "prompts")
        shutil.copytree(SCRIPT.parents[3] / "rules", kit / "rules")
        (scripts / "review-panel.lenses").write_text("generalist-a b read-only\n")
        self.git(kit, "init", "-b", "main")
        self.commit(kit, "Pinned family configuration")
        env["REVIEW_HOUSE_RULES_REPO"] = str(kit)
        env["REVIEW_HOUSE_RULES_REV"] = self.git(kit, "rev-parse", "HEAD")
        (scripts / "review-panel.lenses").write_text("generalist-a a read-only\n")
        Path(env["REVIEW_PANEL_CONF"]).write_text("b = codex family-b-model - high\n")
        (self.binaries / "codex").write_text("#!" + sys.executable + "\n" +
            "import pathlib, sys\n" +
            "assert sys.argv[sys.argv.index('-s') + 1] == 'read-only'\n" +
            "pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE\\n')\n")
        result = subprocess.run(["bash", str(scripts / "review-panel.sh"), "round",
                                 str(self.repo), str(summary), "generalist-a"],
                                capture_output=True, text=True, env=env, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("generalist-a codex/family-b-model", result.stdout)
        prompt = (output / "round/generalist-a.prompt").read_text()
        self.assertNotRegex(prompt, r"(?m)^(family:|sandbox:|lens:|---$)")

    def test_panel_keeps_family_cli_options_and_summary_task(self):
        self.panel_source()
        self.add_review_change()
        binaries = self.root / "bin"
        binaries.mkdir(exist_ok=True)
        stub = """#!/usr/bin/env python3
import json, os, pathlib, sys
cli = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
if cli == 'codex':
    pathlib.Path(args[args.index('-o') + 1]).write_text('VERDICT: APPROVE')
    data = sys.stdin.buffer.read()
    pathlib.Path(os.environ['TEST_SENT_ROOT'], 'a.sent').write_bytes(data)
    assert b'# 3. Pull request and issue' in data
elif cli == 'grok':
    assert os.environ['GROK_CLAUDE_AGENTS_ENABLED'] == '0'
    assert os.environ['GROK_CURSOR_SKILLS_ENABLED'] == '0'
    # Grok runs outside the checkout so no project configuration is discovered.
    assert not (pathlib.Path.cwd() / '.git').exists()
    if args[:1] == ['inspect']:
        print('  MCP Servers (1)\\n  └ chrome-devtools (stdio)  ~/.claude.json [claude] [disabled]\\n\\n  Hooks (0)\\n  └ (none)\\n')
        sys.exit(0)
    assert '--disable-web-search' in args
    assert args[args.index('--tools') + 1] == 'read_file,list_dir,grep'
    prompt = pathlib.Path(args[args.index('--prompt-file') + 1]).read_text()
    assert 'The checkout under review is ' in prompt
    pathlib.Path(os.environ['TEST_SENT_ROOT'], 'b.sent').write_bytes(pathlib.Path(args[args.index('--prompt-file') + 1]).read_bytes())
    print(json.dumps({'text': 'VERDICT: APPROVE'}))
else:
    assert 'Round task from file' in args[args.index('-p') + 1]
    pathlib.Path(os.environ['TEST_SENT_ROOT'], 'c.sent').write_bytes(args[args.index('-p') + 1].encode())
    print('VERDICT: APPROVE')
"""
        for cli in ("codex", "grok", "kimi"):
            path = binaries / cli
            path.write_text(stub)
            path.chmod(0o755)
        conf = self.root / "panel.conf"
        conf.write_text("a = codex test-model - high\nb = grok test-model - high\nc = kimi test-model\n")
        summary = self.root / "task.txt"
        summary.write_text("Round task from file")
        output = self.root / "output"
        sent = self.root / "sent"
        sent.mkdir()
        env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"],
                   REVIEW_PANEL_CONF=str(conf), REVIEW_PANEL_OUT=str(output), REVIEW_BASE="origin/trunk",
                   TEST_SENT_ROOT=str(sent))
        name = "Round9._-"
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), name,
                                 str(self.repo), str(summary)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("verdict=APPROVE"), 3, result.stdout + result.stderr)
        for family in ("a", "b", "c"):
            prompt = (output / name / f"generalist-{family}.prompt").read_text()
            self.assertIn("Round task from file", prompt.split("# 3. Pull request and issue")[1])
            self.assertEqual("```diff" in prompt, family == "a")
            pack = output / name / f"generalist-{family}.pack" / "pack.txt"
            self.assertEqual((sent / f"{family}.sent").read_bytes(), pack.read_bytes())
    def test_panel_provider_retry_preserves_each_attempt_and_unchanged_inputs(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        env["TEST_RETRY_ROOT"] = str(self.root)
        Path(env["REVIEW_PANEL_CONF"]).write_text(
            "a = codex test-model - high\nb = grok test-model - high\nc = kimi test-model\n")
        sleep = self.binaries / "sleep"
        sleep.write_text("#!/bin/sh\nexit 0\n")
        sleep.chmod(0o755)
        stub = "#!" + sys.executable + "\n" + r'''import hashlib, json, os, pathlib, sys
cli = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
if cli == 'grok' and args[:1] == ['inspect']:
    print('  MCP Servers (0)\n  └ (none)\n\n  Hooks (0)\n  └ (none)\n')
    sys.exit(0)
root = pathlib.Path(os.environ['TEST_RETRY_ROOT'])
counter = root / (cli + '.count')
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
family = {'codex': 'a', 'grok': 'b', 'kimi': 'c'}[cli]
pack = root / 'output' / family / ('generalist-' + family + '.pack')
data = (sys.stdin.buffer.read() if cli == 'codex' else
        pathlib.Path(args[args.index('--prompt-file') + 1]).read_bytes() if cli == 'grok' else
        args[args.index('-p') + 1].encode())
record = {'sent': hashlib.sha256(data).hexdigest(),
          'pack': hashlib.sha256((pack / 'pack.txt').read_bytes()).hexdigest(),
          'manifest': hashlib.sha256((pack / 'manifest.json').read_bytes()).hexdigest()}
(root / (cli + f'.attempt-{attempt}.inputs')).write_text(json.dumps(record))
report = f'Attempt {attempt}\n' + ('partial\n' if attempt == 1 else 'VERDICT: APPROVE\n')
if cli == 'codex':
    pathlib.Path(args[args.index('-o') + 1]).write_text(report)
    print(json.dumps({'attempt': attempt}))
elif cli == 'grok':
    print(json.dumps({'text': report}))
else:
    print(report, end='')
print(f'Attempt {attempt}: ' + ('at capacity' if attempt == 1 else 'complete'), file=sys.stderr)
sys.exit(99 if attempt == 1 else 0)
'''
        for cli in ("codex", "grok", "kimi"):
            (self.binaries / cli).write_text(stub)
        for family, cli in (("a", "codex"), ("b", "grok"), ("c", "kimi")):
            with self.subTest(cli=cli):
                result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), family,
                                         str(self.repo), str(summary), "generalist-" + family],
                                        capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                panel = output / family
                reviewer = "generalist-" + family
                for attempt in (1, 2):
                    prefix = panel / f"{reviewer}.attempt-{attempt}"
                    self.assertTrue(Path(str(prefix) + ".err").exists(), f"missing attempt {attempt} log")
                    self.assertIn(f"Attempt {attempt}:", Path(str(prefix) + ".err").read_text())
                    suffix = {"codex": ".jsonl", "grok": ".json", "kimi": ".md"}[cli]
                    self.assertIn(str(attempt), Path(str(prefix) + suffix).read_text())
                    if cli == "codex":
                        self.assertIn(f"Attempt {attempt}", Path(str(prefix) + ".md").read_text())
                inputs = [json.loads((self.root / f"{cli}.attempt-{n}.inputs").read_text()) for n in (1, 2)]
                self.assertEqual(inputs[0], inputs[1])
                self.assertEqual(inputs[0]["sent"], inputs[0]["pack"])
                self.assertIn("attempts=2", (panel / "summary.txt").read_text())
                self.assertIn("VERDICT: APPROVE", (panel / (reviewer + ".md")).read_text())

    def test_panel_provider_retry_refuses_changed_pack_or_manifest(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        sleep = self.binaries / "sleep"
        sleep.write_text("#!/bin/sh\nexit 0\n")
        sleep.chmod(0o755)
        stub = self.binaries / "codex"
        stub.write_text("#!" + sys.executable + "\n" + r'''import os, pathlib, sys
marker = pathlib.Path(os.environ['TEST_RETRY_MARKER'])
if marker.exists():
    pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text('VERDICT: APPROVE')
    sys.exit(0)
marker.write_text('first attempt')
pathlib.Path(os.environ['TEST_RETRY_MUTATE']).write_text('changed input')
print('at capacity', file=sys.stderr)
sys.exit(99)
''')
        for name in ("pack.txt", "manifest.json"):
            with self.subTest(input=name):
                panel = output / name
                env["TEST_RETRY_MARKER"] = str(self.root / (name + ".marker"))
                env["TEST_RETRY_MUTATE"] = str(panel / "generalist-a.pack" / name)
                result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), name,
                                         str(self.repo), str(summary), "generalist-a"],
                                        capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("pack or manifest changed", (panel / "summary.txt").read_text())
                self.assertFalse((panel / "generalist-a.attempt-2.md").exists())
    def test_panel_report_requires_valid_verdict(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        Path(env["REVIEW_PANEL_CONF"]).write_text(
            "a = codex test-model - high\nb = grok test-model - high\nc = kimi test-model\n")
        stub = "#!" + sys.executable + "\n" + r"""import json, os, pathlib, sys
cli = pathlib.Path(sys.argv[0]).name
report = json.loads(os.environ['TEST_REVIEW_REPORT'])
if cli == 'codex':
    if report is not None:
        pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text(report)
elif cli == 'grok':
    if sys.argv[1:2] == ['inspect']:
        print('  MCP Servers (1)\n  └ chrome-devtools (stdio)  ~/.claude.json [claude] [disabled]\n\n  Hooks (0)\n  └ (none)\n')
        sys.exit(0)
    print(json.dumps({} if report is None else {'text': report}))
else:
    print(report or '', end='')
"""
        for cli in ("codex", "grok", "kimi"):
            (self.binaries / cli).write_text(stub)
        reports = [None, "", "Review incomplete\n", "VERDICT: UNKNOWN\n",
                   "VERDICT: APPROVED\n", "Example VERDICT: APPROVE\n",
                   "I will review...VERDICT: REQUEST_CHANGES",
                   "VERDICT: APPROVE\nProgress...**VERDICT:** **REQUEST_CHANGES**",
                   "VERDICT: REQUEST_CHANGES\nDone: __VERDICT: APPROVE__",
                   "VERDICT: APPROVE\n", "Findings\nVERDICT: REQUEST_CHANGES\n", "**VERDICT: REQUEST_CHANGES**\n", "_VERDICT: APPROVE_\n", None]
        # Prepare a real pack once per backend. All remaining report cases run
        # the unchanged dispatch/report body against isolated copies of that pack.
        # This matrix tests reports, not 42 identical Git/context preparations.
        source = SCRIPT.with_name("review-panel.sh").read_text()
        dispatch = source.split('    case $cli in\n', 1)[1].split('    esac\n', 1)[0]
        dispatch = 'case $cli in\n' + dispatch + 'esac\n'
        dispatch += source.split('  ln -s \"$r.attempt-$attempt.md\"', 1)[1].split('\n}\n', 1)[0]
        dispatch = dispatch.replace(' \"$out/$r.md\" || return 1', 'ln -s \"$r.attempt-$attempt.md\" \"$out/$r.md\" || return 1', 1)
        for family, cli in (("a", "codex"), ("b", "grok"), ("c", "kimi")):
            env["TEST_REVIEW_REPORT"] = json.dumps(reports[0])
            first = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), family + "-0",
                                    str(self.repo), str(summary), "generalist-" + family],
                                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
            commands = ["exec < /dev/null", "run_report() {",
                        "local t0 cli_status=0 verdict attempt=1 logs=$out/$r.attempt-1; t0=$(date +%s); " + dispatch, "}"]
            for index, report in enumerate(reports[1:], 1):
                panel = output / f"{family}-{index}"
                panel.mkdir()
                reviewer = "generalist-" + family
                shutil.copytree(output / (family + "-0") / (reviewer + ".pack"), panel / (reviewer + ".pack"))
                (panel / (reviewer + ".prompt")).symlink_to(reviewer + ".pack/pack.txt")
                values = dict(out=str(panel), r=reviewer, cli=cli, model="test-model", tier="", effort="high",
                              sandbox="read-only", dir=str(self.repo), here=str(SCRIPT.parent),
                              prompt=str(panel / (reviewer + ".prompt")), TEST_REVIEW_REPORT=json.dumps(report))
                commands.extend("export " + key + "=" + shlex.quote(value) for key, value in values.items())
                commands += ["run_report", 'echo $? > "$out/status"']
            batch = subprocess.run(["bash", "-c", "\n".join(commands)],
                                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)
            self.assertEqual(batch.returncode, 0, batch.stdout + batch.stderr)
            for index, report in enumerate(reports):
                with self.subTest(cli=cli, report=report):
                    name = f"{family}-{index}"
                    result = first if index == 0 else subprocess.CompletedProcess(
                        batch.args, int((output / name / "status").read_text()), batch.stdout, batch.stderr)
                    recorded = (output / name / "summary.txt").read_text()
                    if index < 5 or report is None:
                        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertIn(f"generalist-{family} failed: reviewer report", recorded)
                        self.assertIn("missing valid VERDICT", recorded)
                        self.assertNotIn("verdict=", recorded)
                    else:
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertIn("verdict=" + ("REQUEST_CHANGES" if "REQUEST_CHANGES" in report else "APPROVE"), recorded)





class PanelBoundaryTests(PrepareFixture, unittest.TestCase):
    def test_unknown_panel_cli_fails_reviewer(self):
        summary, output, env = self.panel_fixture()
        Path(env["REVIEW_PANEL_CONF"]).write_text("a = codexx test-model - high\n")
        env["REVIEW_BASE"] = "origin/trunk"
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "unknown-cli", str(self.repo), str(summary), "generalist-a"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0)
        recorded = (output / "unknown-cli" / "summary.txt").read_text()
        self.assertIn("generalist-a failed:", recorded)
        self.assertNotIn("skipped", recorded)

    def test_panel_invalid_checkout_leaves_outputs_untouched(self):
        summary, output, env = self.panel_fixture()
        panel = output / "invalid-checkout"
        panel.mkdir(parents=True)
        saved = panel / "summary.txt"
        saved.write_text("previous run\n")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), panel.name,
                                 str(self.root / "absent"), str(summary), "generalist-a"],
                                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(saved.read_text(), "previous run\n")

    def test_panel_rejects_duplicate_reviewers_before_output_changes(self):
        summary, output, env = self.panel_fixture()
        panel = output / "duplicate"
        panel.mkdir(parents=True)
        (panel / "summary.txt").write_text("Existing summary")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "duplicate",
                                 str(self.repo), str(summary), "generalist-a", "generalist-a"],
                                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("duplicate reviewer", result.stderr)
        self.assertEqual((panel / "summary.txt").read_text(), "Existing summary")

    def test_panel_base_failure_is_recorded_in_a_fresh_directory(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "missing-ref"
        panel = output / "badbase"
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "badbase",
                                 str(self.repo), str(summary), "generalist-a"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("base resolution", (panel / "summary.txt").read_text())
        self.assertFalse(any(panel.glob("generalist-a.*")))

    def test_panel_reuse_refuses_and_preserves_previous_provenance(self):
        summary, output, env = self.panel_fixture(summary_exists=False)
        env["REVIEW_BASE"] = "origin/trunk"
        for family in ("a", "c"):
            with self.subTest(family=family):
                panel = output / family
                panel.mkdir(parents=True)
                reviewer = "generalist-" + family
                suffixes = ("md", "jsonl", "json", "err", "prepare.err", "prompt", "task")
                for suffix in suffixes:
                    (panel / f"{reviewer}.{suffix}").write_text("previous run\n")
                (panel / "summary.txt").write_text("previous run verdict=APPROVE\n")
                pack = panel / f"{reviewer}.pack"
                pack.mkdir()
                (pack / "pack.txt").write_text("pinned previous prompt\n")
                (pack / "manifest.json").write_text('{"previous": true}\n')
                untouched = (panel / f"{reviewer}.notes", panel / "generalist-b.md")
                for path in untouched:
                    path.write_text("keep\n")
                result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), family,
                                         str(self.repo), str(summary), reviewer],
                                        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("fresh panel directory", result.stderr)
                self.assertEqual((panel / "summary.txt").read_text(), "previous run verdict=APPROVE\n")
                for suffix in suffixes:
                    path = panel / f"{reviewer}.{suffix}"
                    self.assertEqual(path.read_text(), "previous run\n")
                self.assertEqual((pack / "pack.txt").read_text(), "pinned previous prompt\n")
                self.assertEqual((pack / "manifest.json").read_text(), '{"previous": true}\n')
                for path in untouched:
                    self.assertEqual(path.read_text(), "keep\n")

    def test_panel_name_traversal_preserves_checkout_files(self):
        summary, _, env = self.panel_fixture()
        env.pop("REVIEW_PANEL_OUT")
        env["REVIEW_BASE"] = "origin/trunk"
        saved = {"summary.txt": "keep summary\n", "generalist-a.md": "keep report\n"}
        for filename, content in saved.items():
            (self.repo / filename).write_text(content)
        result = subprocess.run(
            ["bash", str(SCRIPT.with_name("review-panel.sh")), "../..",
             str(self.repo), str(summary), "generalist-a"],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        for filename, content in saved.items():
            self.assertTrue((self.repo / filename).exists(), f"cleanup deleted {filename}")
            self.assertEqual((self.repo / filename).read_text(), content)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("invalid panel name", result.stderr)
        self.assertFalse((self.repo / ".tmp").exists())

    def test_panel_rejects_invalid_panel_names_before_output_changes(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        for name in ("", ".", "..", "../escape", "nested/round", "/absolute",
                     r"nested\round", ".hidden", "-round", "_round", "round name",
                     "round\n", "röund"):
            with self.subTest(name=name):
                result = subprocess.run(
                    ["bash", str(SCRIPT.with_name("review-panel.sh")), name,
                     str(self.repo), str(summary), "generalist-a"],
                    capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("invalid panel name", result.stderr)
                self.assertFalse(output.exists())

    def test_panel_directory_must_resolve_strictly_inside_output_root(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        output.mkdir()
        # Reject the root itself, a sibling sharing its prefix, and the checkout.
        sibling = output.with_name(output.name + "-other")
        sibling.mkdir()
        for target in (output, sibling, self.repo):
            with self.subTest(target=target):
                saved = {"summary.txt": "keep summary\n", "generalist-a.md": "keep report\n"}
                for filename, content in saved.items():
                    (target / filename).write_text(content)
                panel = output / ("round-" + target.name)
                panel.symlink_to(target, target_is_directory=True)
                result = subprocess.run(
                    ["bash", str(SCRIPT.with_name("review-panel.sh")), panel.name,
                     str(self.repo), str(summary), "generalist-a"],
                    capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                for filename, content in saved.items():
                    self.assertTrue((target / filename).exists(), f"cleanup deleted {filename}")
                    self.assertEqual((target / filename).read_text(), content)
                self.assertTrue(panel.is_symlink())
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("outside output root", result.stderr)

    def test_panel_rejects_traversal_before_deleting_outside_files(self):
        summary, _, env = self.panel_fixture()
        env.pop("REVIEW_PANEL_OUT")
        env["REVIEW_BASE"] = "origin/trunk"
        victim = self.repo / "README.md"
        victim.write_text("keep outside panel\n")
        result = subprocess.run(["bash", str(SCRIPT.with_name("review-panel.sh")), "round",
                                 str(self.repo), str(summary), "../../../README"],
                                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertTrue(victim.exists(), "cleanup deleted checkout README.md")
        self.assertEqual(victim.read_text(), "keep outside panel\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid reviewer", result.stderr)
        self.assertFalse((self.repo / ".tmp" / "review-panel").exists())

    def test_panel_rejects_invalid_or_unknown_reviewers_before_any_output_changes(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        panel = output / "existing"
        panel.mkdir(parents=True)
        saved = {"summary.txt": "keep summary\n", "generalist-a.md": "keep report\n"}
        for filename, content in saved.items():
            (panel / filename).write_text(content)
        for reviewer in ("", "../generalist-a", "/generalist-a", "generalist_a",
                         "Generalist-a", "generalist-a\n", "unknown-reviewer"):
            for name in ("new", "existing"):
                with self.subTest(reviewer=reviewer, panel=name):
                    result = subprocess.run(
                        ["bash", str(SCRIPT.with_name("review-panel.sh")), name,
                         str(self.repo), str(summary), "generalist-a", reviewer],
                        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("invalid reviewer", result.stderr)
                    self.assertFalse((output / "new").exists())
                    self.assertEqual({p.name: p.read_text() for p in panel.iterdir()}, saved)

    def test_panel_refuses_cleanup_paths_resolving_outside_panel(self):
        summary, output, env = self.panel_fixture()
        env["REVIEW_BASE"] = "origin/trunk"
        filenames = [f"generalist-a.{suffix}" for suffix in
                     ("md", "jsonl", "json", "err", "prepare.err", "prompt")]
        filenames.append("summary.txt")
        for filename in filenames:
            with self.subTest(filename=filename):
                panel = output / ("round-" + filename)
                panel.mkdir(parents=True)
                # A sibling sharing the panel's prefix is still outside it.
                outside = output / (panel.name + "-other")
                outside.mkdir()
                victim = outside / "keep.txt"
                victim.write_text("keep outside panel\n")
                for name in filenames:
                    (panel / name).write_text("previous run\n")
                link = panel / filename
                link.unlink()
                link.symlink_to(victim)
                result = subprocess.run(
                    ["bash", str(SCRIPT.with_name("review-panel.sh")), panel.name,
                     str(self.repo), str(summary), "generalist-a"],
                    capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
                self.assertTrue(link.is_symlink(), "escaping cleanup path was removed")
                self.assertEqual(victim.read_text(), "keep outside panel\n")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("fresh panel directory", result.stderr)
                for name in filenames:
                    if name != filename:
                        self.assertEqual((panel / name).read_text(), "previous run\n")
                link.unlink()



if __name__ == "__main__":
    unittest.main()
