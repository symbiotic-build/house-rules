#!/usr/bin/env python3
"""Table-driven unit tests for deterministic PR diff telemetry and test-hygiene checks."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_hygiene


def _git(repo, *args):
    env = os.environ.copy()
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    })
    res = subprocess.run(["git", "-C", str(repo), *args], env=env, text=True, capture_output=True, stdin=subprocess.DEVNULL)
    if res.returncode:
        raise RuntimeError(res.stderr)
    return res.stdout.strip()


def _commit_files(repo, files, message):
    changed_paths = []
    for rel, content in files.items():
        path = repo / rel
        if content is None:
            if path.exists():
                path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        changed_paths.append(rel)
    _git(repo, "add", "--all", "--", *changed_paths)
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


class PrHygieneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-b", "main")
        self.base = _commit_files(self.repo, {"src/lib.rs": "pub fn ok() -> bool { true }\n"}, "base")
        _git(self.repo, "checkout", "-qb", "feature")

    def test_hygiene_flag_cases(self):
        readme_name = "README." + "md"
        shell_runner = 'Command::new("' + 'sh")'
        wall_sleep = "std::thread::" + "sleep(std::time::Duration::from_millis(10));"
        rule_ref = '"skills/pr-ready/' + 'SKILL.md"'
        rule_assert = 'assert!(text.' + 'contains("never push past round six"));'

        cases = [
            (
                "clean_compact_pr",
                {"src/core.rs": "".join(f"pub fn f{i}() -> i32 {{ {i} }}\n" for i in range(40)),
                 "tests/core_test.rs": "#[test]\nfn test_ok() {\n    assert_eq!(1, 1);\n}\n"},
                None,
                set(),
                0,
            ),
            (
                "test_volume_and_file_monolith",
                {"src/core.rs": "pub fn x() -> i32 { 1 }\n",
                 "tests/big_tests.rs": "".join(f"#[test]\nfn test_{i}() {{ assert_eq!({i}, {i}); }}\n" for i in range(320))},
                None,
                {"TEST_VOLUME_BLOAT", "TEST_MONOLITH"},
                2,
            ),
            (
                "monolithic_test_function_over_120_lines",
                {"src/core.rs": "".join(f"pub fn p{i}() {{}}\n" for i in range(200)),
                 "tests/single_tests.rs": "#[test]\nfn test_giant_harness() {\n" + "".join("    let _x = 1;\n" for _ in range(125)) + "}\n"},
                None,
                {"TEST_MONOLITH"},
                2,
            ),
            (
                "pr_size_bloat_over_2500",
                {"src/huge.rs": "".join(f"pub fn h{i}() {{}}\n" for i in range(2550))},
                None,
                {"PR_SIZE_BLOAT"},
                2,
            ),
            (
                "forbidden_readme_sleep_and_rule_prose",
                {"src/core.rs": "pub fn x() -> i32 { 1 }\n",
                 "tests/bad_tests.rs": "\n".join([
                     "#[test]",
                     "fn test_forbidden() {",
                     f'    let doc = std::fs::read_to_string("{readme_name}").unwrap();',
                     '    let _fence = "```sh";',
                     f"    let _ = {shell_runner};",
                     f"    {wall_sleep}",
                     f"    let text = std::fs::read_to_string({rule_ref}).unwrap();",
                     f"    {rule_assert}",
                     "    assert!(!doc.is_empty());",
                     "}",
                 ]) + "\n"},
                None,
                {"FORBIDDEN_TEST_PATTERN"},
                2,
            ),
            (
                "fix_round_expansion_since_last_head",
                {"src/core.rs": "pub fn base_fix() -> i32 { 1 }\n"},
                {"src/core.rs": "pub fn base_fix() -> i32 { 2 }\n" + "".join(f"pub fn extra_{i}() {{}}\n" for i in range(130)),
                 "tests/fix_tests.rs": "".join(f"#[test]\nfn test_f{i}() {{}}\n" for i in range(85))},
                {"FIX_ROUND_EXPANSION"},
                2,
            ),
        ]
        self._run_cases(cases)

    def test_rust_inline_and_cleanup_cases(self):
        cases = [
            (
                "rust_inline_cfg_test_split_and_monolith",
                {"src/local.rs": "\n".join([
                    "pub fn real_prod() -> usize { 42 }",
                    "#[cfg(test)]",
                    "mod tests {",
                    "    #[test]",
                    "    fn test_inline_monolith() {",
                    *[f"        let v{i} = {i};" for i in range(125)],
                    "    }",
                    "}",
                ]) + "\n"},
                None,
                {"TEST_MONOLITH"},
                2,
            ),
            (
                "net_deletion_test_cleanup_passes",
                {"tests/bloat_tests.rs": "".join(f"#[test]\nfn test_b{i}() {{}}\n" for i in range(400)),
                 "src/local.rs": "pub fn keep() {}\n"},
                {"tests/bloat_tests.rs": "#[test]\nfn test_compact() { assert!(true); }\n",
                 "src/local.rs": "pub fn keep() {}\n#[cfg(test)]\nmod tests {\n" + "".join(f"    #[test]\n    fn test_m{i}() {{}}\n" for i in range(40)) + "}\n"},
                "__cleanup__",
                0,
            ),
            (
                "unrelated_readme_and_git_subprocess_no_false_positive",
                {"src/core.rs": "pub fn ok() -> bool { true }\n",
                 "tests/doc_test.py": "\n".join([
                     "import subprocess",
                     "def test_write_fixture(tmp):",
                     f'    victim = tmp / "README.{"md"}"',
                     '    victim.write_text("hello")',
                     '    assert victim.read_text() == "hello"',
                     '    subprocess.run(["git", "status"])',
                     '    subprocess.run(["bash", "review-panel.sh"])',
                     "def test_shell():",
                     '    subprocess.run(["sh", "-c", "true"])',
                 ]) + "\n"},
                None,
                set(),
                0,
            ),
            (
                "extending_existing_test_fn_flags_monolith",
                {"src/core.rs": "".join(f"pub fn p{i}() {{}}\n" for i in range(250)),
                 "tests/ext_tests.rs": "#[test]\nfn test_existing() {\n    let a = 1;\n    let b = 2;\n}\n"},
                None,
                "__extend_existing__",
                2,
            ),
            (
                "deleted_rs_inline_cfg_test_counts_removed",
                {"src/old.rs": "pub fn a() {}\npub fn b() {}\n#[cfg(test)]\nmod tests {\n"
                 + "".join(f"    #[test]\n    fn test_r{i}() {{}}\n" for i in range(10)) + "}\n"},
                {"src/old.rs": None},
                "__deleted_rs__",
                0,
            ),
            (
                "cfg_any_test_or_feature_stays_prod",
                {"src/bench.rs": "#[cfg(any(test, feature = \"bench\"))]\nmod shared {\n"
                 + "".join(f"    pub fn s{i}() {{}}\n" for i in range(140))
                 + "}\n#[cfg(all(test, unix))]\nmod unit {\n"
                 + "    #[test]\n    fn test_u() {\n        assert_eq!(1, 1);\n    }\n}\n"},
                None,
                "__cfg_any__",
                0,
            ),
            (
                "lockfile_bloat_counts_toward_pr_size_bloat",
                {"src/core.rs": "pub fn ok() -> bool { true }\n",
                 "Cargo.lock": "".join(f"# pkg {i}\n" for i in range(2600))},
                None,
                "__lockfile_bloat__",
                2,
            ),
        ]
        self._run_cases(cases)

    def test_since_predating_advanced_base_skips_fix_expansion_and_fails_closed(self):
        _git(self.repo, "checkout", "-q", "main")
        main_before = _git(self.repo, "rev-parse", "HEAD")
        _git(self.repo, "checkout", "-qb", "adv_pr", main_before)
        since_head = _commit_files(self.repo, {"src/f.rs": "pub fn f() -> i32 { 1 }\n"}, "pr commit 1")
        _git(self.repo, "checkout", "-q", "main")
        main_after = _commit_files(
            self.repo,
            {"src/upstream_main.rs": "".join(f"pub fn m{i}() {{}}\n" for i in range(300))},
            "main advance",
        )
        _git(self.repo, "checkout", "-q", "adv_pr")
        _git(self.repo, "merge", "-q", "--no-ff", "main", "-m", "merge main")
        pr_head = _commit_files(self.repo, {"src/f.rs": "pub fn f() -> i32 { 2 }\n"}, "small pr fix")
        report = pr_hygiene.analyze_hygiene(self.repo, main_after, pr_head, since=since_head)
        self.assertIsNone(report["fix_summary"])
        self.assertTrue(report["fix_skipped_reason"])
        self.assertNotIn("FIX_ROUND_EXPANSION", {f["code"] for f in report["flags"]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pr_hygiene.main(
                ["--repo", str(self.repo), "--base", main_after, "--head", pr_head, "--since", since_head, "--fail-on-red-flag"]
            )
        self.assertEqual(rc, 2)
        self.assertIn("Fix-round diff: skipped", buf.getvalue())
        _git(self.repo, "checkout", "-qb", "replay_ref", main_after)
        replay_base = _commit_files(self.repo, {"src/f.rs": "pub fn f() -> i32 { 1 }\n"}, "replayed change")
        _git(self.repo, "checkout", "-q", "adv_pr")
        replayed = pr_hygiene.analyze_hygiene(self.repo, main_after, pr_head, since=replay_base)
        self.assertEqual(replayed["flags"], [])
        self.assertIsNotNone(replayed["fix_summary"])
        _git(self.repo, "remote", "add", "origin", "https://github.com/o/r.git")
        with self.assertRaisesRegex(pr_hygiene._prepare.PrepareError, "does not descend from merge base"):
            pr_hygiene._prepare.review(
                self.repo,
                type("A", (), {"pr": None, "summary": None, "rev": pr_head, "since": since_head, "role": "reviewer", "lens": None, "context_only": True, "format": "pack"})(),
                main_after, "origin",
            )

    def test_embedded_py_strings_and_git_diff_opts(self):
        py_body = "def test_embedded():\n    sample = '''\ndef test_a():\n    pass\n'''\n" + "".join("    x = 1\n" for _ in range(122))
        h1 = _commit_files(self.repo, {"tests/test_emb.py": "def test_embedded():\n    pass\n"}, "seed py")
        h2 = _commit_files(self.repo, {"tests/test_emb.py": py_body}, "expand py")
        rep = pr_hygiene.analyze_hygiene(self.repo, h1, h2)
        self.assertIn("TEST_MONOLITH", {f["code"] for f in rep["flags"]})
        check_rep = pr_hygiene.analyze_hygiene(self.repo, self.base, h2, since=h1)
        self.assertEqual(check_rep["fix_summary"]["largest_test_fn"]["name"], "test_embedded")
        self.assertGreaterEqual(check_rep["fix_summary"]["largest_test_fn"]["lines"], 122)
        c1 = _commit_files(self.repo, {"tests/test_ctx.py": "def test_first():\n    a = 1\n    b = 2\n    c = 3\n\ndef test_second():\n    keep = 0\n"}, "two fns")
        c2 = _commit_files(self.repo, {"tests/test_ctx.py": "def test_first():\n    a = 1\n    b = 2\n    c = 3\n\ndef test_second():\n    added_1 = 10\n    added_2 = 20\n    keep = 0\n"}, "boundary edit")
        old_opts = os.environ.get("GIT_DIFF_OPTS")
        try:
            os.environ["GIT_DIFF_OPTS"] = "--unified=3"
            rep_opts = pr_hygiene.analyze_hygiene(self.repo, c1, c2)
        finally:
            if old_opts is None:
                os.environ.pop("GIT_DIFF_OPTS", None)
            else:
                os.environ["GIT_DIFF_OPTS"] = old_opts
        self.assertEqual(rep_opts["summary"]["largest_test_fn"], {"path": "tests/test_ctx.py", "line": 6, "name": "test_second", "lines": 2})

    def _run_cases(self, cases):
        for name, first_files, second_files, expected_codes, expected_rc in cases:
            with self.subTest(name=name):
                _git(self.repo, "checkout", "-q", self.base)
                _git(self.repo, "checkout", "-q", "-B", f"case_{name}")
                h1 = _commit_files(self.repo, first_files, f"commit 1 {name}")
                since = None
                head = h1
                compare_base = self.base
                if expected_codes == "__cleanup__":
                    compare_base = h1
                    head = _commit_files(self.repo, second_files, f"commit 2 {name}")
                    expected_codes = set()
                elif expected_codes == "__extend_existing__":
                    compare_base = h1
                    head = _commit_files(
                        self.repo,
                        {"tests/ext_tests.rs": "#[test]\nfn test_existing() {\n    let a = 1;\n"
                         + "".join(f"    let _v{i} = {i};\n" for i in range(125)) + "    let b = 2;\n}\n"},
                        "extend existing test",
                    )
                    expected_codes = {"TEST_MONOLITH"}
                elif expected_codes == "__deleted_rs__":
                    compare_base = h1
                    head = _commit_files(self.repo, second_files, f"delete {name}")
                    expected_codes = set()
                elif expected_codes == "__cfg_any__":
                    expected_codes = set()
                elif expected_codes == "__lockfile_bloat__":
                    expected_codes = {"PR_SIZE_BLOAT"}
                elif second_files is not None:
                    since = h1
                    head = _commit_files(self.repo, second_files, f"commit 2 {name}")
                report = pr_hygiene.analyze_hygiene(self.repo, compare_base, head, since=since)
                if name == "rust_inline_cfg_test_split_and_monolith":
                    self.assertEqual(report["summary"]["prod_added"], 1)
                    self.assertGreater(report["summary"]["test_added"], 120)
                elif name == "net_deletion_test_cleanup_passes":
                    self.assertEqual(report["summary"]["prod_added"], 0)
                    self.assertLess(report["summary"]["net_test"], 0)
                elif name == "deleted_rs_inline_cfg_test_counts_removed":
                    self.assertEqual(report["summary"]["prod_removed"], 2)
                    self.assertEqual(report["summary"]["test_removed"], 23)
                elif name == "cfg_any_test_or_feature_stays_prod":
                    self.assertGreater(report["summary"]["prod_added"], 140)
                    self.assertEqual(report["summary"]["test_added"], 7)
                elif name == "lockfile_bloat_counts_toward_pr_size_bloat":
                    self.assertEqual(report["summary"]["prod_added"], 1)
                    self.assertEqual(report["summary"]["lock_added"], 2600)
                got_codes = {f["code"] for f in report["flags"]}
                self.assertEqual(got_codes, expected_codes, report)
                args = ["--repo", str(self.repo), "--base", compare_base, "--head", head, "--fail-on-red-flag"]
                if since:
                    args.extend(["--since", since])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(pr_hygiene.main(args), expected_rc)


if __name__ == "__main__":
    unittest.main()
