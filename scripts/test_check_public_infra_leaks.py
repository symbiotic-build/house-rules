#!/usr/bin/env python3
"""Behavior and redaction checks for the public infrastructure guard."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_public_infra_leaks as guard  # noqa: E402

GUARD = ROOT / "scripts/check_public_infra_leaks.py"
PUBLIC_IP = "8.8." + "8.8"


def run_guard(*args, text=None, cwd=ROOT, env=None):
    stdout, stderr = io.StringIO(), io.StringIO()
    stdin_buf = io.TextIOWrapper(io.BytesIO(b"" if text is None else text.encode()))
    prev_cwd = os.getcwd()
    try:
        os.chdir(cwd)
        patch_env = mock.patch.dict(os.environ, env or {}, clear=False) if env else contextlib.nullcontext()
        with patch_env, mock.patch.object(sys, "stdin", stdin_buf), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                status = guard.main([str(a) for a in args])
            except SystemExit as exc:
                status = exc.code if isinstance(exc.code, int) else 1
    finally:
        os.chdir(prev_cwd)
    return status, stdout.getvalue(), stderr.getvalue()


def git(repo, *args):
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args],
                            stdin=subprocess.DEVNULL,
                            capture_output=True, text=True)
    if result.returncode:
        raise AssertionError("fixture git operation failed")


class PublicInfraGuardTest(unittest.TestCase):
    def assert_redacted(self, secret, rule, *args, text=None, cwd=ROOT, env=None):
        status, stdout, stderr = run_guard(*args, text=text, cwd=cwd, env=env)
        self.assertEqual(status, 1, (stdout, stderr))
        self.assertIn(f"[{rule}]", stdout)
        self.assertNotIn(secret, stdout + stderr)
        self.assertEqual(stderr, "")

    def test_non_allowlisted_ipv4_and_redaction(self):
        self.assert_redacted(PUBLIC_IP, "ipv4", "--stdin", text=PUBLIC_IP + "\n")

    def test_every_allowed_ipv4_network(self):
        addresses = ("192.0.2.1", "198.51.100.1", "203.0.113.1", "10.1.2.3",
                     "172.16.0.1", "172.31.255.254", "192.168.1.1", "127.0.0.1",
                     "169.254.1.1", "100.64.0.1", "100.127.255.254", "0.0.0.0",
                     "224.0.0.1", "239.255.255.255", "240.0.0.1", "255.255.255.255")
        status, stdout, stderr = run_guard("--stdin", text="\n".join(addresses))
        self.assertEqual((status, stdout, stderr), (0, "findings: 0\n", ""))

    def test_invalid_octet_and_five_part_identifier(self):
        status, stdout, stderr = run_guard("--stdin", text="999.1.2.3\n1.2.3.4.5\n1.2.3.4.5.\n")
        self.assertEqual((status, stdout, stderr), (0, "findings: 0\n", ""))

    def test_ipv4_sentence_periods_and_continuations(self):
        for suffix in (".", ". Next", ".)"):
            with self.subTest(suffix=suffix):
                self.assert_redacted(PUBLIC_IP, "ipv4", "--stdin", text=PUBLIC_IP + suffix)
        for suffix in (".5", ".5.", "-more", "_more", "word"):
            with self.subTest(suffix=suffix):
                self.assertEqual(run_guard("--stdin", text=PUBLIC_IP + suffix),
                                 (0, "findings: 0\n", ""))

    def test_ipv4_after_escaped_whitespace(self):
        for prefix in (r"foo\n", r"foo\r\n", r"foo\r", r"foo\t", r"\n"):
            with self.subTest(prefix=prefix):
                self.assert_redacted(PUBLIC_IP, "ipv4", "--stdin", text=prefix + PUBLIC_IP)
        for prefix in (r"foo\\n", "foo", "foon"):
            with self.subTest(prefix=prefix):
                self.assertEqual(run_guard("--stdin", text=prefix + PUBLIC_IP),
                                 (0, "findings: 0\n", ""))

    def test_provider_hostnames(self):
        hosts = ("node.vps.ovh." + "net", "NS42.IP-1-2-3." + "EU", "ubuntu-8gb-" + "region-1",
                 "ec2-1-2-3-4.us-test-1.compute." + "amazonaws.com",
                 "static.1.2.3.4.clients." + "your-server.de")
        for host in hosts:
            with self.subTest(host=host):
                self.assert_redacted(host, "provider-hostname", "--stdin", text=host)
        spaced = "node.vps.VPS provider." + "net"
        self.assertEqual(run_guard("--stdin", text=spaced), (0, "findings: 0\n", ""))

    def test_provider_hostname_sentence_periods_and_continuations(self):
        host = "node.vps.ovh." + "net"
        for suffix in (".", ". Next", ".)"):
            with self.subTest(suffix=suffix):
                self.assert_redacted(host, "provider-hostname", "--stdin", text=host + suffix)
        for value in (host + ".example", host + "-more", host + "_more",
                      "ubuntu-8gb-region-1.example.com"):
            with self.subTest(value=value):
                self.assertEqual(run_guard("--stdin", text=value), (0, "findings: 0\n", ""))

    def test_internal_paths_and_boundaries(self):
        root = "/etc/example-service"
        self.assertEqual(run_guard("--stdin", text=root), (0, "findings: 0\n", ""))
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "patterns"
            for content in (json.dumps({"paths": [root + "/", "/var/lib/example-control"]}),
                            root + "/\n/var/lib/example-control\n"):
                config.write_text(content)
                for value in (root, root + "/", root + "/config", root + ".",
                              root + ". Next", "/var/lib/example-control/config",
                              "See `" + root + "` for details.",
                              "See `" + root + ".` for details."):
                    with self.subTest(content=content, value=value):
                        self.assert_redacted(value, "internal-path", "--stdin", "--extra-patterns", config,
                                             text=value)
                for value in (root + "-docs", root + "ish", root + ".bak", "word" + root):
                    with self.subTest(content=content, value=value):
                        self.assertEqual(run_guard("--stdin", "--extra-patterns", config, text=value),
                                         (0, "findings: 0\n", ""))
            for content in (json.dumps({"paths": ["/"]}), "/\n", json.dumps({"paths": ["//"]}),
                            json.dumps({"paths": ["relative"]}), json.dumps({"paths": [""]}),
                            json.dumps({"literals": [""]}), json.dumps({"regexes": [""]})):
                config.write_text(content)
                self.assertEqual(run_guard("--stdin", "--extra-patterns", config, text="safe")[0], 2)
            config.write_text(json.dumps({"paths": [root]}))
            self.assert_redacted(root, "internal-path", "--stdin", text=root,
                                 env={"INFRA_LEAK_EXTRA_PATTERNS": str(config)})

    def test_allow_pragma_is_line_scoped(self):
        status, stdout, stderr = run_guard("--stdin", text=(PUBLIC_IP + " infra-leak-guard: allow\n"
                                                          + PUBLIC_IP + "\n"))
        self.assertEqual(status, 1)
        self.assertIn("<stdin>:2 [ipv4]", stdout)
        self.assertNotIn("<stdin>:1", stdout)
        self.assertNotIn(PUBLIC_IP, stdout + stderr)

    def test_files_and_commit_message_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "message.txt"
            path.write_text("safe\n" + PUBLIC_IP + "\n")
            self.assert_redacted(PUBLIC_IP, "ipv4", "--files", path)
            self.assert_redacted(PUBLIC_IP, "ipv4", "--commit-msg", path)
            path.write_bytes(b"safe\0" + PUBLIC_IP.encode())
            self.assertEqual(run_guard("--files", path)[0], 0)

    def test_repo_mode_scans_tracked_files_only(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            (repo / "tracked.txt").write_text(PUBLIC_IP + "\n")
            (repo / "untracked.txt").write_text(PUBLIC_IP + "\n")
            git(repo, "add", "tracked.txt")
            self.assert_redacted(PUBLIC_IP, "ipv4", "--repo", repo)
            (repo / "tracked.txt").write_bytes(b"binary\0" + PUBLIC_IP.encode())
            self.assertEqual(run_guard("--repo", repo)[0], 0)
            self.assertEqual(run_guard(cwd=repo)[0], 0)

    def test_repo_excludes_only_matching_report_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            host = "synthetic.vps.ovh." + "invalid"
            for relative in ("docs/reports/audit.md", "docs/reports-extra/x.md", "src/app.py"):
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(host + "\n")
            (repo / "audits").mkdir()
            (repo / "audits/history.md").write_text("synthetic record\n")
            git(repo, "add", ".")
            status, stdout, stderr = run_guard("--repo", repo, "--exclude-prefix", "docs/reports/")
            self.assertEqual((status, stdout, stderr),
                             (1, "docs/reports-extra/x.md:1 [provider-hostname]\n"
                              "src/app.py:1 [provider-hostname]\nfindings: 2\n",
                              "excluded-files: 1\n"))
            status, stdout, stderr = run_guard("--repo", repo, "--exclude-prefix", "docs/reports/",
                                               "--exclude-prefix", "audits/")
            self.assertEqual(status, 1)
            self.assertEqual(stderr, "excluded-files: 2\n")
            self.assertNotIn("audits/history.md", stdout + stderr)

    def test_tree_mode_without_git_skips_generated_dirs_and_respects_exclusions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for relative in (".git/config", "target/debug.txt", "node_modules/pkg/index.js",
                             ".venv/lib.py", "docs/reports/audit.md",
                             "docs/reports-extra/x.md", "src/app.py"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(PUBLIC_IP + "\n")
            (root / "linked_dir").symlink_to(root / "src")
            (root / "linked_secret").symlink_to(Path(PUBLIC_IP))
            status, stdout, stderr = run_guard("--tree", root, "--exclude-prefix", "docs/reports/")
            self.assertEqual((status, stdout, stderr),
                             (1, "docs/reports-extra/x.md:1 [ipv4]\n"
                              "linked_secret:1 [ipv4]\n"
                              "src/app.py:1 [ipv4]\nfindings: 3\n",
                              "excluded-files: 1\n"))
            self.assertNotIn(PUBLIC_IP, stdout + stderr)
            missing = root / ("missing-" + PUBLIC_IP)
            status, stdout, stderr = run_guard("--tree", missing)
            self.assertEqual(status, 2)
            self.assertNotIn(PUBLIC_IP, stdout + stderr)
            status, stdout, stderr = run_guard("--tree", root / "src/app.py")
            self.assertEqual(status, 2)

    def test_git_staged_excludes_only_matching_report_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            (repo / "deleted.txt").write_text("removed line\n")
            git(repo, "add", "deleted.txt")
            git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "-qm", "base")
            git(repo, "rm", "-q", "deleted.txt")
            host = "synthetic.vps.ovh." + "invalid"
            for relative in ("docs/reports/audit.md", "docs/reports-extra/x.md", "src/app.py",
                             'z"shareable.md'):
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(host + "\n" + host + "\n")
            git(repo, "add", ".")
            status, stdout, stderr = run_guard("--git-staged", "--exclude-prefix", "docs/reports",
                                               cwd=repo)
            self.assertEqual((status, stdout, stderr),
                             (1, "docs/reports-extra/x.md:1 [provider-hostname]\n"
                              "docs/reports-extra/x.md:2 [provider-hostname]\n"
                              "src/app.py:1 [provider-hostname]\n"
                              "src/app.py:2 [provider-hostname]\n"
                              'z"shareable.md:1 [provider-hostname]\n'
                              'z"shareable.md:2 [provider-hostname]\nfindings: 6\n',
                              "excluded-files: 1\n"))

    def test_exclude_prefix_rejects_other_modes_and_invalid_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "message.txt"
            path.write_text("safe\n")
            for mode in (("--stdin",), ("--files", path), ("--commit-msg", path)):
                with self.subTest(mode=mode):
                    status, stdout, stderr = run_guard(*mode, "--exclude-prefix", "docs/reports/")
                    self.assertEqual((status, stdout, stderr),
                                     (2, "", "error: invalid arguments\n"))
            for prefix in ("", "/docs/reports/", "docs/../reports/"):
                with self.subTest(prefix=prefix):
                    status, stdout, stderr = run_guard("--repo", ".", "--exclude-prefix", prefix)
                    self.assertEqual((status, stdout, stderr),
                                     (2, "", "error: invalid arguments\n"))

    def test_git_staged_scans_only_added_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            path = repo / "example.txt"
            path.write_text(PUBLIC_IP + "\n")
            git(repo, "add", "example.txt")
            git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "-qm", "base")
            path.write_text(PUBLIC_IP + "\n" + PUBLIC_IP + "\n")
            git(repo, "add", "example.txt")
            status, stdout, stderr = run_guard("--git-staged", cwd=repo)
            self.assertEqual((status, stdout, stderr), (1, "example.txt:2 [ipv4]\nfindings: 1\n", ""))
            path.write_text(PUBLIC_IP + "\n")
            self.assertEqual(run_guard("--git-staged", cwd=repo)[0], 1)
            path.write_text(PUBLIC_IP + "\n++ b/" + PUBLIC_IP + "\n")
            git(repo, "add", "example.txt")
            self.assert_redacted(PUBLIC_IP, "ipv4", "--git-staged", cwd=repo)

    def test_unicode_separator_preserves_physical_lines(self):
        content = "safe\u2028" + PUBLIC_IP + "\n" + PUBLIC_IP + "\n"
        status, stdout, stderr = run_guard("--stdin", text=content)
        self.assertEqual((status, stdout, stderr),
                         (1, "<stdin>:1 [ipv4]\n<stdin>:2 [ipv4]\nfindings: 2\n", ""))
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            path = repo / "example.txt"
            path.write_text(content)
            git(repo, "add", "example.txt")
            status, stdout, stderr = run_guard("--repo", repo)
            self.assertEqual((status, stdout, stderr),
                             (1, "example.txt:1 [ipv4]\nexample.txt:2 [ipv4]\nfindings: 2\n", ""))
            status, stdout, stderr = run_guard("--git-staged", cwd=repo)
            self.assertEqual((status, stdout, stderr),
                             (1, "example.txt:1 [ipv4]\nexample.txt:2 [ipv4]\nfindings: 2\n", ""))

    def test_extra_patterns_plain_json_and_environment(self):
        secret = "private-" + "fleet.example.invalid"
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "patterns"
            config.write_text(secret + "\n")
            self.assert_redacted(secret, "extra-literal", "--stdin", "--extra-patterns", config,
                                 text=secret)
            self.assert_redacted(secret, "extra-literal", "--stdin", text=secret,
                                 env={"INFRA_LEAK_EXTRA_PATTERNS": str(config)})
            config.write_text(json.dumps({"literals": [secret], "regexes": [r"fleet-[0-9]+"]}))
            self.assert_redacted(secret, "extra-literal", "--stdin", "--extra-patterns", config,
                                 text=secret)
            self.assert_redacted("fleet-42", "extra-regex", "--stdin", "--extra-patterns", config,
                                 text="fleet-42")

    def test_errors_are_redacted_and_use_exit_two(self):
        secret = "private-" + "fleet.example.invalid"
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / secret
            status, stdout, stderr = run_guard("--extra-patterns", missing, "--stdin", text="safe")
            self.assertEqual(status, 2)
            self.assertNotIn(secret, stdout + stderr)
            status, stdout, stderr = run_guard("--files", missing)
            self.assertEqual(status, 2)
            self.assertNotIn(secret, stdout + stderr)
            config = Path(folder) / "bad-patterns"
            config.write_text(json.dumps({"regexes": ["["]}))
            status, stdout, stderr = run_guard("--stdin", "--extra-patterns", config, text=secret)
            self.assertEqual(status, 2)
            self.assertNotIn(secret, stdout + stderr)

    def test_source_name_is_redacted_even_with_allow_pragma(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / (PUBLIC_IP + " infra-leak-guard: allow")
            path.write_text(PUBLIC_IP)
            self.assert_redacted(PUBLIC_IP, "ipv4", "--files", path)

    def test_cli_subprocess_redacts_stdin_finding(self):
        proc = subprocess.run([sys.executable, "-B", str(GUARD), "--stdin"],
                              input=(PUBLIC_IP + "\n").encode(), stdin=None,
                              capture_output=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 1)
        out = proc.stdout.decode() + proc.stderr.decode()
        self.assertIn("[ipv4]", out)
        self.assertNotIn(PUBLIC_IP, out)

if __name__ == "__main__":
    unittest.main()
