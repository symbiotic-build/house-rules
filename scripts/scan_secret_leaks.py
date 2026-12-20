#!/usr/bin/env python3
"""Scan staged diffs, files, trees, stdin, or traces for real secrets without printing values.

Design invariants:
  - Strictly redacted output: `<safe-source>:<line> [<rule-id>]` only. Never prints matched
    text, prefixes, suffixes, lengths, or value hashes.
  - Zero-false-alarm defaults: skips template/default env files (`.env.example`, `.default.env`,
    `.env.sample`, `.env.template`, `.env.dist`, `.env.demo`, `.env.runtime`), excludes obvious
    placeholders, common dev defaults, bare filenames, and well-known local test URIs.
  - Crash-safe trace scanning (`--traces`): persists per-file `{inode, size, mtime_ns, offset}`
    in JSON state and scans raw UTF-8 lines so rewritten/malformed JSONL files never abort a run.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

ALLOW_PRAGMA = "secret-leak-guard: allow"
TREE_SKIP_DIRS = frozenset({
    ".git", ".tmp", "target", "node_modules", ".venv", "venv", "__pycache__", ".pnpm-store",
    "dist", "build", ".next", ".cache",
})
SKIP_FILENAMES = frozenset({
    ".default.env", ".env.example", ".env.sample", ".env.template", ".env.dist",
    ".env.demo", ".env.runtime",
})
SKIP_SUFFIXES = (
    ".example", ".sample", ".template", ".dist", ".tpl", ".default",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar",
    ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".mp3", ".wasm", ".so", ".dylib", ".dll",
)

PEM_HEADER_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----"
)
PEM_BODY_INLINE_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----(?:\\n|\\r\\n|\s)+[A-Za-z0-9+/=]{16,}"
)
PEM_BODY_LINE_RE = re.compile(r"^\s*(?:Proc-Type:|DEK-Info:|[A-Za-z0-9+/=]{24,})")

# High-confidence provider token patterns (real key formats only).
TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai-key", re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}(?![A-Za-z0-9_-])")),
    ("anthropic-key", re.compile(r"(?<![A-Za-z0-9_-])sk-ant-(?:api\d+-)?[A-Za-z0-9_-]{24,}(?![A-Za-z0-9_-])")),
    ("github-token", re.compile(r"(?<![A-Za-z0-9_])(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}(?![A-Za-z0-9_])")),
    ("github-pat", re.compile(r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{40,}(?![A-Za-z0-9_])")),
    ("aws-access-key", re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])")),
    ("stripe-live-key", re.compile(r"(?<![A-Za-z0-9_])(?:sk|rk)_live_[A-Za-z0-9]{20,}(?![A-Za-z0-9_])")),
    ("stripe-webhook-secret", re.compile(r"(?<![A-Za-z0-9_])whsec_[A-Za-z0-9]{24,}(?![A-Za-z0-9_])")),
    ("slack-token", re.compile(r"(?<![A-Za-z0-9-])xox[abprs]-[A-Za-z0-9-]{20,}(?![A-Za-z0-9-])")),
    ("google-api-key", re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9_-])")),
    ("resend-key", re.compile(r"(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{24,}(?![A-Za-z0-9_])")),
    ("huggingface-token", re.compile(r"(?<![A-Za-z0-9_])hf_[A-Za-z0-9]{24,}(?![A-Za-z0-9_])")),
    ("telegram-bot-token", re.compile(r"(?<![A-Za-z0-9_])\d{8,10}:AA[A-Za-z0-9_-]{33}(?![A-Za-z0-9_-])")),
    ("npm-token", re.compile(r"(?<![A-Za-z0-9_])npm_[A-Za-z0-9]{30,}(?![A-Za-z0-9_])")),
)

AUTH_HEADER_RE = re.compile(
    r"(?i)\bAuthorization\s*[:=]\s*[\"']?(?:Bearer|Basic)\s+([A-Za-z0-9._~+/=-]{24,})"
)
JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(eyJ[A-Za-z0-9_-]{8,})\.(eyJ[A-Za-z0-9_-]{8,})\.([A-Za-z0-9_-]{16,})(?![A-Za-z0-9_-])"
)
ASSIGN_RE = re.compile(
    r"(?i)(?:^|[\s;,])(?:export\s+)?([A-Z][A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_KEY|CLIENT_SECRET|"
    r"PRIVATE_KEY|AUTH_TOKEN|BOT_TOKEN|WEBHOOK_SECRET|SIGNING_KEY|MASTER_KEY|MNEMONIC|PASSWORD))"
    r"\s*[:=]\s*([\"']?)([^\s\"'#,;]{16,})\2"
)
PLACEHOLDER_RE = re.compile(
    r"(?i)(?:^<.*>$|your[_-]|replace[_-]|changeme|placeholder|example|dummy|synthetic|"
    r"redacted|todo|fixture|sample|fake|mock|test[_-]?key|dev[_-]?key|xxxx+|0000+|\.\.\.)"
)
DEV_DEFAULTS = frozenset({
    "password", "postgres", "admin", "root", "secret", "changeme", "default",
    "localhost", "development", "production", "staging",
})
DEV_SURI_PREFIXES = ("//alice", "//bob", "//charlie", "//dave", "//eve", "//ferdie")
NON_SECRET_EXTS = (".json", ".yaml", ".yml", ".toml", ".env", ".pem", ".key", ".txt", ".md")
HUNK_RE = re.compile(r"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,[0-9]+)? @@")
ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
ENV_SKIP_VALS = frozenset({
    "true", "false", "null", "none", "localhost", "127.0.0.1", "0.0.0.0",
    "development", "production", "staging", "test", "debug", "info", "warn", "error",
    "postgres", "postgresql", "sqlite", "redis", "mysql",
})


class SafeParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, "error: invalid arguments\n")


def shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts: dict[str, int] = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    n = float(len(text))
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def is_placeholder_or_dev(value: str) -> bool:
    v = value.strip()
    low = v.lower()
    if not v or low in DEV_DEFAULTS:
        return True
    if low.startswith(DEV_SURI_PREFIXES) and len(v) <= 24:
        return True
    if PLACEHOLDER_RE.search(v):
        return True
    if v.startswith(("$", "${", "%", "{{")):
        return True
    if "/" not in v and low.endswith(NON_SECRET_EXTS) and len(v) <= 48:
        return True
    if re.fullmatch(r"\d+", v):
        return True
    return False


def is_real_jwt(header_b64: str, payload_b64: str) -> bool:
    for seg in (header_b64, payload_b64):
        padded = seg + "=" * (-len(seg) % 4)
        try:
            decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
            obj = json.loads(decoded.decode("utf-8"))
        except Exception:
            return False
        if not isinstance(obj, dict):
            return False
    return True


def should_skip_path(source: str) -> bool:
    name = os.path.basename(source).lower()
    if name in SKIP_FILENAMES:
        return True
    if any(name.endswith(sfx) for sfx in SKIP_SUFFIXES):
        return True
    if ".env.example" in name or ".env.sample" in name or ".env.template" in name:
        return True
    return False


def load_env_exact_set(env_files: list[Path]) -> list[tuple[str, str]]:
    """Load ephemeral in-memory exact values (never written, logged, or hashed)."""
    pairs: list[tuple[str, str]] = []
    for path in env_files:
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for raw in text.splitlines():
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            m = ENV_LINE_RE.match(raw)
            if not m:
                continue
            k, v = m.group(1), m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1].strip()
            else:
                v = re.split(r"\s+#", v, maxsplit=1)[0].strip()
            if len(v) < 16 or v.lower() in ENV_SKIP_VALS or is_placeholder_or_dev(v):
                continue
            if v.startswith(("/", "http://", "https://")) and "@" not in v and "token" not in v.lower():
                continue
            pairs.append((k, v))
    return pairs


def match_line(
    line: str,
    exact_pairs: list[tuple[str, str]],
    *,
    allow_pragma: bool = True,
    next_line: str = "",
) -> list[str]:
    if allow_pragma and ALLOW_PRAGMA in line:
        return []
    hits: list[str] = []
    if PEM_HEADER_RE.search(line):
        if PEM_BODY_INLINE_RE.search(line) or (next_line and PEM_BODY_LINE_RE.search(next_line)):
            hits.append("private-key-block")
    for rule_id, rx in TOKEN_PATTERNS:
        for m in rx.finditer(line):
            tok = m.group(0)
            if rule_id in ("openai-key", "anthropic-key"):
                if shannon_entropy(tok) < 3.1:
                    continue
            elif shannon_entropy(tok) < 3.0:
                continue
            hits.append(rule_id)
            break
    for m in JWT_RE.finditer(line):
        if is_real_jwt(m.group(1), m.group(2)):
            hits.append("jwt")
            break
    for m in AUTH_HEADER_RE.finditer(line):
        tok = m.group(1)
        if not is_placeholder_or_dev(tok) and shannon_entropy(tok) >= 3.3:
            hits.append("auth-header-secret")
            break
    for m in ASSIGN_RE.finditer(line):
        quote, val = m.group(2), m.group(3)
        if not is_placeholder_or_dev(val) and shannon_entropy(val) >= 3.2:
            if re.fullmatch(r"[A-Z_]+", val):
                continue
            # Unquoted code expressions (dotted attribute paths, calls, indexing) are not secrets.
            if not quote and (
                any(ch in val for ch in ("(", ")", "[", "]"))
                or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+", val)
                or (re.fullmatch(r"[a-z_][a-z0-9_]*", val) and "_" in val and not any(c.isdigit() for c in val))
            ):
                continue
            hits.append("credential-assignment")
            break
    for key_name, secret_val in exact_pairs:
        if secret_val in line:
            hits.append(f"env-exact:{key_name}")
    return hits


def safe_label(source: str, exact_pairs: list[tuple[str, str]]) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in source):
        return "<file>"
    return "<file>" if match_line(source, exact_pairs, allow_pragma=False) else source


def split_lf(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [ln[:-1] if ln.endswith("\r") else ln for ln in lines]


def scan_bytes(source: str, data: bytes, exact_pairs: list[tuple[str, str]]) -> list[str]:
    if should_skip_path(source) or b"\0" in data[:8192]:
        return []
    label = safe_label(source, exact_pairs)
    out: list[str] = []
    lines = split_lf(data.decode("utf-8", errors="replace"))
    for idx, line in enumerate(lines):
        nxt = lines[idx + 1] if idx + 1 < len(lines) else ""
        for rule in match_line(line, exact_pairs, next_line=nxt):
            out.append(f"{label}:{idx + 1} [{rule}]")
    return out


def git(repo: Path, *args: str) -> bytes:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if r.returncode:
        raise ValueError("git command failed")
    return r.stdout


def iter_diff_added_lines(diff_text: str):
    source: str | None = None
    lineno: int | None = None
    for line in split_lf(diff_text):
        if line.startswith("diff --git "):
            source = None
            lineno = None
        elif lineno is None and line.startswith("+++ ") and line != "+++ /dev/null":
            if line.startswith("+++ b/"):
                source = line[6:]
            else:
                quoted = re.fullmatch(r'\+\+\+ "b/((?:[^"\\]|\\(?:[abfnrtv"\\]|[0-7]{3}))*)"', line)
                if not quoted:
                    source = "<file>"
                else:
                    escapes = {
                        b"a": b"\a", b"b": b"\b", b"f": b"\f", b"n": b"\n",
                        b"r": b"\r", b"t": b"\t", b"v": b"\v", b'"': b'"', b"\\": b"\\",
                    }
                    source = re.sub(
                        rb'\\([abfnrtv"\\]|[0-7]{3})',
                        lambda m: bytes([int(m[1], 8)]) if len(m[1]) == 3 else escapes[m[1]],
                        quoted.group(1).encode("utf-8"),
                    ).decode("utf-8", errors="replace")
            lineno = None
        elif line.startswith("@@ "):
            m = HUNK_RE.match(line)
            if m and source is not None:
                lineno = int(m.group(1))
        elif lineno is not None and line.startswith("+"):
            yield source or "<file>", lineno, line[1:]
            lineno += 1
        elif lineno is not None and line.startswith(" "):
            lineno += 1


def tree_entries(root: Path) -> list[tuple[str, Path]]:
    entries: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        cur = Path(dirpath)
        dirnames[:] = [d for d in sorted(dirnames) if d not in TREE_SKIP_DIRS and not (cur / d).is_symlink()]
        for fname in sorted(filenames):
            fp = cur / fname
            if fp.is_symlink():
                continue
            entries.append((fp.relative_to(root).as_posix(), fp))
    return entries


def scan_traces(
    roots: list[Path],
    state_path: Path | None,
    exact_pairs: list[tuple[str, str]],
) -> tuple[list[str], int]:
    """Scan trace/log/JSONL files incrementally using crash-safe raw-line offsets."""
    state: dict[str, dict] = {}
    if state_path and state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = loaded
        except Exception:
            state = {}

    findings: list[str] = []
    warnings = 0
    new_state: dict[str, dict] = {}

    trace_files: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        if root.is_file():
            trace_files.append(root)
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in sorted(dirnames) if d not in TREE_SKIP_DIRS]
            for fname in sorted(filenames):
                if fname.endswith((".jsonl", ".log", ".txt", ".md")):
                    trace_files.append(Path(dirpath) / fname)

    for fp in sorted(set(trace_files)):
        try:
            st = fp.stat()
        except OSError:
            warnings += 1
            continue
        key = str(fp)
        prev = state.get(key)
        offset = 0
        if isinstance(prev, dict):
            if (
                prev.get("inode") == st.st_ino
                and isinstance(prev.get("offset"), int)
                and 0 <= prev["offset"] <= st.st_size
            ):
                offset = prev["offset"]
            elif prev.get("offset", 0) > st.st_size:
                # File truncated or rewritten: restart safely from byte 0 rather than aborting.
                warnings += 1
                offset = 0
        if offset == st.st_size:
            new_state[key] = {"inode": st.st_ino, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "offset": offset}
            continue
        try:
            with fp.open("rb") as fh:
                fh.seek(offset)
                pos = offset
                label = safe_label(key, exact_pairs)
                while True:
                    raw = fh.readline()
                    if not raw:
                        break
                    line_start = pos
                    pos += len(raw)
                    if b"\0" in raw:
                        continue
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    for rule in match_line(line, exact_pairs):
                        findings.append(f"{label}:byte:{line_start} [{rule}]")
            new_state[key] = {"inode": st.st_ino, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "offset": pos}
        except OSError:
            warnings += 1

    if state_path:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(new_state, fh, indent=2, sort_keys=True)
        os.replace(tmp, state_path)

    return findings, warnings


def main(argv: list[str] | None = None) -> int:
    parser = SafeParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--repo", type=Path)
    modes.add_argument("--git-staged", action="store_true")
    modes.add_argument("--diff", type=str, metavar="BASE_REF")
    modes.add_argument("--tree", type=Path)
    modes.add_argument("--files", type=Path, nargs="+")
    modes.add_argument("--stdin", action="store_true")
    modes.add_argument("--traces", type=Path, nargs="+")
    parser.add_argument("--state", type=Path, help="Offset state file for --traces (mode 0600)")
    parser.add_argument("--extra-env-file", type=Path, action="append", default=[])
    args = parser.parse_args(argv)

    try:
        exact_pairs = load_env_exact_set(args.extra_env_file)
        findings: list[str] = []
        warnings = 0

        if args.stdin:
            findings = scan_bytes("<stdin>", sys.stdin.buffer.read(), exact_pairs)
        elif args.files:
            for fp in args.files:
                if fp.is_symlink() or not fp.is_file():
                    continue
                findings.extend(scan_bytes(str(fp), fp.read_bytes(), exact_pairs))
        elif args.git_staged:
            diff = git(
                Path.cwd(), "-c", "core.quotePath=false", "diff", "--cached",
                "--diff-filter=d", "--no-ext-diff", "--no-color", "--no-renames", "--unified=0",
            ).decode("utf-8", errors="replace")
            rows = list(iter_diff_added_lines(diff))
            for idx, (src, lineno, line) in enumerate(rows):
                if should_skip_path(src):
                    continue
                nxt = rows[idx + 1][2] if idx + 1 < len(rows) and rows[idx + 1][0] == src else ""
                label = safe_label(src, exact_pairs)
                for rule in match_line(line, exact_pairs, next_line=nxt):
                    findings.append(f"{label}:{lineno} [{rule}]")
        elif args.diff is not None:
            diff = git(
                Path.cwd(), "-c", "core.quotePath=false", "diff",
                f"{args.diff}...HEAD", "--diff-filter=d", "--no-ext-diff",
                "--no-color", "--no-renames", "--unified=0",
            ).decode("utf-8", errors="replace")
            rows = list(iter_diff_added_lines(diff))
            for idx, (src, lineno, line) in enumerate(rows):
                if should_skip_path(src):
                    continue
                nxt = rows[idx + 1][2] if idx + 1 < len(rows) and rows[idx + 1][0] == src else ""
                label = safe_label(src, exact_pairs)
                for rule in match_line(line, exact_pairs, next_line=nxt):
                    findings.append(f"{label}:{lineno} [{rule}]")
        elif args.repo is not None:
            repo = args.repo
            for raw_path in git(repo, "ls-files", "-z").split(b"\0"):
                if not raw_path:
                    continue
                rel = os.fsdecode(raw_path)
                fp = repo / rel
                if fp.is_symlink() or not fp.is_file():
                    continue
                findings.extend(scan_bytes(rel, fp.read_bytes(), exact_pairs))
        elif args.traces:
            findings, warnings = scan_traces(args.traces, args.state, exact_pairs)
        else:
            root = args.tree or Path.cwd()
            if not root.is_dir():
                raise ValueError("tree root must be a directory")
            for rel, fp in tree_entries(root):
                findings.extend(scan_bytes(rel, fp.read_bytes(), exact_pairs))
    except (OSError, UnicodeError, ValueError, re.error):
        print("error: unable to scan input", file=sys.stderr)
        return 2

    if warnings:
        print(f"warnings: {warnings}", file=sys.stderr)
    for finding in findings:
        print(finding)
    print(f"findings: {len(findings)}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
