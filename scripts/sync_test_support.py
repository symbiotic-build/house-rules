#!/usr/bin/env python3
"""Synthetic homes and local Git remotes; no network or installed-home writes."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/sync.py"
SPEC = importlib.util.spec_from_file_location("sync", SCRIPT)
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)
context = sync.session_context



# The always-load rule files the fixture index lists (the real index lists the same seven).
RULES = ("core", "outcome", "delivery", "writing", "git", "priority-labels", "session-writing")
# Python 3.9 and 3.10 cannot read Kimi's config.toml: sync.py reports that, and only the test of that report runs.
NEEDS_TOML = unittest.skipIf(sync.tomllib is None, "Python 3.11 or later reads Kimi's config.toml")

class SyncFixture:
    """Shared setup and assertions for independent test classes."""

    seed_directory = None

    @classmethod
    def setUpClass(cls):
        if SyncFixture.seed_directory is not None:
            cls.seed = Path(SyncFixture.seed_directory.name)
            return
        temporary = tempfile.TemporaryDirectory()
        SyncFixture.seed_directory = temporary
        cls.seed = Path(temporary.name)
        helper = cls()
        helper.base = cls.seed
        with mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test Author", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test Author", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }):
            helper.build_fixture()

    def build_fixture(self):
        self.origin = self.base / "origin"
        self.origin.mkdir()
        self.git(self.origin, "init", "-b", "main")
        self.write(self.origin / ".gitignore", "custom/\n")
        shutil.copyfile(REPO / "INSTALL-AGENTS.md", self.origin / "INSTALL-AGENTS.md")
        self.write(self.origin / "skills/sample/SKILL.md", "# Sample\n")
        self.write(self.origin / "skills/operator-writing/SKILL.md", "# Operator writing\n")
        (self.origin / "scripts").mkdir()
        shutil.copyfile(REPO / "scripts/session_context.py", self.origin / "scripts/session_context.py")
        (self.origin / "scripts/checks").mkdir()
        checks = [f"scripts/checks/{name}" for name in ("build_hook.py", "build_command.py", "findings.py")]
        for path in checks:  # the build-command hook and the modules it imports
            shutil.copyfile(REPO / path, self.origin / path)
        self.write(self.origin / "INDEX.md", "# Index\n\n## Always load\n\n" + "".join(
            f"- [{name}](rules/{name}.md)\n" for name in RULES) + "\n## Load when needed\n")
        self.write(self.origin / "ruleset.json", json.dumps({"version": 1, "context": [
            *(f"rules/{name}.md" for name in RULES), "skills/operator-writing/SKILL.md"]}))
        for name in RULES:
            self.write(self.origin / f"rules/{name}.md", f"# {name} rules\n")
        self.commit(self.origin, [".gitignore", "INSTALL-AGENTS.md", "INDEX.md", "ruleset.json", "skills/sample/SKILL.md",
                                  "skills/operator-writing/SKILL.md", "scripts/session_context.py", *checks,
                                  *(f"rules/{name}.md" for name in RULES)])
        self.root = self.base / "House Rules checkout"
        self.git(self.base, "clone", str(self.origin), str(self.root))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="house-rules-sync-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test Author", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test Author", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_TERMINAL_PROMPT": "0",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        for variable in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "KIMI_CODE_HOME"):
            os.environ.pop(variable, None)
        self.origin = self.base / "origin"
        self.root = self.base / "House Rules checkout"
        for name in ("origin", "House Rules checkout"):
            shutil.copytree(self.seed / name, self.base / name)
        config = self.root / ".git/config"
        config.write_text(config.read_text().replace(str(self.seed / "origin"), str(self.origin)))
        self.home = self.base / "user"
        self.home.mkdir()
        self.claude = self.home / ".claude"
        self.codex = self.home / ".codex"
        self.kimi = self.home / ".kimi-code"
        self.claude.mkdir()
        self.kimi.mkdir()
        self.write(self.codex / "config.toml", "# fixture\n")
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)
        if sync.tomllib is None:
            hook_files = mock.patch.dict(sync.KIMI_HOOK_FILES)
            hook_files.start()
            self.addCleanup(hook_files.stop)
            del sync.KIMI_HOOK_FILES["KIMI_CODE_HOME"]

    def git(self, root, *args):
        return subprocess.run(["git", "-C", str(root), *args], stdin=subprocess.DEVNULL, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, root, paths):
        self.git(root, "add", "--", *paths)
        self.git(root, "commit", "-m", "Fixture change")

    def invoke(self, *extra, root=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync.main(["--root", str(root or self.root), *extra])
        return code, out.getvalue(), err.getvalue()

    def receipt(self, data):
        self.write(self.root / "custom/installations/fixture.json", json.dumps(data))

    def link(self, path, target):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target, target_is_directory=True)

    def assert_conflicts(self, entries):
        code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        for entry in entries:
            self.assertIn(str(entry), out)
            self.assertTrue(sync.present(entry))

    def changed_during_fetch(self, mutation):
        self.write(self.origin / "remote", "fixture")
        self.commit(self.origin, ["remote"])
        real_git = sync.git

        def git(root, *args):
            result = real_git(root, *args)
            if "fetch" in args:
                if mutation == "dirty":
                    self.write(self.root / "dirty", "fixture")
                elif mutation == "branch":
                    self.git(self.root, "checkout", "-b", "other")
                else:
                    self.git(self.root, "commit", "--allow-empty", "-m", "Concurrent edit")
            return result

        with mock.patch.object(sync, "git", side_effect=git) as calls:
            code, out, err = self.invoke()
        self.assertEqual(code, 1, out + err)
        self.assertIn("changed during update", out)
        self.assertFalse(any(call.args[1] in ("pull", "merge") for call in calls.call_args_list))

    def install_fixture(self):
        for key, home in sync.homes(self.root, self.home):
            instruction = sync.instruction_file(key, home)
            self.write(instruction, sync.template(self.root) + "\n")
        for folder in (self.claude / "skills", self.home / ".agents/skills"):
            for name in ("sample", "operator-writing"):
                path = folder / name
                if not path.is_symlink():
                    self.link(path, self.root / "skills" / name)
        for path, product in ((self.claude / "settings.json", "claude"), (self.codex / "hooks.json", "codex")):
            self.register_hook(path, product)
        self.register_kimi_hook()

    def register_kimi_hook(self, root=None):
        """Kimi's config.toml as INSTALL-AGENTS.md §3 describes it, beside unrelated settings and hooks."""
        self.write(self.kimi / "config.toml", 'default_model = "fixture"\n\n[[hooks]]\nevent = "Stop"\n'
                   'command = "/bin/echo unrelated"\n\n' + context.kimi_toml(sys.executable, root or self.root))

    def register_hook(self, path, product, python=sys.executable, root=None, extra=()):
        """Write the hook file INSTALL-AGENTS.md §3 describes, beside unrelated hooks."""
        entry = context.hooks(product, python, root or self.root)
        build = context.build_hook(product, python, root or self.root)
        other = {"matcher": "*", "hooks": [{"type": "command", "command": "/bin/echo unrelated"}]}
        self.write(path, json.dumps({"model": "fixture", "hooks": {
            "SessionStart": [other, entry, *extra], "Stop": [other], "PreToolUse": [build]}}, indent=2))


