"""Tests for scripts/house_rules.py, against local fixture repositories only (no network)."""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import house_rules as hr  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "house_rules.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def run(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, stdin=subprocess.DEVNULL,
                          env=dict(os.environ, **GIT_ENV)).stdout.decode().strip()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="house-rules-test-"))
        self.addCleanup(self.cleanup)
        patch = mock.patch.dict(os.environ, {"HOUSE_RULES_CACHE": str(self.root / "cache"),
                                             "XDG_CONFIG_HOME": str(self.root / "config"), **GIT_ENV})
        patch.start()
        self.addCleanup(patch.stop)
        for name in (hr.LINK, hr.OVERRIDE, hr.RESOLVED):
            os.environ.pop(name, None)

    def cleanup(self):
        subprocess.run(["rm", "-rf", str(self.root)], check=False, stdin=subprocess.DEVNULL)

    def source(self, name, files):
        """A bare fixture source with one commit on main holding `files`; returns its file:// URL."""
        work = self.root / "work" / name
        work.mkdir(parents=True)
        run(work, "init", "-q", "-b", "main")
        self.commit(work, files)
        bare = self.root / "remotes" / f"{name}.git"
        run(self.root, "clone", "-q", "--bare", str(work), str(bare))
        run(bare, "config", "uploadpack.allowAnySHA1InWant", "true")
        run(work, "remote", "add", "origin", str(bare))
        return f"file://{bare}"

    def commit(self, work, files):
        for path, content in files.items():
            target = Path(work) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content if isinstance(content, str) else json.dumps(content))
        run(work, "add", "-A")
        run(work, "commit", "-q", "-m", "change")
        return run(work, "rev-parse", "HEAD")

    def push(self, name, files):
        work = self.root / "work" / name
        commit = self.commit(work, files)
        run(work, "push", "-q", "origin", "main")
        return commit

    def command(self, *args, stdin=b"", cwd=None, env=None):
        proc = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=stdin, stdin=None, capture_output=True,
                              cwd=str(cwd or self.root), env=dict(os.environ, **(env or {})))
        return proc.returncode, proc.stdout.decode(), proc.stderr.decode()

    def expire_answers(self):
        """Age every published branch and tag answer past the reuse window, as time passing would."""
        for path in Path(hr.cache_root(), "sources").glob("*/*/*.json"):
            record = json.loads(path.read_text())
            record["fetched"] = hr.utc(time.time() - hr.REUSE_SECONDS - 5)
            path.write_text(json.dumps(record))

    def repository(self, config=None, files=None):
        repo = self.root / "repo"
        repo.mkdir(exist_ok=True)
        run(repo, "init", "-q", "-b", "main")
        if config is not None:
            (repo / hr.CONFIG).write_text(json.dumps(config))
        for path, content in (files or {}).items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(content)
        return str(repo.resolve())

    def tour(self):
        """The design's tour: House Rules, team-rules on main and rust-settings pinned."""
        base = {"version": 1, "checks": {
            "whitespace": {"run": ["git", "diff", "--check", "{base}", "{snapshot}"], "stages": ["pre-commit", "ci"],
                           "enforced": True,
                           "paths": ["**"], "fix": "remove the whitespace"},
            "spec-docs": {"run": ["spec", "{snapshot}"], "stages": ["pre-commit", "ci"], "enforced": True, "paths": ["**"],
                          "fix": "fix the specification"}}}
        house = self.source("house-rules", {hr.RULESET: dict(base, profiles={"rust": {}, "specs": {}}),
                                            "INDEX.md": "rules\n"})
        team = self.source("team-rules", {hr.RULESET: {
            "version": 1, "budgets": {"pre-commit": {"seconds": 20, "reason": "Our pre-commit includes a slower lint."}},
            "context": ["rules/team.md"]}, "rules/team.md": "# Team\n"})
        rust = self.source("rust-settings", {hr.RULESET: {"version": 1, "profiles": {"rust": {"checks": {
            "spec-docs": {"stages": ["pre-push", "ci"], "reason": "Spec checks run at pre-push in Rust services."},
            "cargo-deny": {"run": ["cargo", "deny", "check"], "stages": ["ci"], "paths": ["Cargo.lock"],
                           "fix": "update the dependency", "reason": "Licences and advisories."}}}}}})
        pin = run(self.root / "work" / "rust-settings", "rev-parse", "HEAD")
        config = {"version": 2, "sources": [{"name": "house-rules", "url": house},
                                            {"name": "team-rules", "url": team, "ref": "main"},
                                            {"name": "rust-settings", "url": rust, "ref": pin}],
                  "profiles": ["rust", "specs"], "checks": {}}
        return config, pin

