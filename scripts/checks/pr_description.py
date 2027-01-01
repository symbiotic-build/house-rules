#!/usr/bin/env python3
"""Deterministic readability check for pull request descriptions.

Checks that a PR body opens with a plain-English explanation of what changes
for the user or caller and why, before technical details, file paths, or type
signatures. Exit codes: 0 = pass, 2 = failed check, 1 = CLI/IO error.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

TEMPLATE = """\
Expected plain-English PR opening:

<One plain-English paragraph (>= 15 words): what broke or what this adds for
the user or caller, why it matters, and what changes — no raw type signatures,
file paths, or unexplained acronyms.>

## Problem on main
- <what went wrong, in plain words>

## Changes
- <what changed, in plain words>

## Technical details
<optional exact file paths, types, functions, and implementation notes>
"""

_TRACKING_LINE_RE = re.compile(
    r"^\s*(?:(?:refs?|closes?|fixes?|part\s+of|related\s+to)\s+#\d+[\s,.;:]*|"
    r"goal\s*:\s*.*)\s*$",
    re.IGNORECASE,
)
_TITLE_LINE_RE = re.compile(r"^\s*title\s*:\s*.+$", re.IGNORECASE)
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_PROBLEM_HEADING_RE = re.compile(r"^##\s+(?:problem\b|what\s+broke\b)", re.IGNORECASE)
_CHANGES_HEADING_RE = re.compile(r"^##\s+(?:changes\b|what\s+changed\b)", re.IGNORECASE)
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")

_GENERIC_TYPE_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*<[^>\n]+>")
_NESTED_PATH_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*\b")
_REPO_FILE_RE = re.compile(
    r"(?:^|[\s`('\"])(?:crates|adapters|src|scripts|docs|tests|apps|packages|skills|prompts)/"
    r"[A-Za-z0-9_./-]+\.(?:rs|py|ts|tsx|js|mjs|md|toml|ya?ml|json|sh|sql)\b"
)
_CODE_SPAN_RE = re.compile(r"`[^`\n]+`")
_WORD_RE = re.compile(r"[A-Za-z0-9_:#./<>-]+")

_INTERNAL_ACRONYMS = (
    "SCC",
    "UDS",
    "KEX",
    "IPC",
    "WAL",
    "BLD",
    "R1",
    "R2",
    "R3",
    "R4",
    "R5",
    "R6",
    "T3-A",
    "T3-B",
    "T3-C",
    "T3-D",
    "V11",
    "V12",
    "V13",
    "V14",
)
_ACRONYM_RES = {
    ac: re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(ac)}(?![A-Za-z0-9_-])")
    for ac in _INTERNAL_ACRONYMS
}
_PAREN_DEF_RE = re.compile(r"\([^()\n]{2,}\)")


def _strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def _extract_opening(lines: list[str]) -> tuple[list[str], bool]:
    """Return non-empty lines before the first '##' heading after tracking lines."""
    opening: list[str] = []
    started = False
    for raw in lines:
        if _HEADING_RE.match(raw):
            break
        stripped = raw.strip()
        if not stripped:
            if started:
                opening.append("")
            continue
        if not started and (_TRACKING_LINE_RE.match(stripped) or _TITLE_LINE_RE.match(stripped)):
            continue
        started = True
        opening.append(raw)
    while opening and not opening[-1].strip():
        opening.pop()
    return opening, bool(opening)


def _first_prose_paragraph(opening: list[str]) -> str:
    paras: list[list[str]] = []
    cur: list[str] = []
    for line in opening:
        if not line.strip():
            if cur:
                paras.append(cur)
                cur = []
            continue
        cur.append(line.strip())
    if cur:
        paras.append(cur)
    for para in paras:
        if any(_BULLET_RE.match(l) for l in para):
            continue
        joined = " ".join(para)
        if joined:
            return joined
    return ""


def _identifier_density(paragraph: str) -> tuple[float, int, int]:
    """Compute fraction of tokens that are code spans, snake_case, or '::' paths."""
    # Remove markdown link URLs so URLs don't inflate identifier counts.
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", paragraph)
    code_words = 0
    for span in _CODE_SPAN_RE.findall(cleaned):
        code_words += max(1, len(span.strip("`").split()))
    outside = _CODE_SPAN_RE.sub(" ", cleaned)
    raw_tokens = [t for t in _WORD_RE.findall(outside) if not re.fullmatch(r"#\d+|\d+(?:\.\d+)?%?", t)]
    ident_outside = sum(
        1
        for tok in raw_tokens
        if ("_" in tok and re.search(r"[a-z]", tok))
        or "::" in tok
    )
    total = len(raw_tokens) + code_words
    if total == 0:
        return 0.0, 0, 0
    flagged = code_words + ident_outside
    return flagged / total, flagged, total


def _defined_acronyms_in(paragraph: str) -> set[str]:
    """Treat an acronym as defined if it appears in 'full phrase (AC)' or 'AC (full phrase)'."""
    defined: set[str] = set()
    for ac in _INTERNAL_ACRONYMS:
        pat = re.escape(ac)
        if re.search(rf"\(\s*{pat}\s*\)", paragraph):
            defined.add(ac)
        elif re.search(rf"(?<![A-Za-z0-9_-]){pat}\s*\([^()\n]{{4,}}\)", paragraph):
            defined.add(ac)
    return defined


def check_pr_description(body: str) -> list[tuple[str, str]]:
    """Return list of (rule, message) failures. Empty list means pass."""
    errors: list[tuple[str, str]] = []
    cleaned = _strip_html_comments(body).replace("\r\n", "\n")
    lines = cleaned.splitlines()

    opening, has_opening = _extract_opening(lines)
    prose = _first_prose_paragraph(opening) if has_opening else ""

    # Rule 1: plain_opening
    if not prose:
        errors.append((
            "plain_opening",
            "Missing a plain-English opening paragraph before the first '##' heading (bullets and 'Refs #N' lines do not count).",
        ))
    else:
        word_count = len(re.findall(r"[A-Za-z0-9]+", re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", prose)))
        if word_count < 15:
            errors.append((
                "plain_opening",
                f"Opening paragraph is too short ({word_count} words; need at least 15 words explaining what changes and why).",
            ))

    # Rule 2: required_sections
    has_problem = any(_PROBLEM_HEADING_RE.match(l) for l in lines)
    has_changes = any(_CHANGES_HEADING_RE.match(l) for l in lines)
    if not has_problem:
        errors.append((
            "required_sections",
            "Missing '## Problem on <base>' or '## What broke' section heading.",
        ))
    if not has_changes:
        errors.append((
            "required_sections",
            "Missing '## Changes' or '## What changed' section heading.",
        ))

    if prose:
        # Rule 3: no_jargon_soup_opening
        gen = _GENERIC_TYPE_RE.search(prose)
        if gen:
            errors.append((
                "no_jargon_soup_opening",
                f"Opening paragraph contains raw generic type signature `{gen.group(0)}`; move type signatures to '## Technical details'.",
            ))
        mod = _NESTED_PATH_RE.search(prose)
        if mod:
            errors.append((
                "no_jargon_soup_opening",
                f"Opening paragraph contains nested module path `{mod.group(0)}`; move module paths to '## Technical details'.",
            ))
        fp = _REPO_FILE_RE.search(prose)
        if fp:
            errors.append((
                "no_jargon_soup_opening",
                f"Opening paragraph contains raw repository file path `{fp.group(0).strip()}`; explain in plain words first and put paths below.",
            ))
        density, flagged, total = _identifier_density(prose)
        if total >= 8 and density > 0.30:
            errors.append((
                "no_jargon_soup_opening",
                f"Opening paragraph is too identifier-heavy ({flagged}/{total} = {density:.0%} code/snake_case/module tokens; limit 30%).",
            ))

        # Rule 4: no_unexplained_acronyms_opening
        defined = _defined_acronyms_in(prose)
        for ac, regex in _ACRONYM_RES.items():
            if regex.search(prose) and ac not in defined:
                errors.append((
                    "no_unexplained_acronyms_opening",
                    f"Opening paragraph uses unexplained acronym/label `{ac}`; spell it out or define it in parentheses.",
                ))

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group()
    src.add_argument("path", nargs="?", help="Path to a Markdown file containing the PR body.")
    src.add_argument("--stdin", action="store_true", help="Read PR body from stdin.")
    src.add_argument("--text", help="PR body text passed directly.")
    args = parser.parse_args(argv)

    try:
        if args.text is not None:
            body = args.text
        elif args.stdin or args.path is None:
            body = sys.stdin.read()
        else:
            body = Path(args.path).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"pr_description: cannot read input: {exc}", file=sys.stderr)
        return 1

    errors = check_pr_description(body)
    if not errors:
        return 0

    print("pr_description: refused PR description — plain-English opening required:", file=sys.stderr)
    for rule, msg in errors:
        print(f"  - [{rule}] {msg}", file=sys.stderr)
    print("\n" + TEMPLATE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
