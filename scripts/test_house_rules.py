"""Focused tests for the remaining live capabilities of scripts/house_rules.py."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import house_rules as hr  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "house_rules.py"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, **GIT_ENV),
    ).stdout.decode().strip()


class HouseRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.seed = Path(tempfile.mkdtemp(prefix="hr-unit-seed-"))
        cls.work = cls.seed / "work"
        cls.bare = cls.seed / "remote.git"
        cls.work.mkdir()
        git(cls.work, "init", "-q", "-b", "main")
        (cls.work / "rules").mkdir()
        (cls.work / "rules" / "core.md").write_text("# Core\n", encoding="utf-8")
        (cls.work / "INDEX.md").write_text("# Index\n", encoding="utf-8")
        (cls.work / hr.RULESET).write_text(
            json.dumps({
                "version": 1,
                "context": ["rules/core.md"],
                "checks": {"whitespace": {"enabled": True}},
                "profiles": {"rust": {}},
            }),
            encoding="utf-8",
        )
        git(cls.work, "add", "INDEX.md", "ruleset.json", "rules/core.md")
        git(cls.work, "commit", "-q", "-m", "init")
        cls.rev = git(cls.work, "rev-parse", "HEAD")
        git(cls.seed, "clone", "-q", "--bare", str(cls.work), str(cls.bare))
        git(cls.bare, "config", "uploadpack.allowAnySHA1InWant", "true")
        cls.url = f"file://{cls.bare}"

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.seed.exists():
            for folder, _, _ in os.walk(str(cls.seed)):
                with contextlib.suppress(OSError):
                    os.chmod(folder, 0o755)
            shutil.rmtree(str(cls.seed))

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="hr-unit-"))
        self.addCleanup(lambda: hr.remove_tree(self.root))
        self.cache = self.root / "cache"
        self.home = self.root / "home"
        self.env = {
            "HOUSE_RULES_HOME": str(self.home),
            "HOUSE_RULES_CACHE": str(self.cache),
            "XDG_CONFIG_HOME": str(self.root / "xdg-cfg"),
            "XDG_CACHE_HOME": str(self.root / "xdg-cache"),
            **GIT_ENV,
        }
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        for key in (hr.LINK, hr.OVERRIDE, hr.RESOLVED):
            os.environ.pop(key, None)
        (self.home / hr.CONFIG).parent.mkdir(parents=True, exist_ok=True)
        (self.home / hr.CONFIG).write_text(
            json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": self.url, "ref": "main"}]}),
            encoding="utf-8",
        )

    def _run_cli(self, *args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, **(env_extra or {}))
        return subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), *args],
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )

    def test_resolve_fetched_reused_and_offline(self) -> None:
        # Use a test-local copy of the bare remote so moving it breaks real `git ls-remote`.
        local_remote = self.root / "remote.git"
        moved_remote = self.root / "remote-offline.git"
        shutil.copytree(self.bare, local_remote)
        local_url = f"file://{local_remote}"
        (self.home / hr.CONFIG).write_text(
            json.dumps({"version": 1, "sources": [{"name": "house-rules", "url": local_url, "ref": "main"}]}),
            encoding="utf-8",
        )

        first = hr.resolve(None)
        self.assertEqual(first["layers"][0]["source"], "fetched")
        self.assertEqual(first["layers"][0]["revision"], self.rev)
        self.assertEqual(first["layers"][0]["url"], local_url)
        self.assertTrue(first["layers"][0]["fetched"])
        self.assertEqual(first["context"], [{"layer": "house-rules", "path": "rules/core.md"}])

        second = hr.resolve(None)
        self.assertEqual(second["layers"][0]["source"], "reused")
        self.assertEqual(second["layers"][0]["revision"], self.rev)
        self.assertEqual(second["layers"][0]["url"], local_url)
        self.assertEqual(second["layers"][0]["fetched"], first["layers"][0]["fetched"])
        self.assertEqual(second["context"], [{"layer": "house-rules", "path": "rules/core.md"}])

        # Expire the reuse window and remove the remote so real Git resolution falls back offline.
        expired_fetched = hr.utc(time.time() - hr.REUSE_SECONDS - 10)
        for answer in (self.cache / "sources").glob("*/*/*.json"):
            data = json.loads(answer.read_text(encoding="utf-8"))
            data["fetched"] = expired_fetched
            answer.write_text(json.dumps(data), encoding="utf-8")
        local_remote.rename(moved_remote)
        third = hr.resolve(None)
        self.assertEqual(third["layers"][0]["source"], "offline")
        self.assertEqual(third["layers"][0]["revision"], self.rev)
        expected_clause = f"using house-rules main as last answered {expired_fetched}, {self.rev}"
        self.assertTrue(
            any(expected_clause in w for w in third["warnings"]),
            f"expected offline warning containing {expected_clause!r}; got {third['warnings']!r}",
        )

    def test_override_and_link_modes(self) -> None:
        # Ensure commit is cached first.
        hr.resolve(None)
        with mock.patch.dict(os.environ, {hr.OVERRIDE: self.rev}):
            over = hr.resolve(None)
        self.assertEqual(over["layers"][0]["source"], "override")
        self.assertEqual(over["layers"][0]["revision"], self.rev)
        self.assertTrue(
            any(hr.OVERRIDE in w and self.rev in w for w in over["warnings"]),
            f"expected override warning naming {hr.OVERRIDE} and {self.rev}; got {over['warnings']!r}",
        )

        with mock.patch.dict(os.environ, {hr.LINK: str(self.work)}):
            linked = hr.resolve(None)
        self.assertEqual(linked["layers"][0]["source"], "link")
        self.assertEqual(Path(linked["layers"][0]["tree"]).resolve(), self.work.resolve())
        self.assertTrue(
            any("LINKED" in w and str(self.work) in w for w in linked["warnings"]),
            f"expected link warning naming LINKED and {self.work}; got {linked['warnings']!r}",
        )

        with mock.patch.dict(os.environ, {hr.LINK: str(self.work), hr.OVERRIDE: self.rev}):
            with self.assertRaises(hr.Failure):
                hr.resolve(None)

        not_a_repo = self.root / "not-a-repo"
        not_a_repo.mkdir()
        with mock.patch.dict(os.environ, {hr.LINK: str(not_a_repo)}):
            with self.assertRaises(hr.Failure):
                hr.resolve(None)

    def test_link_unlink_cache_list_and_version(self) -> None:
        self.assertEqual(self._run_cli("link", str(self.work), "--url", self.url).returncode, 0)
        resolved = self._run_cli("resolve", "--json")
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        self.assertEqual(json.loads(resolved.stdout)["layers"][0]["source"], "link")

        self.assertEqual(self._run_cli("unlink", self.url).returncode, 0)
        after_unlink = self._run_cli("resolve", "--json")
        self.assertEqual(after_unlink.returncode, 0, after_unlink.stderr)
        layer = json.loads(after_unlink.stdout)["layers"][0]
        self.assertEqual(layer["source"], "fetched")
        self.assertEqual(layer["revision"], self.rev)

        listed = self._run_cli("cache", "list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn(self.url, listed.stdout)
        self.assertIn(f"branch main -> {self.rev}", listed.stdout)
        self.assertIn(f"tree {self.rev}", listed.stdout)
        self.assertIn("MiB in total", listed.stdout)
        self.assertNotIn(str(self.work), listed.stdout)

        hr.remove_tree(self.cache)
        refetched = self._run_cli("resolve", "--json")
        self.assertEqual(refetched.returncode, 0, refetched.stderr)
        refetched_layer = json.loads(refetched.stdout)["layers"][0]
        self.assertEqual(refetched_layer["source"], "fetched")
        self.assertEqual(refetched_layer["revision"], self.rev)

        ver = self._run_cli("version")
        self.assertEqual(ver.returncode, 0, ver.stderr)
        self.assertIn("version 2", ver.stdout)

    def test_url_rejects_credentials_and_transport_syntax(self) -> None:
        for bad in (
            "https://user:secret@example.invalid/repo.git",
            "https://user@example.invalid/repo.git",
            "ext::sh -c echo",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(hr.Failure):
                    hr.check_url(bad, "test url")

    def test_repository_config_rejects_removed_fields(self) -> None:
        with self.assertRaises(hr.Failure):
            hr.repository_config(
                json.dumps({"version": 2, "sources": [{"name": "house-rules", "ref": "main"}], "checks": {}}),
            )
        parsed = hr.repository_config(
            json.dumps({"version": 2, "sources": [{"name": "house-rules", "ref": "main"}]}),
        )
        self.assertEqual(parsed["sources"][0]["name"], "house-rules")

    def test_ruleset_validates_context_paths_and_accepts_legacy_fields(self) -> None:
        ok = hr.ruleset(
            json.dumps({
                "version": 1,
                "context": ["rules/core.md"],
                "checks": {"whitespace": {"enabled": True}},
                "budgets": {"pre-commit": {"seconds": 10}},
                "profiles": {"rust": {}},
            }),
            "ruleset.json",
        )
        self.assertEqual(ok, {"context": ["rules/core.md"]})
        for bad in (
            {"version": 1, "context": ["../escape.md"]},
            {"version": 1, "context": ["/abs/path.md"]},
            {"version": 1, "context": ["notes.txt"]},
            {"version": 1, "sources": []},
            {"version": 1, "unknown_field": 1},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(hr.Failure):
                    hr.ruleset(json.dumps(bad), "ruleset.json")

    def test_effective_rejects_missing_or_escaping_context_file(self) -> None:
        bad_tree = self.root / "bad-layer"
        bad_tree.mkdir()
        (bad_tree / hr.RULESET).write_text(json.dumps({"version": 1, "context": ["rules/missing.md"]}), encoding="utf-8")
        with self.assertRaises(hr.Failure):
            hr.effective({"layers": [{"name": "house-rules", "tree": str(bad_tree)}]})

        outside = self.root / "outside.md"
        outside.write_text("# secret\n", encoding="utf-8")
        escape_tree = self.root / "escape-layer"
        (escape_tree / "rules").mkdir(parents=True)
        os.symlink(outside, escape_tree / "rules" / "escape.md")
        (escape_tree / hr.RULESET).write_text(json.dumps({"version": 1, "context": ["rules/escape.md"]}), encoding="utf-8")
        with self.assertRaises(hr.Failure):
            hr.effective({"layers": [{"name": "house-rules", "tree": str(escape_tree)}]})

    def test_exec_hook_hands_resolution_and_deadline(self) -> None:
        hr.resolve(None)
        script = (
            "import json, os; "
            "print(json.dumps({'resolved': os.environ.get('HOUSE_RULES_RESOLVED'), "
            "'deadline': os.environ.get('HOUSE_RULES_DEADLINE')}))"
        )
        probe_path = self.work / "scripts" / "probe_hook.py"
        probe_path.parent.mkdir(parents=True, exist_ok=True)
        probe_path.write_text(script, encoding="utf-8")
        self.addCleanup(lambda: probe_path.unlink(missing_ok=True))
        started = time.time()
        proc = self._run_cli("exec", "--hook", "scripts/probe_hook.py", env_extra={hr.LINK: str(self.work)})
        finished = time.time()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        record = json.loads(out["resolved"])
        self.assertEqual(record["layers"][0]["name"], "house-rules")
        self.assertEqual(record["layers"][0]["source"], "link")
        self.assertEqual(record["layers"][0]["revision"], self.rev)
        deadline = float(out["deadline"])
        self.assertGreaterEqual(deadline, started + hr.HOOK_SECONDS - 0.01)
        self.assertLessEqual(deadline, finished + hr.HOOK_SECONDS + 0.01)

    def test_install_dry_run_and_version_output(self) -> None:
        proc = self._run_cli("install", "--dry-run", "--no-homes")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("would resolve", proc.stdout)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(hr.cmd_version(None), 0)
        self.assertIn("house-rules command", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
