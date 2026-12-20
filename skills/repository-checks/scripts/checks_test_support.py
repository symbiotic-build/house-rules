"""Behavior of the repository checks runner at its command boundary, over temporary Git repositories.

The cases follow the Acceptance chapter of docs/design/194-repository-checks.md. Every House Rules
revision the runner reads comes from a synthetic local clone that each test configuration names by a file:// URL
in its sources, so no case needs a network.
"""
import ast
import contextlib
import fcntl
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import time
import unittest
import unittest.mock
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("checks.py")
ROOT = SCRIPT.parents[3]
SPEC = ROOT / "skills/spec-writing"
FIXTURE = SPEC / "scripts/fixtures/minimal/docs"
RUNNER = "skills/repository-checks/scripts/checks.py"
OFFLINE = "file:///nonexistent/house-rules"  # an unreachable source stands for a denied network
NO_SPEC = {"spec-docs": {"enabled": False, "reason": "No specifications in this fixture."}}
TIME = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
TOUR_FIX = ("apply the remedy for each code in the spec checker's diagnostic table, "
            "run spec_docs.py generate, stage the result")
DURATION = r"\d+\.\d s"
VERSION = r"      version: (?:\S+@[0-9a-f]{12} ?)+"
# The start of a resolver failure for the House Rules layer that a repository's configuration names at main.
NEED = "house-rules: house-rules branch main, which this repository requires, cannot be downloaded from "


def base_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "HOUSE_RULES_", "XDG_"))}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test",
               GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_NAME="Test",
               GIT_COMMITTER_EMAIL="test@example.invalid")
    return env


def git(cwd, *args, env=None):
    proc = subprocess.run(["git", *args], cwd=str(cwd), env=env or base_env(), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise AssertionError(f"git {' '.join(args)}: {proc.stderr}")
    return proc.stdout.strip()


def spec_environment_reason():
    """Return why the spec-docs cases cannot run under this interpreter, or None when they can."""
    runtime = json.loads((SPEC / "scripts/runtime.json").read_text())
    bounds = [int(v) for v in re.findall(r"\d+", runtime["requires_python"])]
    supported = (bounds[0], bounds[1]) <= sys.version_info[:2] < (bounds[2], bounds[3])
    pins = re.findall(r"^([a-zA-Z0-9_-]+)==(\S+)", (SPEC / "scripts/requirements.lock").read_text(), re.M)
    try:
        installed = all(importlib.metadata.version(name) == version for name, version in pins)
    except importlib.metadata.PackageNotFoundError:
        installed = False
    if supported and installed and sys.prefix != sys.base_prefix:
        return None
    return ("spec-docs cases need the spec checker's environment as the test interpreter; "
            "run the tests with .tmp/spec-docs-env/bin/python")


def python39():
    for candidate in (shutil.which("python3.9"), "/usr/bin/python3"):
        if candidate and os.path.exists(candidate):
            proc = subprocess.run([candidate, "-c", "import sys; print(sys.version_info[:2] == (3, 9))"],
                                  capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if proc.stdout.strip() == "True":
                return candidate
    return None


class HouseRules:
    """A synthetic House Rules clone holding the runner under test and the spec checker."""

    def __init__(self, folder):
        self.path = folder / "house-rules"
        shutil.copytree(str(SPEC), str(self.path / "skills/spec-writing"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        # The layer file and the context files it names, which `house-rules exec` reads, and the command itself,
        # which a CI job runs from its clone of House Rules.
        for name in ["ruleset.json", "scripts/house_rules.py", *json.loads((ROOT / "ruleset.json").read_text())["context"]]:
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(ROOT / name), str(self.path / name))
        (self.path / RUNNER).parent.mkdir(parents=True)
        shutil.copyfile(str(SCRIPT), str(self.path / RUNNER))
        git(self.path, "init", "-q", "-b", "main")
        self.main = self.commit("House Rules fixture")
        self.url = "file://" + str(self.path)

    def commit(self, message):
        git(self.path, "add", ".")
        git(self.path, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.path, "rev-parse", "HEAD")

    def variant(self, message, files):
        """Commit a revision with `files` (path: new text) changed on its own branch; main stays; return it."""
        git(self.path, "checkout", "-q", "--detach")
        for name, content in files.items():
            (self.path / name).write_text(content)
        revision = self.commit(message)
        git(self.path, "branch", "variant-" + revision[:12])
        git(self.path, "checkout", "-q", "main")
        return revision

    def ruleset_variant(self, message, first_checks):
        """A variant whose ruleset.json defines `first_checks` before its own checks."""
        ruleset = json.loads((self.path / "ruleset.json").read_text())
        ruleset["checks"] = dict(first_checks, **ruleset["checks"])
        return self.variant(message, {"ruleset.json": json.dumps(ruleset, indent=2) + "\n"})


class Repo:
    def __init__(self, folder, house_rules, cache, name="repo", object_format=None):
        self.path = folder / name
        self.path.mkdir()
        self.main = house_rules.main
        self.url, self.ref = house_rules.url, "main"  # the House Rules source the next configure() names
        self.config = None
        # A configuration folder that does not exist: no global configuration or link of this machine applies.
        self.env = dict(base_env(), HOUSE_RULES_CACHE=str(cache), XDG_CONFIG_HOME=str(folder / "no-config"))
        git(self.path, "init", "-q", "-b", "main", *([f"--object-format={object_format}"] if object_format else []))
        self.root = git(self.path, "rev-parse", "--show-toplevel")

    def git(self, *args):
        return git(self.path, *args, env=self.env)

    def write(self, name, content):
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def stage(self, *names):
        self.git("add", "--", *names)

    def commit(self, message="change"):
        self.git("commit", "-q", "--no-verify", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def configure(self, checks=None, budgets=None, profiles=None):
        config = {"version": 2, "sources": [{"name": "house-rules", "url": self.url, "ref": self.ref}],
                  "checks": checks or {}}
        if budgets:
            config["budgets"] = budgets
        if profiles:
            config["profiles"] = profiles
        self.write_config(config)

    def write_config(self, config):
        self.config = config
        self.write("house-rules.json", json.dumps(config, indent=2) + "\n")
        self.stage("house-rules.json")

    def reconfigure(self, url=None, ref=None):
        """Stage the last configuration again with another House Rules URL or ref."""
        self.url, self.ref = url or self.url, ref or self.ref
        self.write_config(dict(self.config, sources=[{"name": "house-rules", "url": self.url, "ref": self.ref}]))

    def header(self, line, origin="index", revision=None, source=None, ref=None, url=None):
        """The patterns of a snapshot's text header: `line`, then the resolver's configuration and layer lines.

        `source` None is a branch answer: fetched, or reused within the resolver's reuse window.
        """
        revision, ref, url = revision or self.main, ref or self.ref, url or self.url
        layer = re.escape(f"house-rules: layer house-rules {url} ref {ref}") + {
            None: re.escape(f" -> {revision} (") + r"(?:reused, )?fetched " + TIME + r"\)",
            "offline": re.escape(f" -> {revision} (offline, fetched ") + TIME + r"\)",
            "pinned": re.escape(" (pinned)"),
            "override": re.escape(f" -> {revision} (override HOUSE_RULES_REVISION)")}[source]
        return [re.escape(line),
                re.escape(f"house-rules: repository {self.root}, configuration house-rules.json ({origin})"), layer]

    def spec(self, rejected=None, symbols=None, naming=None):
        """The spec checker's minimal fixture, with optional rejected form, entity symbols and naming rule."""
        shutil.copytree(str(FIXTURE), str(self.path / "docs"), dirs_exist_ok=True)
        path = self.path / "docs/ENTITIES.json"
        index = json.loads(path.read_text())
        entity = index["entities"]["example.batcher"]
        if rejected:
            entity["rejected_forms"] = [{"text": rejected, "replacement": "batcher", "reason": "One term."}]
        if symbols:
            entity["symbols"] = symbols
        if naming:
            index["naming_rules"] = [naming]
        path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n")
        self.stage("docs")

    def sentence(self, text):
        """Add one sentence after the batcher's definition in the fixture specification."""
        path = self.path / "docs/example.md"
        definition = "A batcher prevents overfilling by accepting items only while its batch has room.\n\n"
        content = path.read_text()
        start = content.index(definition, content.index('<a id="batcher">'))
        path.write_text(content[:start + len(definition)] + text + "\n\n" + content[start + len(definition):])

    def run(self, *args, script=SCRIPT, python=None, env=None, cwd=None, input=None):
        return subprocess.run([python or sys.executable, "-B", str(script), *args], cwd=str(cwd or self.path),
                              env=env or self.env, capture_output=True, text=True,
                              input=input, stdin=None if input is not None else subprocess.DEVNULL)

    def report(self, *args, **kwargs):
        proc = self.run(*args, "--json", **kwargs)
        try:
            return proc, json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"no JSON report (exit {proc.returncode}): {proc.stdout}{proc.stderr}")

    def snapshot(self, *args, **kwargs):
        """Run a stage that checks one snapshot; return the process and that snapshot's report entry."""
        proc, report = self.report(*args, **kwargs)
        (entry,) = report["snapshots"]
        if report["result"] != entry["result"]:
            raise AssertionError(f"run result {report['result']} differs from its one snapshot's: {report}")
        return proc, entry

    def checked(self, *args, **kwargs):
        """Like `snapshot` of a configuration with one layer, and also return that House Rules layer from the
        snapshot's resolution record."""
        proc, entry = self.snapshot(*args, **kwargs)
        (layer,) = entry["resolution"]["layers"]
        return proc, entry, layer

    def hook(self):
        path = self.path / ".git/hooks/pre-commit"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(str(SCRIPT))} "
                        "run --stage pre-commit\n")
        path.chmod(0o755)

    def state(self):
        """Everything a run must leave unchanged: staged entries, references, stash and working tree."""
        files = {p.relative_to(self.path).as_posix(): p.read_bytes() for p in self.path.rglob("*")
                 if p.is_file() and ".git" not in p.relative_to(self.path).parts}
        return (self.git("ls-files", "--stage"), self.git("for-each-ref"),
                self.git("stash", "list"), files)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_hex(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def source_folder(cache, url):
    """The cache folder of a source: sources/<SHA-256 of its URL as written>."""
    return Path(cache, "sources", sha256_hex(url))


def branch_record(cache, url, ref="main"):
    """The cache's record of the commit last resolved for one source and branch."""
    return source_folder(cache, url) / "branches" / (sha256_hex(ref) + ".json")


def resolved(repo, env=None):
    """The resolution record `house-rules resolve` builds for `repo`'s working tree configuration."""
    proc = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/house_rules.py"), "resolve", "--json"],
                          cwd=str(repo.path), env=env or repo.env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise AssertionError(f"house-rules resolve: {proc.stderr}")
    return json.loads(proc.stdout)


def age_answer(cache, url, ref="main"):
    """Make a branch's recorded answer older than the resolver's 60 s reuse window, so the next run asks the remote;
    return the answer's time."""
    path = branch_record(cache, url, ref)
    old = "2000-01-01T00:00:00Z"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), fetched=old)))
    return old


def statuses(report):
    return {c["id"]: c["status"] for c in report["checks"]}


def check(run, stages, paths=("**",), **extra):
    entry = dict(run=list(run), stages=list(stages), paths=list(paths), fix="Fix the synthetic finding.",
                 reason="A synthetic repository check.")
    entry.update(extra)
    return entry


class RunnerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, str(cls.folder))
        cls.house_rules = HouseRules(cls.folder)
        cls.cache = cls.folder / "cache"

    def setUp(self):
        self.repo = Repo(Path(tempfile.mkdtemp(dir=str(self.folder))), self.house_rules, self.cache)

    def seed_environment(self):
        """Give the cache the spec checker's environment from this interpreter's prepared one."""
        reason = spec_environment_reason()
        if reason:
            self.skipTest(reason)
        self.assertEqual(self.repo.run("run", "--stage", "ci", "--index", "--only", "whitespace").returncode, 0)
        match = re.search(r"environment not built at (.+?) \(run:", self.repo.run("status").stdout)
        if match:
            Path(match[1]).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(sys.prefix, match[1])

    def assertLines(self, text, patterns):
        """Match each line; a budget warning depends on the machine's load, and its own test covers it."""
        lines = [line for line in text.rstrip("\n").split("\n") if not line.startswith("warning: budget: ")]
        self.assertEqual(len(lines), len(patterns), text)
        for line, pattern in zip(lines, patterns):
            self.assertRegex(line, r"\A" + pattern + r"\Z")

    def racing_git(self, command, action):
        """Return a PATH whose git runs `action`, a shell line, once before its first `git ... <command> ...`.

        It stands in for another process that acts while the runner works; `$REAL` is the real Git.
        """
        folder = Path(tempfile.mkdtemp(dir=str(self.repo.path.parent)))
        marker = shlex.quote(str(folder / "acted"))
        (folder / "git").write_text(f"#!/bin/sh\nREAL={shlex.quote(shutil.which('git'))}\n"
                                    f'case " $* " in *" {command} "*) if [ ! -e {marker} ]; then\n'
                                    f"  : > {marker}\n  {action}\nfi;; esac\n" 'exec "$REAL" "$@"\n')
        (folder / "git").chmod(0o755)
        return f"{folder}{os.pathsep}{os.environ['PATH']}"

    def assertPreparationFailure(self, proc, *parts):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual(len(proc.stderr.splitlines()), 1, proc.stderr)
        for part in parts:
            self.assertIn(part, proc.stderr)





ACTIONS = ("create", "update", "unchanged", "refused")
WORKFLOW = ".github/workflows/repository-checks.yml"
ZERO = "0" * 40
BEGIN, END = "# house-rules:repository-checks:begin\n", "# house-rules:repository-checks:end\n"
COMMAND_INSTALL = "python3 <House Rules checkout>/scripts/house_rules.py install"
CHECKS_INSTALL = f"house-rules exec {RUNNER} install"
NOT_INSTALLED = ("repository checks: house-rules.command names no executable file; run: " + COMMAND_INSTALL
                 + ", then " + CHECKS_INSTALL + "\n")
PUSHED_TOO = {"whitespace": {"stages": ["pre-commit", "pre-push", "ci"], "reason": "Pushes are checked too."}}
# The house-rules command on PATH: the real scripts/house_rules.py of this checkout.
COMMAND = """#!/bin/sh
exec {python} -I {script} "$@"
"""


def items(output):
    """The install's item lines as (action, label, detail lines)."""
    result = []
    for line in output.splitlines():
        action = line.split(" ", 1)[0]
        if action in ACTIONS and line[10:11] == " ":
            result.append((action, line[11:], []))
        elif line.startswith(" " * 11) and result:
            result[-1][2].append(line[11:])
    return result


def next_command(output, step):
    """The command of the install's `next: <step>: <command>` line."""
    (line,) = [line for line in output.splitlines() if line.startswith(f"next: {step}: ")]
    return shlex.split(line[len(f"next: {step}: "):])


def text_statuses(output):
    """Check statuses from a text report, as the hook prints it."""
    labels = {"PASS": "pass", "FAIL": "fail", "ERROR": "error", "SKIP": "skipped"}
    return {m[2]: labels[m[1]] for m in re.finditer(r"^(PASS|FAIL|ERROR|SKIP) +(\S+)", output, re.M)}


def headers(output):
    """The report header lines of each checked snapshot."""
    return [line for line in output.splitlines() if line.startswith("repository checks: ") and " on " in line]


def layer_lines(output):
    """The resolver's layer lines of each checked snapshot."""
    return [line for line in output.splitlines() if line.startswith("house-rules: layer ")]


