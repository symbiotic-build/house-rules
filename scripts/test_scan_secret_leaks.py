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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan_secret_leaks as scanner  # noqa: E402


def fake_jwt() -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    pld = base64.urlsafe_b64encode(b'{"sub":"synth","iat":1700000000}').decode().rstrip("=")
    sig = "AbCdEfGhIjKlMnOpQrStUvWx"
    return f"{hdr}.{pld}.{sig}"


def run_cli(argv: list[str], cwd: Path | None = None, stdin_bytes: bytes | None = None) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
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
        text = f"MY_CUSTOM_API_KEY={val}\nAuthorization: Bearer {val}\n"
        code, out, _ = run_cli(["--stdin"], stdin_bytes=text.encode("utf-8"))
        self.assertEqual(code, 1)
        self.assertIn("[credential-assignment]", out)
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
            self.assertEqual(os.stat(state).st_mode & 0o077, 0)

            # Second run from saved offset finds nothing new.
            code2, out2, _ = run_cli(["--traces", str(trace_dir), "--state", str(state)])
            self.assertEqual(code2, 0, out2)

            # Truncated/rewritten rollout triggers warning + rescan instead of crash.
            rollout.write_text('{"rewritten": "' + tok + '"}\n')
            code3, out3, err3 = run_cli(["--traces", str(trace_dir), "--state", str(state)])
            self.assertEqual(code3, 1)
            self.assertIn("warnings: 1", err3)
            self.assertNotIn(tok, out3)

    def test_git_staged_mode(self) -> None:
        tok = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz0123456"
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], stdin=subprocess.DEVNULL, check=True)
            (repo / "app.txt").write_text(f"k={tok}\n")
            subprocess.run(["git", "-C", str(repo), "add", "app.txt"], stdin=subprocess.DEVNULL, check=True)
            code, out, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code, 1)
            self.assertIn("app.txt:1 [google-api-key]", out)
            self.assertNotIn(tok, out)

            # Safe staged file passes.
            (repo / "app.txt").write_text("k=placeholder_value_123456\n")
            subprocess.run(["git", "-C", str(repo), "add", "app.txt"], stdin=subprocess.DEVNULL, check=True)
            code2, out2, _ = run_cli(["--git-staged"], cwd=repo)
            self.assertEqual(code2, 0, out2)


if __name__ == "__main__":
    unittest.main()
