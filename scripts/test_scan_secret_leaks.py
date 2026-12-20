#!/usr/bin/env python3
"""Unit tests for scan_secret_leaks.py (synthetic tokens constructed dynamically)."""

import base64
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan_secret_leaks as scanner  # noqa: E402


def fake_jwt() -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    pld = base64.urlsafe_b64encode(b'{"sub":"synth","iat":1700000000}').decode().rstrip("=")
    sig = "AbCdEfGhIjKlMnOpQrStUvWx"
    return f"{hdr}.{pld}.{sig}"


def run_cli(argv: list[str], cwd: Path | None = None, stdin_bytes: bytes | None = None,
            stdout_stream: io.StringIO | None = None) -> tuple[int, str, str]:
    stdout, stderr = stdout_stream or io.StringIO(), io.StringIO()
    old_cwd = Path.cwd()
    old_stdin = sys.stdin
    try:
        if cwd is not None:
            os.chdir(cwd)
        if stdin_bytes is not None:
            sys.stdin = io.TextIOWrapper(io.BytesIO(stdin_bytes), encoding="utf-8")
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = scanner.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()
    finally:
        os.chdir(old_cwd)
        sys.stdin = old_stdin


def git_at(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


class TestScanSecretLeaks(unittest.TestCase):
    def test_detects_real_format_tokens_without_echoing_values(self) -> None:
        pem = "-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj"
        openai = "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
        gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        aws = "AKIA" + "IOSFODNN7EXAMPLE"
        stripe = "sk_" + "live_" + "51AbCdEfGhIjKlMnOpQrStUv"
        jwt = fake_jwt()
        payload = "\n".join([pem, openai, gh, aws, stripe, jwt]) + "\n"
        code, out, _ = run_cli(["--stdin"], stdin_bytes=payload.encode("utf-8"))
        self.assertEqual(code, 1)
        self.assertIn("[private-key-block]", out)
        self.assertIn("[openai-key]", out)
        self.assertIn("[github-token]", out)
        self.assertIn("[aws-access-key]", out)
        self.assertIn("[stripe-live-key]", out)
        self.assertIn("[jwt]", out)
        # Ensure zero matched values appear anywhere in output.
        for secret in (openai, gh, aws, stripe, jwt):
            self.assertNotIn(secret, out)

    def test_zero_false_alarms_on_templates_defaults_and_dev_uris(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".env.example").write_text("OPENAI_API_KEY=" + "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4\n")
            (root / ".default.env").write_text("CONFIG_PASSWORD=SuperLongDefaultValue98765\n")
            (root / "dev.env").write_text(
                "\n".join([
                    "SIGNER_SURI=//Alice",
                    "DISTRIBUTOR_MNEMONIC=//Bob",
                    "DB_PASS=password",
                    "API_KEY=your_api_key_here_12345",
                    "SECRET_KEY=REPLACE_WITH_REAL_SECRET_123",
                    "GOOGLE_CREDENTIALS_FILE=service-account.json",
                    "MASTER_KEY=${ENV_MASTER_KEY}",
                    "PASSWORD=ENUM_CONSTANT_NAME_ONLY",
                    "TEST_FAKE_KEY=sk-rotated-out-" + "a" * 20,
                    "BARE_PEM_HEADER='-----BEGIN " + "PRIVATE KEY-----\\n'",
                    "PROXY_PASSWORD=self._proxy_password",
                    "DB_PASSWORD=parsed.auth_password",
                    "API_KEY=client_secret_from_env",
                    "    pub api_key: Option<Zeroizing<String>>,",
                    "    api_key: CredentialBoundary,",
                ]) + "\n"
            )
            code, out, _ = run_cli(["--tree", str(root)])
            self.assertEqual(code, 0, out)
            self.assertIn("findings: 0", out)

    def test_pragma_allows_synthetic_fixture(self) -> None:
        tok = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
        line = f'TOKEN = "{tok}"  # secret-leak-guard: allow\n'
        code, out, _ = run_cli(["--stdin"], stdin_bytes=line.encode("utf-8"))
        self.assertEqual(code, 0, out)

    def test_high_entropy_assignment_and_auth_header(self) -> None:
        val = "9xK2mP7qR4tV8wY1zN5bC3dF"
        names = ("API_KEY", "SECRET_KEY", "ACCESS_KEY", "CLIENT_SECRET", "PRIVATE_KEY",
                 "AUTH_TOKEN", "BOT_TOKEN", "WEBHOOK_SECRET", "SIGNING_KEY", "MASTER_KEY",
                 "MNEMONIC", "PASSWORD", "PGPASSWORD", "MY_CUSTOM_API_KEY")
        text = "".join(f"{name}={val}\n" for name in names) + f"Authorization: Bearer {val}\n"
        code, out, _ = run_cli(["--stdin"], stdin_bytes=text.encode("utf-8"))
        self.assertEqual(code, 1)
        for index in range(1, len(names) + 1):
            self.assertIn(f"<stdin>:{index} [credential-assignment]", out)
        self.assertIn("[auth-header-secret]", out)
        self.assertNotIn(val, out)

    def test_extra_env_exact_match_never_leaks_value(self) -> None:
        secret = "customOpaqueToken!9zX4qL7mP2"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env_f = root / "local.env"
            env_f.write_text(f"SERVICE_TOKEN={secret}\n")
            log_f = root / "output.log"
            log_f.write_text(f"request failed with {secret}\n")
            code, out, _ = run_cli(["--files", str(log_f), "--extra-env-file", str(env_f)])
            self.assertEqual(code, 1)
            self.assertIn("[env-exact:SERVICE_TOKEN]", out)
            self.assertNotIn(secret, out)

    def test_traces_incremental_and_rewrite_recovery(self) -> None:
        tok = "sk-" + "ant-" + "api03-" + "AbCdEfGhIjKlMnOpQrStUvWxYz12"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            trace_dir = root / "sessions"
            trace_dir.mkdir()
            rollout = trace_dir / "rollout.jsonl"
            state = root / "state.json"
            # Malformed JSON line must still be scanned without aborting.
            rollout.write_text('{"ok": true}\n{corrupt json ' + tok + '\n')
            code, out, _ = run_cli(["--traces", str(trace_dir), "--state", str(state)])
            self.assertEqual(code, 1)
            self.assertIn("[anthropic-key]", out)
            self.assertNotIn(tok, out)
            self.assertEqual(out.strip().splitlines(), [
                f"{rollout}:2 [openai-key]", f"{rollout}:2 [anthropic-key]",
            ])
            self.assertEqual(json.loads(state.read_text())[str(rollout)]["line"], 3)
            self.assertEqual(os.stat(state).st_mode & 0o077, 0)

            # Second run from saved offset finds nothing new.
            code2, out2, _ = run_cli(["--traces", str(trace_dir), "--state", str(state)])
            self.assertEqual(code2, 0, out2)
            self.assertEqual(out2, "")

            # Truncated/rewritten rollout triggers warning + rescan instead of crash.
            rollout.write_text('{"rewritten": "' + tok + '"}\n')
            code3, out3, err3 = run_cli(["--traces", str(trace_dir), "--state", str(state)])
            self.assertEqual(code3, 1)
            self.assertNotIn(tok, out3)

    def test_trace_pem_and_incomplete_lines_resume(self) -> None:
        header = "-----BEGIN " + "PRIVATE KEY-----"
        body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj"
        token = "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
        with tempfile.TemporaryDirectory() as td:
            log, state = Path(td) / "trace.log", Path(td) / "state.json"
            log.write_text(header + "\n")
            self.assertEqual(run_cli(["--traces", str(log), "--state", str(state)])[1], "")
            self.assertEqual(json.loads(state.read_text())[str(log)]["offset"], 0)
            prior_state = state.read_text()
            with log.open("a") as fh:
                fh.write(body + "\n" + token[:20])
            code, out, _ = run_cli(["--traces", str(log), "--state", str(state)])
            self.assertEqual(code, 2)
            self.assertEqual(out, f"{log}:1 [private-key-block]\n")
            self.assertEqual(state.read_text(), prior_state)
            with log.open("a") as fh:
                fh.write(token[20:] + "\n")
            code, out, _ = run_cli(["--traces", str(log), "--state", str(state)])
            self.assertEqual((code, out), (1, f"{log}:1 [private-key-block]\n{log}:3 [openai-key]\n"))
            log.write_text(token)
            self.assertEqual(run_cli(["--traces", str(log)])[1], f"{log}:1 [openai-key]\n")
            log.write_text(header + "\n" + body)
            self.assertEqual(run_cli(["--traces", str(log)])[1], f"{log}:1 [private-key-block]\n")

    def test_trace_missing_root_preserves_state_and_reports_incomplete(self) -> None:
        token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good, missing, state = root / "good.log", root / "missing.log", root / "state.json"
            good.write_text(token + "\n")
            prior = {str(missing): {"inode": 7, "size": 10, "mtime_ns": 1, "offset": 4, "line": 2}}
            state.write_text(json.dumps(prior))
            code, out, err = run_cli(["--traces", str(good), str(missing), "--state", str(state)])
            self.assertEqual(code, 2)
            self.assertEqual(out, f"{good}:1 [github-token]\n")
            self.assertEqual(err, "error: incomplete trace scan\n")
            self.assertEqual(state.read_text(), json.dumps(prior))
            code, out, _ = run_cli(["--traces", str(missing)])
            self.assertEqual((code, out), (2, ""))

    def test_trace_walk_read_and_state_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            log, state = root / "trace.log", root / "state.json"
            log.write_text("safe\n")
            def failed_walk(*args, **kwargs):
                kwargs["onerror"](OSError("private detail"))
                return iter(())

            with mock.patch.object(scanner.os, "walk", side_effect=failed_walk):
                code, _, err = run_cli(["--traces", str(root)])
            self.assertEqual(code, 2)
            self.assertEqual(err, "error: incomplete trace scan\n")
            with mock.patch.object(Path, "open", side_effect=OSError("private detail")):
                code, _, err = run_cli(["--traces", str(log)])
            self.assertEqual(code, 2)
            self.assertEqual(err, "error: incomplete trace scan\n")
            original_stat = Path.stat
            def failed_stat(path, *args, **kwargs):
                if path == log:
                    raise OSError("private detail")
                return original_stat(path, *args, **kwargs)
            with mock.patch.object(Path, "stat", failed_stat):
                code, _, err = run_cli(["--traces", str(root)])
            self.assertEqual((code, err), (2, "error: incomplete trace scan\n"))
            token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
            log.write_text(token + "\n")
            original_exists = Path.exists
            def failed_exists(path):
                if path == root:
                    raise OSError("private detail")
                return original_exists(path)
            with mock.patch.object(Path, "exists", failed_exists):
                code, out, err = run_cli(["--traces", str(root), str(log)])
            self.assertEqual((code, out, err), (2, f"{log}:1 [github-token]\n", "error: incomplete trace scan\n"))
            state.write_text("{invalid")
            code, _, err = run_cli(["--traces", str(log), "--state", str(state)])
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))
            state.write_text(json.dumps({str(log): {"inode": log.stat().st_ino, "offset": 5}}))
            self.assertIn("[github-token]", run_cli(["--traces", str(log), "--state", str(state)])[1])
            self.assertEqual(json.loads(state.read_text())[str(log)]["line"], 2)
            for stale in (
                {"inode": log.stat().st_ino + 1, "offset": 5, "line": 2},
                {"inode": log.stat().st_ino, "offset": 99, "line": 2},
                {"inode": log.stat().st_ino, "offset": 5, "line": 0},
            ):
                state.write_text(json.dumps({str(log): stale}))
                self.assertIn("[github-token]", run_cli(["--traces", str(log), "--state", str(state)])[1])
                self.assertEqual(json.loads(state.read_text())[str(log)]["line"], 2)
            with mock.patch.object(scanner.os, "walk", side_effect=failed_walk):
                code, _, err = run_cli(["--tree", str(root)])
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))

    def test_trace_flush_failure_keeps_checkpoint(self) -> None:
        class FailingStream(io.StringIO):
            def flush(self) -> None:
                raise OSError("private detail")

        with tempfile.TemporaryDirectory() as td:
            log, state = Path(td) / "trace.log", Path(td) / "state.json"
            log.write_text("ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6\n")
            code, out, err = run_cli(["--traces", str(log), "--state", str(state)],
                                     stdout_stream=FailingStream())
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))
            self.assertEqual(out, f"{log}:1 [github-token]\n")
            self.assertFalse(state.exists())

    def test_explicit_inputs_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            missing, directory = root / "missing", root / "directory"
            directory.mkdir()
            regular, link, archive = root / "input.txt", root / "link", root / "bundle.tar.gz"
            regular.write_text("safe\n")
            link.symlink_to(regular)
            archive.write_bytes(b"archive")
            for path in (missing, directory, link, archive):
                with self.subTest(path=path.name):
                    code, _, err = run_cli(["--files", str(path)])
                    self.assertEqual((code, err), (2, "error: unable to scan input\n"))
            for path in (missing, directory, link):
                with self.subTest(env=path.name):
                    code, _, err = run_cli(["--files", str(regular), "--extra-env-file", str(path)])
                    self.assertEqual((code, err), (2, "error: unable to scan input\n"))
            archive.write_bytes(b"x" * 1_000_001)
            code, _, _ = run_cli(["--files", str(regular), "--extra-env-file", str(archive)])
            self.assertEqual(code, 2)
            with mock.patch.object(Path, "read_bytes", side_effect=OSError("private detail")):
                code, _, err = run_cli(["--files", str(regular)])
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))
            with mock.patch.object(Path, "read_text", side_effect=OSError("private detail")):
                code, _, err = run_cli(["--files", str(regular), "--extra-env-file", str(regular)])
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))

    def test_git_staged_mode(self) -> None:
        tok = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz0123456"
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], stdin=subprocess.DEVNULL, check=True)
            (repo / "my file.txt").write_text(f"k={tok}\n")
            subprocess.run(["git", "-C", str(repo), "add", "my file.txt"], stdin=subprocess.DEVNULL, check=True)
            code, out, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code, 1)
            self.assertIn("my file.txt:1 [google-api-key]", out)
            self.assertNotIn(tok, out)

            # Safe staged file passes.
            (repo / "my file.txt").write_text("k=placeholder_value_123456\n")
            subprocess.run(["git", "-C", str(repo), "add", "my file.txt"], stdin=subprocess.DEVNULL, check=True)
            code2, out2, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code2, 0, out2)

    def test_git_modes_use_snapshot_neighbors(self) -> None:
        header = "-----BEGIN " + "PRIVATE KEY-----"
        body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj"
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            git_at(repo, "init", "-q", "-b", "main")
            git_at(repo, "config", "user.name", "Synthetic")
            git_at(repo, "config", "user.email", "synthetic@example.invalid")
            git_at(repo, "config", "core.hooksPath", "/dev/null")
            git_at(repo, "config", "diff.noprefix", "true")
            git_at(repo, "config", "diff.mybin.binary", "true")
            (repo / ".gitattributes").write_text("*.txt diff=mybin\n")
            git_at(repo, "add", ".gitattributes")
            file = repo / "my file.txt"
            file.write_text("safe\nsafe\n" + "padding\n" * 5 + "safe\n")
            git_at(repo, "add", file.name)
            git_at(repo, "commit", "-qm", "baseline")
            base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                  stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout.decode().strip()
            # Added header and body in separate hunks cannot form a PEM block.
            file.write_text(header + "\nsafe\n" + "padding\n" * 5 + body + "\n")
            git_at(repo, "add", file.name)
            self.assertEqual(run_cli(["--git-staged"], cwd=repo)[0], 0)
            # Adding the immediate body completes the unchanged header.
            file.write_text(header + "\n" + body + "\n" + "padding\n" * 5 + "safe\n")
            git_at(repo, "add", file.name)
            code, out, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code, 1)
            self.assertIn("my file.txt:1 [private-key-block]", out)
            git_at(repo, "commit", "-qm", "complete")
            code, out, _ = run_cli(["--diff", base], cwd=repo)
            self.assertEqual(code, 1)
            self.assertIn("my file.txt:1 [private-key-block]", out)
            # A staged header also sees an unchanged next line in the index.
            file.write_text("safe\n" + body + "\n")
            git_at(repo, "add", file.name)
            git_at(repo, "commit", "-qm", "body baseline")
            file.write_text(header + "\n" + body + "\n")
            git_at(repo, "add", file.name)
            code, out, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code, 1)
            self.assertIn("my file.txt:1 [private-key-block]", out)

    def test_staged_index_change_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            git_at(repo, "init", "-q", "-b", "main")
            (repo / "safe.txt").write_text("safe\n")
            git_at(repo, "add", "safe.txt")
            original_git = scanner.git
            writes = 0

            def changing_git(path, *args):
                nonlocal writes
                if args == ("write-tree",):
                    writes += 1
                    if writes == 2:
                        return b"0" * 40
                return original_git(path, *args)

            with mock.patch.object(scanner, "git", side_effect=changing_git):
                code, _, err = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual((code, err), (2, "error: unable to scan input\n"))


if __name__ == "__main__":
    unittest.main()
