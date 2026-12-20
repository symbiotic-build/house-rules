#!/usr/bin/env python3
"""Local integration tests: no network, GitHub writes or model calls."""
import argparse
import contextlib
from collections import Counter
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest import mock

SCRIPT = Path(__file__).with_name("prepare.py")
SPEC = importlib.util.spec_from_file_location("prepare", SCRIPT)
prepare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prepare)


class PrepareFixture:
    """Shared setup and assertions for independent test classes."""

    seed_directory = None

    @classmethod
    def setUpClass(cls):
        if PrepareFixture.seed_directory is not None:
            cls.seed = Path(PrepareFixture.seed_directory.name)
            return
        temporary = tempfile.TemporaryDirectory()
        PrepareFixture.seed_directory = temporary
        cls.seed = Path(temporary.name)
        helper = cls()
        with mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test Author", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test Author", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }):
            origin = cls.seed / "origin"
            origin.mkdir()
            helper.git(origin, "init", "-b", "trunk")
            helper.write(origin, "src/core.py", "def action():\n    return 1\n")
            helper.commit(origin, "Initial")
            repo = cls.seed / "checkout"
            helper.git(cls.seed, "clone", str(origin), str(repo))
            helper.git(repo, "checkout", "-b", "feature")
            source = cls.seed / "panel-source"
            source.mkdir()
            helper.git(source, "init", "-b", "main")
            for folder in ("prompts", "rules"):
                shutil.copytree(SCRIPT.parents[3] / folder, source / folder)
            for name in ("prompt.py", "prepare.py", "review-panel.lenses"):
                destination = source / "skills/pr-ready/scripts" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(SCRIPT.with_name(name), destination)
            helper.commit(source, "Panel source")

    def setUp(self):
        scratch = SCRIPT.parents[3] / ".tmp"
        scratch.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Ignore host Git aliases, hooks, signing and credentials; fetches use local remotes.
        self.env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test Author", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test Author", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_TERMINAL_PROMPT": "0",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.binaries = self.root / "bin"
        self.binaries.mkdir()
        self.fixtures = self.root / "gh.json"
        self.fixtures.write_text("{}")
        self.gh_log = self.root / "gh.log"
        stub = self.binaries / "gh"
        stub.write_text("#!" + sys.executable + "\n" + r"""import json, os, pathlib, sys
args = sys.argv[1:]
assert args[:2] == ['pr', 'view'] or args[:3] == ['api', '--method', 'GET'], args
with open(os.environ['GH_TEST_LOG'], 'a') as log:
    log.write(json.dumps(args) + '\n')
fixtures = json.loads(pathlib.Path(os.environ['GH_TEST_FIXTURES']).read_text())
key = ' '.join(args)
if key not in fixtures:
    print('Unexpected gh request: ' + key, file=sys.stderr)
    sys.exit(2)
value = fixtures[key]
if isinstance(value, dict) and '_error' in value:
    print(value['_error'], file=sys.stderr)
    sys.exit(1)
print(json.dumps(value))
""")
        stub.chmod(0o755)
        stub_bytes = stub.read_bytes()
        stub_code = compile(stub_bytes.decode(), str(stub), "exec")
        run = subprocess.run
        def fixture_run(command, **options):
            environment = options.get("env", os.environ)
            if (command[0] != "gh" or not stub.exists() or stub.read_bytes() != stub_bytes
                    or shutil.which("gh", path=environment.get("PATH")) != str(stub)):
                return run(command, **options)
            # Run the very same synthetic CLI program in-process. Keep the
            # real subprocess for the CLI/EOF contract and modified stubs.
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch.object(sys, "argv", list(command)), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    exec(stub_code, {})
                    status = 0
                except SystemExit as exit_status:
                    status = exit_status.code
            return subprocess.CompletedProcess(command, status, stdout.getvalue(), stderr.getvalue())
        fixture_process = mock.patch.object(subprocess, "run", side_effect=fixture_run)
        fixture_process.start()
        self.addCleanup(fixture_process.stop)
        patch = mock.patch.dict(os.environ, {
            "PATH": str(self.binaries) + os.pathsep + os.environ["PATH"],
            "GH_TEST_FIXTURES": str(self.fixtures), "GH_TEST_LOG": str(self.gh_log),
        })
        patch.start()
        self.addCleanup(patch.stop)
        self.origin = self.root / "origin"
        self.repo = self.root / "checkout"
        for name in ("origin", "checkout"):
            shutil.copytree(self.seed / name, self.root / name)
        config = self.repo / ".git/config"
        config.write_text(config.read_text().replace(str(self.seed / "origin"), str(self.origin)))

    def run_quick(self, env_extra=None):
        env = dict(os.environ, REVIEW_PANEL_CONF=str(self.root / "none.conf"), **(env_extra or {}))
        prompt = self.root / "prompt.txt"
        prompt.write_text("review\n")
        return subprocess.run(["bash", str(SCRIPT.with_name("quick-review.sh")), "quick",
                               str(self.repo), str(prompt)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()

    def write(self, repo, name, content):
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def commit(self, repo, subject):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-m", subject)

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = prepare.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def review(self, **kwargs):
        args = dict(pr=None, issue=[], spec=None, tests=None, test_prefix="PT", lens="generalist-a",
                    summary=None, format=None, cli="codex")
        args.update(kwargs)
        return prepare.review(self.repo, argparse.Namespace(**args), "origin/trunk", "origin")

    def github(self, pr=None, issues=(), pr_comments=(), review_comments=(), reviews=(), issue_comments=None):
        self.git(self.repo, "remote", "set-url", "origin", "https://github.com/example/project.git")
        data = {}
        pr_value = pr or {"_error": "no pull requests found for branch feature"}
        for arg in ("", "1 "):
            data[f"pr view {arg}--json url,title,body"] = pr_value
        def comments(endpoint, values):
            data[f"api --method GET --paginate --slurp repos/{endpoint}?per_page=100"] = values
        if pr:
            comments("example/project/issues/1/comments", [list(pr_comments)])
            comments("example/project/pulls/1/comments", [list(review_comments)])
            comments("example/project/pulls/1/reviews", [list(reviews)])
        for issue in issues:
            location = issue["html_url"].removeprefix("https://github.com/")
            data[f"api --method GET repos/{location}"] = issue
            comments(location + "/comments", (issue_comments or {}).get(issue["number"], [[]]))
        self.fixtures.write_text(json.dumps(data))

    def pr(self, body):
        return {"url": "https://github.com/example/project/pull/1", "title": "Change title", "body": body}

    def issue(self, number, body="Issue requirement", owner_repo="example/project"):
        return {"number": number, "title": f"Requirement {number}", "body": body,
                "html_url": f"https://github.com/{owner_repo}/issues/{number}", "labels": [{"name": "acceptance"}]}

    def comment(self, number, association="MEMBER", login="maintainer", user_type="User", body=None):
        return {"html_url": f"https://github.com/example/project/issues/2#issuecomment-{number}",
                "author_association": association, "user": {"login": login, "type": user_type},
                "created_at": f"2026-01-{number:02d}T00:00:00Z", "body": body or f"Comment body {number}"}

    def panel_source(self):
        """Commit the running compiler and synthetic panel inputs in a local clone."""
        source = self.root / "panel-source"
        if source.exists():
            return
        shutil.copytree(self.seed / "panel-source", source)
        env = mock.patch.dict(os.environ, {
            "REVIEW_HOUSE_RULES_REPO": str(source),
            "REVIEW_HOUSE_RULES_REV": self.git(source, "rev-parse", "HEAD"),
        })
        env.start()
        self.addCleanup(env.stop)

    def panel_fixture(self, summary_exists=True):
        self.panel_source()
        for cli in ("codex", "grok", "kimi"):
            stub = self.binaries / cli
            stub.write_text("#!/bin/sh\necho 'unexpected reviewer execution' >&2\nexit 99\n")
            stub.chmod(0o755)
        conf = self.root / "panel.conf"
        conf.write_text("a = codex test-model - high\nb = grok test-model - high\n")
        summary = self.root / "task.txt"
        if summary_exists:
            summary.write_text("Review locally")
        output = self.root / "output"
        env = dict(os.environ, REVIEW_PANEL_CONF=str(conf), REVIEW_PANEL_OUT=str(output))
        return summary, output, env

    def add_review_change(self):
        self.write(self.repo, "src/core.py", "def action():\n    return 2\n")
        self.write(self.repo, "tests/test_core.py", "assert True\n")
        self.write(self.repo, "docs/design.md", "# Design\n## 1 Scope\nOutside content\n## 2 Behavior\nRequired behavior\n### 2.1 Detail\nNested detail\n```python\n# Not a heading\n```\n## 20 Other\nUnselected section\n## Acceptance\n| ID | Requirement |\n| --- | --- |\n| AT1-case | Included row |\n| AT2 | Excluded row |\n")
        self.write(self.repo, "Cargo.lock", "LOCK_ONLY_MARKER\n")
        self.write(self.repo, "odd name.py", "pass\n")
        self.commit(self.repo, "Implement behavior")





















