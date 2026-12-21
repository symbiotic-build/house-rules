#!/usr/bin/env python3
"""Verify markdown link integrity, prompt isolation, and an acyclic skill dependency graph."""

from __future__ import annotations

import argparse
from collections import defaultdict
import os
from pathlib import Path
import re
import subprocess
import sys

SKIP_DIRS = frozenset({
    ".git",
    ".tmp",
    ".debug-session",
    "__pycache__",
    "node_modules",
    "custom",
})
ACTIVE_ROOT_PREFIXES = ("rules/", "skills/", "prompts/", "plugins/")
SHELL_LANGS = frozenset({"", "sh", "bash", "zsh", "shell", "console"})
FENCE_RE = re.compile(r"^\s*(?:>\s*)*(```+|~~~+)\s*([A-Za-z0-9_-]*)")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
ANCHOR_RE = re.compile(r'<a\s+(?:id|name)=["\']([^"\']+)["\']', re.IGNORECASE)
LINK_RE = re.compile(r"!?\[([^\]]*)\]\(([^)]+)\)")
INLINE_CODE_RE = re.compile(r"(?<!`)(`+)(?!`).+?\1(?!`)")
PATH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])((?:\.\./|\./|~/house-rules/)?(?:rules|skills|prompts|scripts|plugins)/[A-Za-z0-9_./#-]+)"
)
SCRIPT_CALL_RE = re.compile(r"(?:\.\./)?(?:skills/)?[a-z0-9-]+/scripts/[^\s`'\")]+")
PROMPT_INCLUDE_RE = re.compile(r"^@rule house-rules:(.*)$")


def github_slug(heading_text: str) -> str:
    """Convert a Markdown heading to GitHub's anchor slug."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", heading_text)
    text = re.sub(r"[`*_]", "", text).strip().lower()
    out: list[str] = []
    for ch in text:
        if ch.isalnum() or ch in ("-", "_"):
            out.append(ch)
        elif ch == " ":
            out.append("-")
    return "".join(out)


def iter_lines_with_fence_state(text: str):
    """Yield (1-based line number, line, in_fence, fence_lang) respecting blockquoted fences."""
    in_fence = False
    fence_char = ""
    fence_lang = ""
    for lineno, line in enumerate(text.splitlines(), 1):
        match = FENCE_RE.match(line)
        if match:
            ch = match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_char = ch
                fence_lang = match.group(2).lower()
            elif ch == fence_char:
                in_fence = False
                fence_lang = ""
            continue
        yield lineno, line, in_fence, fence_lang


def iter_non_fenced_lines(text: str):
    """Yield (1-based line number, line) skipping fenced blocks, including blockquoted fences."""
    for lineno, line, in_fence, _ in iter_lines_with_fence_state(text):
        if not in_fence:
            yield lineno, line


def collect_markdown_files(root: Path) -> list[str]:
    """Return sorted tracked Markdown paths when root is a Git checkout, else walk root cleanly."""
    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), "ls-files", "-z", "--", "*.md"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return sorted(
                item for item in proc.stdout.decode("utf-8", "replace").split("\0") if item
            )
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        current = Path(dirpath)
        for name in sorted(filenames):
            if name.endswith(".md"):
                files.append((current / name).relative_to(root).as_posix())
    return sorted(files)


def collect_anchors(root: Path, files: list[str]) -> dict[str, set[str]]:
    """Collect heading slugs and explicit HTML id/name anchors for each Markdown file."""
    anchors: dict[str, set[str]] = {}
    for rel in files:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        seen: dict[str, int] = defaultdict(int)
        aset: set[str] = set()
        for _, line in iter_non_fenced_lines(text):
            for am in ANCHOR_RE.finditer(line):
                aset.add(am.group(1).lower())
            hm = HEADING_RE.match(line)
            if hm:
                slug = github_slug(hm.group(1))
                if slug:
                    count = seen[slug]
                    seen[slug] += 1
                    aset.add(slug if count == 0 else f"{slug}-{count}")
        anchors[rel] = aset
    return anchors


def is_active_doc(rel: str) -> bool:
    """Return True for active contract files (rules, skills, prompts, plugins, and root Markdown)."""
    return "/" not in rel or rel.startswith(ACTIVE_ROOT_PREFIXES)


def resolve_repo_target(root: Path, source_file: Path, raw_target: str) -> tuple[Path | None, str]:
    """Resolve a Markdown link target path relative to source_file, returning (resolved, fragment)."""
    target_path, _, fragment = raw_target.partition("#")
    resolved = source_file if not target_path else (source_file.parent / target_path).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        return None, fragment
    return resolved, fragment


def tarjan_cycles(nodes: list[str], adj: dict[str, set[str]]) -> list[list[str]]:
    """Return all strongly connected components of size > 1 or self-loops in sorted deterministic order."""
    index = 0
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(adj.get(node, ())):
            if nxt not in indices:
                strongconnect(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], indices[nxt])
        if low[node] == indices[node]:
            comp: list[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                comp.append(member)
                if member == node:
                    break
            if len(comp) > 1 or node in adj.get(node, ()):
                cycles.append(sorted(comp))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return sorted(cycles)


def check_path_tokens(root: Path, rel: str, path: Path, lineno: int, snippet: str, errors: list[str]) -> None:
    """Validate repository path operands inside inline code spans or shell command blocks."""
    for pm in PATH_TOKEN_RE.finditer(snippet):
        raw_bp = pm.group(1).rstrip(".,:;)")
        if raw_bp.startswith("~/house-rules/"):
            errors.append(f"{rel}:{lineno}: private home path `{raw_bp}`; use `<house-rules>/...`")
            continue
        tp = raw_bp.partition("#")[0]
        if any(ch in tp for ch in ("*", "<", ">", "{", "}")) or tp.endswith("/"):
            continue
        rel_candidate = (path.parent / tp).resolve()
        root_candidate = (root / tp).resolve()
        if not rel_candidate.exists() and not root_candidate.exists():
            errors.append(f"{rel}:{lineno}: missing path in backticks `{raw_bp}`")


def check_prompt_include(root: Path, rel: str, lineno: int, raw_inc: str, errors: list[str]) -> None:
    """Validate unindented @rule house-rules:<path> with the same rules as prompt.py."""
    if not raw_inc or "\x00" in raw_inc or "#" in raw_inc or raw_inc.startswith("/") or ".." in Path(raw_inc).parts:
        errors.append(f"{rel}:{lineno}: invalid @rule target `house-rules:{raw_inc}`")
        return
    resolved = (root / raw_inc).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        errors.append(f"{rel}:{lineno}: @rule target escapes repository root `{raw_inc}`")
        return
    if not resolved.is_file():
        errors.append(f"{rel}:{lineno}: broken @rule target `house-rules:{raw_inc}`")


def check_repo(root: Path) -> tuple[list[str], dict[str, object]]:
    """Validate links, prompt isolation, and skill DAG acyclicity under root."""
    root = root.resolve()
    md_files = collect_markdown_files(root)
    anchors = collect_anchors(root, md_files)
    skill_names = sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md"))
    skill_name_pat = (
        re.compile(r"\b(" + "|".join(re.escape(name) for name in skill_names) + r")\b")
        if skill_names
        else None
    )

    errors: list[str] = []
    skill_adj: dict[str, set[str]] = defaultdict(set)
    link_count = 0

    for rel in md_files:
        path = root / rel
        text = path.read_text(encoding="utf-8", errors="replace")
        active = is_active_doc(rel)
        src_skill = rel.split("/")[1] if rel.startswith("skills/") and len(rel.split("/")) >= 3 else None

        for lineno, line, in_fence, fence_lang in iter_lines_with_fence_state(text):
            if in_fence:
                if active and fence_lang in SHELL_LANGS:
                    stripped = line.lstrip(" >")
                    if not stripped.startswith("#"):
                        check_path_tokens(root, rel, path, lineno, stripped, errors)
                continue

            # 1. @rule directives match prompt.py grammar exactly (unindented lines, whole-file targets)
            inc = PROMPT_INCLUDE_RE.fullmatch(line.removesuffix("\r"))
            if inc:
                check_prompt_include(root, rel, lineno, inc.group(1), errors)

            # 2. Markdown links outside inline code spans
            line_no_code = INLINE_CODE_RE.sub("", line)
            for lm in LINK_RE.finditer(line_no_code):
                raw_target = lm.group(2).strip().split()[0]
                if raw_target.startswith("<") and raw_target.endswith(">"):
                    raw_target = raw_target[1:-1]
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw_target) or raw_target.startswith("//"):
                    continue
                link_count += 1
                resolved, fragment = resolve_repo_target(root, path, raw_target)
                if resolved is None:
                    errors.append(f"{rel}:{lineno}: link escapes repository root `{raw_target}`")
                    continue
                if not resolved.exists():
                    errors.append(f"{rel}:{lineno}: broken link target `{raw_target}`")
                    continue
                target_rel = resolved.relative_to(root).as_posix()
                if fragment and resolved.is_file() and target_rel in anchors:
                    if fragment.lower() not in anchors[target_rel]:
                        errors.append(f"{rel}:{lineno}: broken anchor `#{fragment}` in `{target_rel}`")
                if rel.startswith("prompts/") and target_rel.startswith("skills/"):
                    errors.append(f"{rel}:{lineno}: prompt must not link into skills (`{raw_target}`)")
                if src_skill and target_rel.startswith("skills/"):
                    dst_parts = target_rel.split("/")
                    if len(dst_parts) >= 3 and dst_parts[1] != src_skill:
                        if not (len(dst_parts) >= 4 and dst_parts[2] == "scripts"):
                            skill_adj[src_skill].add(dst_parts[1])

            # 3. Repo-relative paths in inline code spans / commands in active contract files
            if active:
                for cm in INLINE_CODE_RE.finditer(line):
                    check_path_tokens(root, rel, path, lineno, cm.group(0), errors)

            # 4. Bare / backticked skill references inside skills/ (excluding anchors and helper scripts)
            if src_skill and skill_name_pat is not None:
                scrubbed = SCRIPT_CALL_RE.sub("", re.sub(r"#[A-Za-z0-9_.-]+", "", line))
                for sm in skill_name_pat.finditer(scrubbed):
                    dst_skill = sm.group(1)
                    if dst_skill != src_skill:
                        skill_adj[src_skill].add(dst_skill)

    cycles = tarjan_cycles(skill_names, skill_adj)
    for comp in cycles:
        errors.append(f"skill dependency cycle detected: {' <-> '.join(comp)}")

    edge_count = sum(len(dsts) for dsts in skill_adj.values())
    stats = {
        "files": len(md_files),
        "links": link_count,
        "skills": len(skill_names),
        "edges": edge_count,
        "cycles": len(cycles),
    }
    return errors, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    errors, stats = check_repo(args.repo)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        print(
            f"skill-graph: FAIL ({len(errors)} error(s), {stats['skills']} skills, "
            f"{stats['edges']} edges, {stats['cycles']} cycles)",
            file=sys.stderr,
        )
        return 1
    print(
        f"skill-graph: OK ({stats['files']} markdown files, {stats['links']} relative links, "
        f"{stats['skills']} skills, {stats['edges']} skill edges, 0 cycles)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
