#!/usr/bin/env python3
"""Deterministic readability check for GitHub PRs, issues, titles, and comments.

Checks plain-English openings before file paths, type signatures, or unexplained
acronyms. Exit codes: 0 = pass, 2 = failed check, 1 = CLI/IO error.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import findings  # noqa: E402
import markdown_text  # noqa: E402

TEMPLATE = """\
Expected plain-English opening excerpt (>= 15 words for PRs, >= 12 for issues):

<One plain-English paragraph explaining what broke or changed and why.>

## Problem on main          (required for PRs, before Changes)
- <what went wrong, in plain words>

## Changes                  (required for PRs, after Problem)
- <what changed, in plain words>
"""
TITLE_TEMPLATES = {
    "pr": "Expected plain-English PR title: type(scope): <plain behavior change>\n",
    "issue": "Expected plain-English issue title: <area>: <observable wrong behavior>\n",
}

_TRACKING_RE = re.compile(r"^\s*(?:(?:refs?|closes?|fixes?|part\s+of|related\s+to)\s+#\d+[\s,.;:]*|goal\s*:\s*.*|title\s*:\s*.+)\s*$", re.I)
_PROBLEM_RE = re.compile(r"^problem\s+on\s+\S+$", re.I)
_CHANGES_RE = re.compile(r"^changes$", re.I)
_SLASH_CMD_RE = re.compile(r"^/[A-Za-z][A-Za-z0-9_-]*(?:\s+.*)?$")
_GENERIC_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*<[^>\n]+>")
_NESTED_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*::[A-Za-z_][A-Za-z0-9_]*\b")
_REPO_FILE_RE = re.compile(r"(?:^|[\s`('\"])(?:crates|adapters|src|scripts|docs|tests|apps|packages|skills|prompts)/[A-Za-z0-9_./-]+\.(?:rs|py|ts|tsx|js|mjs|md|toml|ya?ml|json|sh|sql)\b")
_CODE_SPAN_RE = re.compile(r"`[^`\n]+`")
_WORD_RE = re.compile(r"[A-Za-z0-9_:#./<>-]+")
_ACRONYMS = ("SCC", "UDS", "KEX", "IPC", "WAL", "BLD", "R1", "R2", "R3", "R4", "R5", "R6", "T3-A", "T3-B", "T3-C", "T3-D", "V11", "V12", "V13", "V14")
_ACRONYM_RES = {a: re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(a)}(?![A-Za-z0-9_-])") for a in _ACRONYMS}


def _first_block(md_lines: list[markdown_text.Line]) -> tuple[list[str], str | None]:
    """Return (prose_lines, reject_kind) where reject_kind is 'fence', 'heading', 'list', or None."""
    block: list[str] = []
    for ln in md_lines:
        s = ln.text.strip()
        if ln.code:
            if not block:
                if s.startswith("<!--"):
                    continue
                if ln.fence is not None:
                    return [], "fence"
                continue
            break
        if not s:
            if block:
                break
            continue
        if not block and _TRACKING_RE.match(s):
            continue
        if not block and markdown_text.heading(ln) is not None:
            return [], "heading"
        if not block and markdown_text.LIST_ITEM.match(ln.text) is not None:
            return [], "list"
        if markdown_text.heading(ln) is not None or markdown_text.LIST_ITEM.match(ln.text) is not None:
            break
        block.append(s)
    return block, None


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
        ("title_jargon", f"Title contains `{m.group(0).strip()}`; describe the behavior in plain words.")
        for pat in (_GENERIC_RE, _NESTED_RE, _REPO_FILE_RE) if (m := pat.search(s))
    ]
    defined = _defined_acronyms(s)
    errs.extend(
        ("title_unexplained_acronym", f"Title uses unexplained acronym/label `{a}`; spell it out.")
        for a, rx in _ACRONYM_RES.items() if rx.search(s) and a not in defined
    )
    return errs


def check_github_text(body: str, mode: str = "pr", title: str | None = None) -> list[tuple[str, str]]:
    errs = check_title(title) if mode in ("pr", "issue") and title else []
    md_lines = markdown_text.read_lines(body.replace("\r\n", "\n"))
    visible = [ln.text.strip() for ln in md_lines if not ln.code and ln.text.strip()]
    has_fence = any(ln.fence is not None for ln in md_lines)
    non_comment_text = " ".join(ln.text.strip() for ln in md_lines if ln.text.strip() and not (ln.code and ln.fence is None))
    if mode == "comment" and (not non_comment_text or (not has_fence and (all(_SLASH_CMD_RE.match(s) for s in visible) or _word_count(non_comment_text) <= 8))):
        return errs
    block, bad_kind = _first_block(md_lines)
    label = {"pr": "Opening paragraph", "issue": "Issue opening", "comment": "Comment opening"}[mode]
    prose = " ".join(block)
    if bad_kind:
        errs.append(("plain_opening", f"{label} starts with a {bad_kind} instead of a plain-English paragraph."))
    elif not prose:
        errs.append(("plain_opening", f"Missing a plain-English {label.lower()} before the first heading."))
    elif mode in ("pr", "issue"):
        need = 15 if mode == "pr" else 12
        if (wc := _word_count(prose)) < need:
            errs.append(("plain_opening", f"{label} is too short ({wc} words; need at least {need})."))
    if prose:
        errs.extend(_check_jargon(prose, 0.35 if mode == "comment" else 0.30, label))
    if mode == "pr":
        h2 = [(i, h[1].strip()) for i, ln in enumerate(md_lines) if (h := markdown_text.heading(ln)) and h[0] == 2]
        pi = next((i for i, t in h2 if _PROBLEM_RE.match(t)), None)
        ci = next((i for i, t in h2 if _CHANGES_RE.match(t)), None)
        if pi is None:
            errs.append(("required_sections", "Missing exact '## Problem on <base branch>' heading outside code fences."))
        if ci is None:
            errs.append(("required_sections", "Missing exact '## Changes' heading outside code fences."))
        if pi is not None and ci is not None and pi > ci:
            errs.append(("required_sections", "'## Problem on <base branch>' must appear before '## Changes'."))
    return errs


def check_pr_description(body: str) -> list[tuple[str, str]]:
    return check_github_text(body, mode="pr")


def main(argv: list[str] | None = None) -> int:
    p = findings.Parser(description=__doc__)
    p.add_argument("--mode", choices=("pr", "issue", "comment"), default="pr")
    p.add_argument("--title")
    p.add_argument("--title-only", action="store_true")
    src = p.add_mutually_exclusive_group()
    src.add_argument("path", nargs="?")
    src.add_argument("--stdin", action="store_true")
    src.add_argument("--text")
    args = p.parse_args(argv)
    if args.title_only:
        if args.path is not None or args.stdin or args.text is not None:
            p.error("--title-only does not accept a body source")
        if not (args.title or "").strip():
            p.error("--title-only requires a non-blank --title")
        errs = check_title(args.title)
        if not errs:
            return findings.PASS
        tpl = TITLE_TEMPLATES.get(args.mode, TITLE_TEMPLATES["pr"])
        print("pr_description: refused title:\n" + "".join(f"  - [{r}] {m}\n" for r, m in errs) + "\n" + tpl, file=sys.stderr)
        return findings.FAIL
    body = args.text if args.text is not None else findings.read_text("-" if (args.stdin or args.path is None) else args.path)
    errs = check_github_text(body, mode=args.mode, title=args.title)
    if not errs:
        return findings.PASS
    print(f"pr_description: refused {args.mode} — plain-English opening required:", file=sys.stderr)
    for r, m in errs:
        print(f"  - [{r}] {m}", file=sys.stderr)
    if any(r.startswith("title_") for r, _ in errs):
        print("\n" + TITLE_TEMPLATES.get(args.mode, TITLE_TEMPLATES["pr"]), file=sys.stderr)
    if any(not r.startswith("title_") for r, _ in errs):
        print("\n" + TEMPLATE, file=sys.stderr)
    return findings.FAIL


if __name__ == "__main__":
    sys.exit(main())
