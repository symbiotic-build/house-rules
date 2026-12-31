#!/usr/bin/env python3
"""Flag PRs touching build scripts, proc-macros, workflows, Cargo overrides, skills, or MCP configs.

Reads either a Git diff range (`--repo <path> --base <ref> [--head <ref>]`) or a unified diff file/stdin.
Prints one JSON line per finding via findings.py. Exits 0 when no escalation rule matches (or with
`--warn-only`), 2 when escalation is required, and 1 on input or usage errors.
"""

import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import findings  # noqa: E402

CHECK = "supply_chain_escalation"
ESCALATION = "human_security_review"
MCP_FILENAMES = {
    ".mcp.json",
    "mcp.json",
    "mcp_config.json",
    "mcp-servers.json",
    "mcp-skills.lock",
    "hooks.json",
}
DIFF_HEADER = re.compile(r"^diff --git a/(.*?) b/(.*?)$")
HUNK_HEADER = re.compile(r"^@@[^@]*@@\s*(.*)$")
TOML_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*$")
PROC_MACRO_LINE = re.compile(r"^\s*proc[-_]macro\s*=\s*true\b")
CARGO_OVERRIDE_KEY = re.compile(r"(?:^|[{,\s])(?:git|path)\s*=")
DEPENDENCY_SECTION = re.compile(r"^(?:(?:workspace|dev|build)[-.])?dependencies(?:\.|$)|^target\..*\.dependencies(?:\.|$)|^patch(?:\.|$)|^replace$")


def _normalize_path(raw):
    path = raw.strip()
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path.replace("\\", "/")


def _is_workflow(path):
    return path.startswith(".github/workflows/")


def _is_build_rs(path):
    return PurePosixPath(path).name == "build.rs"


def _is_skill(path):
    return PurePosixPath(path).name == "SKILL.md"


def _is_mcp_config(path):
    return PurePosixPath(path).name in MCP_FILENAMES


def _is_cargo_toml(path):
    return PurePosixPath(path).name == "Cargo.toml"


def _is_dependency_section(section):
    if section is None:
        return False
    return bool(DEPENDENCY_SECTION.match(section.strip()))


def _emit(records, seen, rule, path, message, line=None):
    key = (rule, path)
    if key in seen:
        return
    seen.add(key)
    records.append(findings.finding(CHECK, rule, message, line=line, path=path, escalation=ESCALATION))


def _check_cargo_toml_content(path, text):
    """Return True if a Cargo.toml declares proc-macro = true."""
    return any(PROC_MACRO_LINE.match(line) for line in text.splitlines())


def _is_inside_proc_macro_crate(repo, rel_path, cache):
    """Walk upward from `rel_path` inside `repo` to see if its owning Cargo.toml sets proc-macro = true."""
    current = PurePosixPath(rel_path).parent
    while True:
        key = str(current)
        if key in cache:
            return cache[key]
        manifest = Path(repo) / current / "Cargo.toml"
        if manifest.is_file():
            try:
                is_pm = _check_cargo_toml_content(str(manifest), manifest.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                is_pm = False
            cache[key] = is_pm
            return is_pm
        if str(current) in (".", ""):
            cache[key] = False
            return False
        current = current.parent


def check_diff(diff_text, changed_paths=None, repo=None):
    """Inspect unified diff text (plus optional changed file list and repo root) for escalation triggers."""
    records = []
    seen = set()
    proc_macro_cache = {}

    paths = list(changed_paths or [])
    current_path = None
    current_section = None
    line_no = 0
    for raw_line in diff_text.splitlines():
        line_no += 1
        header = DIFF_HEADER.match(raw_line)
        if header:
            current_path = _normalize_path(header.group(2))
            if current_path != "/dev/null":
                paths.append(current_path)
            current_section = None
            continue
        if current_path is None or not _is_cargo_toml(current_path):
            continue
        if raw_line.startswith(("+++ ", "--- ", "@@ ")):
            if raw_line.startswith("@@ "):
                hunk = HUNK_HEADER.match(raw_line)
                tail_match = TOML_SECTION.match(hunk.group(1).strip()) if hunk else None
                current_section = tail_match.group(1).strip() if tail_match else None
            continue
        if raw_line.startswith(("+", "-", " ")):
            content = raw_line[1:]
            sec_match = TOML_SECTION.match(content)
            if sec_match:
                current_section = sec_match.group(1).strip()
                continue
            if raw_line.startswith("+"):
                stripped = content.split("#", 1)[0]
                if PROC_MACRO_LINE.match(stripped):
                    _emit(
                        records,
                        seen,
                        "proc_macro",
                        current_path,
                        f"{current_path} enables proc-macro = true; escalate for human/security review",
                        line=line_no,
                    )
                if _is_dependency_section(current_section) and CARGO_OVERRIDE_KEY.search(stripped):
                    _emit(
                        records,
                        seen,
                        "cargo_override",
                        current_path,
                        f"{current_path} adds a git/path override in [{current_section}]; escalate for human/security review",
                        line=line_no,
                    )

    for raw_path in dict.fromkeys(_normalize_path(p) for p in paths if p and p != "/dev/null"):
        if _is_build_rs(raw_path):
            _emit(
                records,
                seen,
                "build_script",
                raw_path,
                f"{raw_path} is a Rust build script (executes arbitrary code at compile time); escalate for human/security review",
            )
        elif _is_workflow(raw_path):
            _emit(
                records,
                seen,
                "workflow",
                raw_path,
                f"{raw_path} modifies a CI workflow; escalate for human/security review",
            )
        elif _is_skill(raw_path):
            _emit(
                records,
                seen,
                "skill_file",
                raw_path,
                f"{raw_path} modifies an agent SKILL.md; escalate for human/security review",
            )
        elif _is_mcp_config(raw_path):
            _emit(
                records,
                seen,
                "mcp_config",
                raw_path,
                f"{raw_path} modifies an MCP/hook configuration or lockfile; escalate for human/security review",
            )
        if repo is not None and _is_inside_proc_macro_crate(repo, raw_path, proc_macro_cache):
            _emit(
                records,
                seen,
                "proc_macro",
                raw_path,
                f"{raw_path} belongs to a proc-macro crate (executes at compile time); escalate for human/security review",
            )

    return records


def _git_diff(repo, base, head):
    names_proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-only", f"{base}...{head}"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    if names_proc.returncode != 0:
        raise RuntimeError(names_proc.stderr.strip() or "git diff --name-only failed")
    changed_paths = [line for line in names_proc.stdout.splitlines() if line.strip()]
    diff_proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "--unified=100000", f"{base}...{head}"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    if diff_proc.returncode != 0:
        raise RuntimeError(diff_proc.stderr.strip() or "git diff failed")
    return diff_proc.stdout, changed_paths


def main(argv=None):
    parser = findings.Parser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default="-", help="unified diff file, or - for stdin")
    parser.add_argument("--repo", help="Git repository path (uses --base/--head instead of reading stdin)")
    parser.add_argument("--base", default="origin/main", help="base ref for --repo diff")
    parser.add_argument("--head", default="HEAD", help="head ref for --repo diff")
    parser.add_argument("--warn-only", action="store_true", help="exit 0 even when escalation findings are emitted")
    args = parser.parse_args(argv)
    repo = None
    if args.repo:
        repo = Path(os.path.abspath(args.repo))
        try:
            diff_text, changed_paths = _git_diff(repo, args.base, args.head)
        except (OSError, RuntimeError) as error:
            print(f"supply_chain_escalation: {error}", file=sys.stderr)
            return findings.INPUT_ERROR
    else:
        diff_text = findings.read_text(args.path)
        changed_paths = None
    records = check_diff(diff_text, changed_paths=changed_paths, repo=repo)
    return findings.finish(records, failed=False if args.warn_only else bool(records))


if __name__ == "__main__":
    sys.exit(main())
