#!/usr/bin/env python3
"""Flag PRs touching build scripts, proc-macros, workflows, Cargo overrides, skills, or MCP/hook configs.

Self-contained CPython 3.9+ stdlib script staged with `skills/pr-ready`.
Reads either a Git diff range (`--repo <path> --base <ref> [--head <ref>]`) or a unified diff file/stdin.
Prints one `lower_snake_case` JSON line per finding (`check`, `rule`, `line`, `message`, `path`,
`escalation`). Exits 0 when no escalation rule matches (or with `--warn-only`), 2 when escalation
is required, and 1 on input or usage errors.
"""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None

PASS = 0
INPUT_ERROR = 1
FAIL = 2
CHECK = "supply_chain_escalation"
ESCALATION = "human_security_review"
MCP_FILENAMES = {
    ".mcp.json",
    "mcp.json",
    "mcp_config.json",
    "mcp-servers.json",
    "mcp-skills.lock",
    "beacon.lock",
    "hooks.json",
}
NATIVE_CONFIG_SUFFIXES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".codex/hooks.json",
    ".codex/config.toml",
    ".kimi-code/config.toml",
    ".gemini/config/mcp_config.json",
    ".gemini/antigravity/mcp_config.json",
)
DIFF_HEADER = re.compile(r"^diff --git a/(.*?) b/(.*?)$")
RENAME_LINE = re.compile(r"^rename (?:from|to) (.*)$")
HUNK_HEADER = re.compile(r"^@@[^@]*@@\s*(.*)$")
TOML_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*$")
PROC_MACRO_LINE = re.compile(r"^\s*proc[-_]macro\s*=\s*true\b")
CARGO_OVERRIDE_KEY = re.compile(r"(?:^|[{,\s])(?:git|path)\s*=")
CARGO_SOURCE_REF_KEY = re.compile(r"(?:^|[{,\s])(?:rev|branch|tag)\s*=")
DEPENDENCY_SECTION = re.compile(
    r"^(?:(?:workspace|dev|build)[-.])?dependencies(?:\.|$)|^target\..*\.dependencies(?:\.|$)|^patch(?:\.|$)|^replace$"
)
PATCH_SECTION = re.compile(r"^(?:patch(?:\.|$)|replace$)")


def _normalize_path(raw):
    path = raw.strip().strip('"')
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path.replace("\\", "/")


def _is_workflow(path):
    return path.startswith(".github/workflows/")


def _is_build_rs(path):
    return PurePosixPath(path).name == "build.rs"


def _is_skill(path):
    return PurePosixPath(path).name == "SKILL.md"


def _is_mcp_or_hook_config(path):
    name = PurePosixPath(path).name
    if name in MCP_FILENAMES:
        return True
    return any(path == suffix or path.endswith("/" + suffix) for suffix in NATIVE_CONFIG_SUFFIXES)


def _is_cargo_toml(path):
    return PurePosixPath(path).name == "Cargo.toml"


def _is_dependency_section(section):
    return bool(section and DEPENDENCY_SECTION.match(section.strip()))


def _emit(records, seen, rule, path, message, line=None):
    key = (rule, path)
    if key in seen:
        return
    seen.add(key)
    records.append({
        "check": CHECK,
        "rule": rule,
        "line": line,
        "message": message,
        "path": path,
        "escalation": ESCALATION,
    })


def _extract_cargo_overrides_fallback(text):
    """Fallback override extractor when `tomllib` is unavailable (Python 3.9/3.10)."""
    overrides = {}
    section = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        sec_match = TOML_SECTION.match(line)
        if sec_match:
            section = sec_match.group(1).strip()
            continue
        if not _is_dependency_section(section):
            continue
        if PATCH_SECTION.match(section) or CARGO_OVERRIDE_KEY.search(line):
            overrides.setdefault(section, []).append(line)
    return {k: sorted(v) for k, v in overrides.items()}


def _collect_dep_table_overrides(prefix, table, out):
    if not isinstance(table, dict):
        return
    is_patch = bool(PATCH_SECTION.match(prefix))
    for name, spec in table.items():
        if isinstance(spec, dict):
            if is_patch or "git" in spec or "path" in spec:
                out[f"{prefix}.{name}"] = json.dumps(spec, sort_keys=True)
            else:
                # Recurse? Only `target.<cfg>.dependencies` or `patch.<registry>` need nested keys; handled by caller.
                continue
        elif is_patch:
            out[f"{prefix}.{name}"] = json.dumps(spec, sort_keys=True)


def _extract_cargo_overrides(text):
    """Return a normalized dict of git/path/patch/replace dependency declarations in a Cargo.toml."""
    if not text:
        return {}
    if tomllib is None:
        return _extract_cargo_overrides_fallback(text)
    try:
        data = tomllib.loads(text)
    except ValueError:
        return _extract_cargo_overrides_fallback(text)
    out = {}
    for key in ("dependencies", "dev-dependencies", "build-dependencies", "replace"):
        _collect_dep_table_overrides(key, data.get(key), out)
    ws = data.get("workspace")
    if isinstance(ws, dict):
        _collect_dep_table_overrides("workspace.dependencies", ws.get("dependencies"), out)
    targets = data.get("target")
    if isinstance(targets, dict):
        for target_name, target_tbl in targets.items():
            if isinstance(target_tbl, dict):
                for key in ("dependencies", "dev-dependencies", "build-dependencies"):
                    _collect_dep_table_overrides(f"target.{target_name}.{key}", target_tbl.get(key), out)
    patches = data.get("patch")
    if isinstance(patches, dict):
        for registry, reg_tbl in patches.items():
            _collect_dep_table_overrides(f"patch.{registry}", reg_tbl, out)
    return dict(sorted(out.items()))


def _is_proc_macro_manifest(text):
    if not text:
        return False
    return any(PROC_MACRO_LINE.match(line.split("#", 1)[0]) for line in text.splitlines())


def _git_show(repo, rev, rel_path):
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:{rel_path}"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return proc.stdout if proc.returncode == 0 else None


def _is_inside_proc_macro_crate_at_rev(repo, rev, rel_path, cache):
    """Walk upward from `rel_path` in Git tree `rev` to check if its owning Cargo.toml sets proc-macro = true."""
    current = PurePosixPath(rel_path).parent
    while True:
        key = (rev, str(current))
        if key in cache:
            return cache[key]
        manifest_path = "Cargo.toml" if str(current) in (".", "") else f"{current.as_posix()}/Cargo.toml"
        text = _git_show(repo, rev, manifest_path)
        if text is not None:
            is_pm = _is_proc_macro_manifest(text)
            cache[key] = is_pm
            return is_pm
        if str(current) in (".", ""):
            cache[key] = False
            return False
        current = current.parent


def _scan_cargo_diff_lines(diff_text, records, seen):
    """Diff-only Cargo.toml scan covering additions, removals, and rev/branch/tag edits inside overrides."""
    current_path = None
    current_section = None
    section_has_override = {}
    section_events = {}
    line_no = 0
    for raw_line in diff_text.splitlines():
        line_no += 1
        header = DIFF_HEADER.match(raw_line)
        if header:
            current_path = _normalize_path(header.group(2))
            if current_path == "/dev/null":
                current_path = _normalize_path(header.group(1))
            current_section = None
            continue
        if current_path is None or not _is_cargo_toml(current_path):
            continue
        if raw_line.startswith(("+++ ", "--- ")):
            continue
        if raw_line.startswith("@@ "):
            hunk = HUNK_HEADER.match(raw_line)
            tail_match = TOML_SECTION.match(hunk.group(1).strip()) if hunk else None
            current_section = tail_match.group(1).strip() if tail_match else None
            continue
        if not raw_line.startswith(("+", "-", " ")):
            continue
        content = raw_line[1:]
        stripped = content.split("#", 1)[0]
        sec_match = TOML_SECTION.match(stripped)
        if sec_match:
            current_section = sec_match.group(1).strip()
            continue
        if raw_line.startswith(("+", "-")) and PROC_MACRO_LINE.match(stripped):
            _emit(
                records, seen, "proc_macro", current_path,
                f"{current_path} modifies proc-macro = true; escalate for human/security review",
                line=line_no,
            )
        if not _is_dependency_section(current_section):
            continue
        key = (current_path, current_section)
        if CARGO_OVERRIDE_KEY.search(stripped) or PATCH_SECTION.match(current_section):
            section_has_override[key] = True
            if raw_line.startswith(("+", "-")):
                _emit(
                    records, seen, "cargo_override", current_path,
                    f"{current_path} modifies a git/path override in [{current_section}]; escalate for human/security review",
                    line=line_no,
                )
        elif raw_line.startswith(("+", "-")) and CARGO_SOURCE_REF_KEY.search(stripped):
            section_events.setdefault(key, (line_no, stripped.strip()))

    for (path, section), (ev_line, _) in section_events.items():
        if section_has_override.get((path, section)):
            _emit(
                records, seen, "cargo_override", path,
                f"{path} modifies rev/branch/tag in override [{section}]; escalate for human/security review",
                line=ev_line,
            )


def check_diff(diff_text, changed_paths=None, repo=None, base_rev=None, head_rev=None):
    """Inspect unified diff text (plus optional changed paths and Git commits) for escalation triggers."""
    records = []
    seen = set()
    proc_macro_cache = {}

    paths = list(changed_paths or [])
    for raw_line in diff_text.splitlines():
        header = DIFF_HEADER.match(raw_line)
        if header:
            paths.append(header.group(1))
            paths.append(header.group(2))
            continue
        rename = RENAME_LINE.match(raw_line)
        if rename:
            paths.append(rename.group(1))

    if repo is not None and base_rev is not None and head_rev is not None:
        unique_paths = list(dict.fromkeys(_normalize_path(p) for p in paths if p and p != "/dev/null"))
        for rel_path in unique_paths:
            if not _is_cargo_toml(rel_path):
                continue
            base_text = _git_show(repo, base_rev, rel_path)
            head_text = _git_show(repo, head_rev, rel_path)
            if _is_proc_macro_manifest(base_text) or _is_proc_macro_manifest(head_text):
                _emit(
                    records, seen, "proc_macro", rel_path,
                    f"{rel_path} belongs to or modifies a proc-macro crate; escalate for human/security review",
                )
            if _extract_cargo_overrides(base_text) != _extract_cargo_overrides(head_text):
                _emit(
                    records, seen, "cargo_override", rel_path,
                    f"{rel_path} modifies git/path/patch/replace dependency overrides; escalate for human/security review",
                )
    else:
        _scan_cargo_diff_lines(diff_text, records, seen)
        unique_paths = list(dict.fromkeys(_normalize_path(p) for p in paths if p and p != "/dev/null"))

    for raw_path in unique_paths:
        if _is_build_rs(raw_path):
            _emit(
                records, seen, "build_script", raw_path,
                f"{raw_path} is a Rust build script (executes arbitrary code at compile time); escalate for human/security review",
            )
        elif _is_workflow(raw_path):
            _emit(
                records, seen, "workflow", raw_path,
                f"{raw_path} modifies a CI workflow; escalate for human/security review",
            )
        elif _is_skill(raw_path):
            _emit(
                records, seen, "skill_file", raw_path,
                f"{raw_path} modifies an agent SKILL.md; escalate for human/security review",
            )
        elif _is_mcp_or_hook_config(raw_path):
            _emit(
                records, seen, "mcp_config", raw_path,
                f"{raw_path} modifies an MCP/hook configuration or lockfile; escalate for human/security review",
            )
        if repo is not None and base_rev is not None and head_rev is not None:
            for rev in (base_rev, head_rev):
                if _is_inside_proc_macro_crate_at_rev(repo, rev, raw_path, proc_macro_cache):
                    _emit(
                        records, seen, "proc_macro", raw_path,
                        f"{raw_path} belongs to a proc-macro crate (executes at compile time); escalate for human/security review",
                    )
                    break

    return records


def _git_output(repo, *args):
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def _git_diff(repo, base, head):
    head_rev = _git_output(repo, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    base_rev = _git_output(repo, "merge-base", base, head_rev).strip()
    names_raw = _git_output(repo, "diff", "--name-only", "-z", "--no-renames", f"{base_rev}..{head_rev}")
    changed_paths = [entry for entry in names_raw.split("\0") if entry]
    diff_text = _git_output(repo, "diff", "--no-renames", "--unified=100000", f"{base_rev}..{head_rev}")
    return diff_text, changed_paths, base_rev, head_rev


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default="-", help="unified diff file, or - for stdin")
    parser.add_argument("--repo", help="Git repository path (uses --base/--head instead of reading stdin)")
    parser.add_argument("--base", default="origin/main", help="base ref for --repo diff")
    parser.add_argument("--head", default="HEAD", help="head ref for --repo diff")
    parser.add_argument("--warn-only", action="store_true", help="exit 0 even when escalation findings are emitted")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return INPUT_ERROR if exc.code else PASS
    repo = base_rev = head_rev = None
    if args.repo:
        repo = Path(os.path.abspath(args.repo))
        try:
            diff_text, changed_paths, base_rev, head_rev = _git_diff(repo, args.base, args.head)
        except (OSError, RuntimeError) as error:
            print(f"{CHECK}: {error}", file=sys.stderr)
            return INPUT_ERROR
    else:
        try:
            diff_text = sys.stdin.read() if args.path == "-" else Path(args.path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"cannot read {args.path}: {error}", file=sys.stderr)
            return INPUT_ERROR
        changed_paths = None
    records = check_diff(diff_text, changed_paths=changed_paths, repo=repo, base_rev=base_rev, head_rev=head_rev)
    for record in records:
        print(json.dumps(record, ensure_ascii=False))
    return FAIL if (records and not args.warn_only) else PASS


if __name__ == "__main__":
    sys.exit(main())
