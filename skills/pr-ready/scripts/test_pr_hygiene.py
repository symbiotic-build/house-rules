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
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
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
        ]
        self._run_cases(cases)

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
                got_codes = {f["code"] for f in report["flags"]}
                self.assertEqual(got_codes, expected_codes, report)
                args = ["--repo", str(self.repo), "--base", compare_base, "--head", head, "--fail-on-red-flag"]
                if since:
                    args.extend(["--since", since])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(pr_hygiene.main(args), expected_rc)


if __name__ == "__main__":
    unittest.main()
