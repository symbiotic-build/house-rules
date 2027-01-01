#!/usr/bin/env python3
"""Deterministic readability check for GitHub PRs, issues, titles, and comments.

Checks plain-English openings before file paths, type signatures, or unexplained
acronyms. Exit codes: 0 = pass, 2 = failed check, 1 = CLI/IO error.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

try:
    from findings import Parser as _ArgParser
except ImportError:
    class _ArgParser(argparse.ArgumentParser):
        def error(self, message: str):
            self.print_usage(sys.stderr)
            print(f"{self.prog}: {message}", file=sys.stderr)
            raise SystemExit(1)

TEMPLATE = """\
Expected plain-English opening excerpt (>= 15 words for PRs, >= 12 for issues):

<One plain-English paragraph explaining what broke or changed and why.>

## Problem on main          (required for PRs, before Changes)
- <what went wrong, in plain words>

## Changes                  (required for PRs, after Problem)
- <what changed, in plain words>
"""
TITLE_TEMPLATE = "Expected plain-English title: type(scope): <plain behavior change>\n"

_TRACKING_RE = re.compile(r"^\s*(?:(?:refs?|closes?|fixes?|part\s+of|related\s+to)\s+#\d+[\s,.;:]*|goal\s*:\s*.*|title\s*:\s*.+)\s*$", re.I)
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_PROBLEM_RE = re.compile(r"^##\s+(?:problem\s+on\s+\S+|what\s+broke)\s*$", re.I)
_CHANGES_RE = re.compile(r"^##\s+(?:changes|what\s+changed)\s*$", re.I)
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
_SLASH_CMD_RE = re.compile(r"^/[A-Za-z][A-Za-z0-9_-]*(?:\s+.*)?$")
_GENERIC_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*<[^>\n]+>")
_NESTED_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*\b")
_REPO_FILE_RE = re.compile(r"(?:^|[\s`('\"])(?:crates|adapters|src|scripts|docs|tests|apps|packages|skills|prompts)/[A-Za-z0-9_./-]+\.(?:rs|py|ts|tsx|js|mjs|md|toml|ya?ml|json|sh|sql)\b")
_CODE_SPAN_RE = re.compile(r"`[^`\n]+`")
_WORD_RE = re.compile(r"[A-Za-z0-9_:#./<>-]+")
_ACRONYMS = ("SCC", "UDS", "KEX", "IPC", "WAL", "BLD", "R1", "R2", "R3", "R4", "R5", "R6", "T3-A", "T3-B", "T3-C", "T3-D", "V11", "V12", "V13", "V14")
_ACRONYM_RES = {a: re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(a)}(?![A-Za-z0-9_-])") for a in _ACRONYMS}


def _blank_fences(lines: list[str]) -> tuple[list[str], list[bool]]:
    out, mask, ch, n = [], [], None, 0
    for raw in lines:
        m = _FENCE_RE.match(raw)
        if ch is None:
            if m:
                ch, n = m.group(1)[0], len(m.group(1))
                out.append(""); mask.append(True); continue
            out.append(raw); mask.append(False)
        else:
            out.append(""); mask.append(True)
            if m and m.group(1)[0] == ch and len(m.group(1)) >= n and raw.strip() == m.group(1):
                ch, n = None, 0
    return out, mask


def _first_block(lines: list[str], mask: list[bool]) -> tuple[list[str], bool, bool]:
    started = saw_fence = False
    block: list[str] = []
    for raw, fenced in zip(lines, mask):
        if fenced:
            if not started:
                saw_fence = True; continue
            break
        if _HEADING_RE.match(raw):
            break
        s = raw.strip()
        if not s:
            if started:
                break
            continue
        if not started and _TRACKING_RE.match(s):
            continue
        started = True
        block.append(s)
    return block, bool(block) and any(_BULLET_RE.match(x) for x in block), saw_fence


def _word_count(text: str) -> int:
    plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).replace("`", "")
    return sum(1 for tok in plain.split() if re.search(r"[A-Za-z0-9]", tok))


def _defined_acronyms(text: str) -> set[str]:
    return {
        a for a in _ACRONYMS
        if re.search(rf"\(\s*{re.escape(a)}\s*\)|(?<![A-Za-z0-9_-]){re.escape(a)}\s*\([^()\n]{{4,}}\)", text)
    }


def _check_jargon(prose: str, limit: float, label: str) -> list[tuple[str, str]]:
    errs: list[tuple[str, str]] = []
    for pat, msg in (
        (_GENERIC_RE, "contains raw generic type signature"),
        (_NESTED_RE, "contains nested module path"),
        (_REPO_FILE_RE, "contains raw repository file path"),
    ):
        if m := pat.search(prose):
            errs.append(("no_jargon_soup_opening", f"{label} {msg} `{m.group(0).strip()}`; move it below."))
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", prose)
    code_words = sum(max(1, len(s.strip("`").split())) for s in _CODE_SPAN_RE.findall(cleaned))
    tokens = [t for t in _WORD_RE.findall(_CODE_SPAN_RE.sub(" ", cleaned)) if not re.fullmatch(r"#\d+|\d+(?:\.\d+)?%?", t)]
    flagged = code_words + sum(1 for t in tokens if ("_" in t and re.search(r"[a-z]", t)) or "::" in t)
    total = len(tokens) + code_words
    if total >= 8 and flagged / total > limit:
        errs.append(("no_jargon_soup_opening", f"{label} is too identifier-heavy ({flagged}/{total} = {flagged/total:.0%}; limit {limit:.0%})."))
    defined = _defined_acronyms(prose)
    errs.extend(
        ("no_unexplained_acronyms_opening", f"{label} uses unexplained acronym/label `{a}`; spell it out or define it.")
        for a, rx in _ACRONYM_RES.items() if rx.search(prose) and a not in defined
    )
    return errs


def check_title(title: str) -> list[tuple[str, str]]:
    s = title.strip()
    if not s:
        return []
    errs = [
        ("title_jargon", f"Title contains `{m.group(0)}`; describe the behavior in plain words.")
        for pat in (_GENERIC_RE, _NESTED_RE) if (m := pat.search(s))
    ]
    defined = _defined_acronyms(s)
    errs.extend(
        ("title_unexplained_acronym", f"Title uses unexplained acronym/label `{a}`; spell it out.")
        for a, rx in _ACRONYM_RES.items() if rx.search(s) and a not in defined
    )
    return errs


def check_github_text(body: str, mode: str = "pr", title: str | None = None) -> list[tuple[str, str]]:
    errs = check_title(title) if mode in ("pr", "issue") and title else []
    cleaned = re.sub(r"<!--.*?-->", "", body, flags=re.S).replace("\r\n", "\n")
    non_empty = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    if mode == "comment" and (not non_empty or all(_SLASH_CMD_RE.match(ln) for ln in non_empty) or _word_count(cleaned) <= 8):
        return errs
    lines, mask = _blank_fences(cleaned.splitlines())
    block, is_bullet, saw_fence = _first_block(lines, mask)
    label = {"pr": "Opening paragraph", "issue": "Issue opening", "comment": "Comment opening"}[mode]
    if saw_fence and not (mode == "comment" and block):
        errs.append(("plain_opening", f"{label} starts with a fenced code block instead of plain prose."))
    elif is_bullet:
        errs.append(("plain_opening", f"{label} starts with a bullet list instead of a plain-English paragraph."))
    prose = " ".join(block) if block else (" ".join(non_empty[:6]) if mode == "comment" else "")
    if mode in ("pr", "issue") and not is_bullet and not saw_fence:
        need = 15 if mode == "pr" else 12
        if not prose:
            errs.append(("plain_opening", f"Missing a plain-English {label.lower()} before the first '##' heading."))
        elif (wc := _word_count(prose)) < need:
            errs.append(("plain_opening", f"{label} is too short ({wc} words; need at least {need})."))
    if prose and (mode == "comment" or (not is_bullet and not saw_fence)):
        errs.extend(_check_jargon(prose, 0.35 if mode == "comment" else 0.30, label))
    if mode == "pr":
        pi = next((i for i, l in enumerate(lines) if _PROBLEM_RE.match(l)), None)
        ci = next((i for i, l in enumerate(lines) if _CHANGES_RE.match(l)), None)
        if pi is None:
            errs.append(("required_sections", "Missing exact '## Problem on <branch>' or '## What broke' heading outside code fences."))
        if ci is None:
            errs.append(("required_sections", "Missing exact '## Changes' or '## What changed' heading outside code fences."))
        if pi is not None and ci is not None and pi > ci:
            errs.append(("required_sections", "'## Problem on <branch>' (or '## What broke') must appear before '## Changes' (or '## What changed')."))
    return errs


def check_pr_description(body: str) -> list[tuple[str, str]]:
    return check_github_text(body, mode="pr")


def main(argv: list[str] | None = None) -> int:
    p = _ArgParser(description=__doc__)
    p.add_argument("--mode", choices=("pr", "issue", "comment"), default="pr")
    p.add_argument("--title")
    p.add_argument("--title-only", action="store_true")
    src = p.add_mutually_exclusive_group()
    src.add_argument("path", nargs="?")
    src.add_argument("--stdin", action="store_true")
    src.add_argument("--text")
    args = p.parse_args(argv)
    if args.title_only:
        errs = check_title(args.title or "")
        if not errs:
            return 0
        print("pr_description: refused title:\n" + "".join(f"  - [{r}] {m}\n" for r, m in errs) + "\n" + TITLE_TEMPLATE, file=sys.stderr)
        return 2
    try:
        body = args.text if args.text is not None else (sys.stdin.read() if (args.stdin or args.path is None) else Path(args.path).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"pr_description: cannot read input: {exc}", file=sys.stderr)
        return 1
    errs = check_github_text(body, mode=args.mode, title=args.title)
    if not errs:
        return 0
    print(f"pr_description: refused {args.mode} — plain-English opening required:", file=sys.stderr)
    for r, m in errs:
        print(f"  - [{r}] {m}", file=sys.stderr)
    if any(r.startswith("title_") for r, _ in errs):
        print("\n" + TITLE_TEMPLATE, file=sys.stderr)
    if any(not r.startswith("title_") for r, _ in errs):
        print("\n" + TEMPLATE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
