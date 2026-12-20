#!/usr/bin/env python3
"""Report public infrastructure identifiers without printing their values."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ALLOW_PRAGMA = "infra-leak-guard: allow"
IPV4 = re.compile(
    r"(?:(?<![A-Za-z0-9_.-])|(?<=(?<!\\)\\[nrt]))(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_.-])"
)
ALLOWED_IP_NETWORKS = tuple(ipaddress.IPv4Network(network) for network in (
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "10.0.0.0/8",
    "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16",
    "100.64.0.0/10", "0.0.0.0/8", "224.0.0.0/4", "240.0.0.0/4",
))
HOST_BOUNDARY = r"(?<![A-Za-z0-9_.-])"
HOST_END = r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9_.-])"
HOSTNAMES = tuple(re.compile(HOST_BOUNDARY + pattern + HOST_END, re.IGNORECASE) for pattern in (
    r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.vps\.ovh\.[a-z]{2,}",
    r"ns[0-9]+\.ip-[0-9]+-[0-9]+-[0-9]+\.eu",
    r"ubuntu-[0-9]+gb-[a-z0-9-]+",
    r"ec2-(?:[0-9]+-){3}[0-9]+\.[a-z0-9-]+\.compute\.amazonaws\.com",
    r"static(?:\.[0-9]+){4}\.clients\.your-server\.de",
))
PATH_END = r"(?=$|[/\s\]})>,;:'\"!?`]|\.(?=$|[\s\]})>,;:'\"!?`]))"
HUNK = re.compile(r"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,[0-9]+)? @@")
TREE_SKIP_DIRS = frozenset({".git", "target", "node_modules", ".venv"})


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "error: invalid arguments\n")


def split_lf(text):
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def excluded_path(relative, prefixes):
    return any(relative == prefix or relative.startswith(prefix + "/") for prefix in prefixes)


def extra_patterns(path):
    if not path:
        return (), (), ()
    data = Path(path).read_text(encoding="utf-8")
    if data.lstrip().startswith("{"):
        config = json.loads(data)
        if not isinstance(config, dict) or set(config) - {"paths", "literals", "regexes"}:
            raise ValueError("invalid pattern configuration")
        paths = config.get("paths", [])
        literals = config.get("literals", [])
        regexes = config.get("regexes", [])
        if any(not isinstance(values, list) for values in (paths, literals, regexes)):
            raise ValueError("invalid pattern configuration")
    else:
        lines = [line for line in split_lf(data) if line]
        paths = []
        literals = []
        for line in lines:
            (paths if line.startswith("/") and not any(c.isspace() for c in line) else literals).append(line)
        regexes = []
    roots = [value[:-1] if isinstance(value, str) and value.endswith("/") else value for value in paths]
    if (any(not isinstance(value, str) or not value for value in (*paths, *literals, *regexes))
            or any(not isinstance(root, str) or not root.startswith("/") or root == "/" or not root
                   for root in roots)):
        raise ValueError("invalid pattern configuration")
    return (tuple(re.compile(r"(?<![A-Za-z0-9_./-])" + re.escape(root) + PATH_END) for root in roots),
            tuple(re.compile(re.escape(value)) for value in literals),
            tuple(re.compile(value) for value in regexes))


def matches(line, paths, literals, regexes, *, allow_pragma=True):
    if allow_pragma and ALLOW_PRAGMA in line:
        return ()
    found = []
    addresses = []
    for match in IPV4.finditer(line):
        try:
            addresses.append(ipaddress.IPv4Address(match.group()))
        except ipaddress.AddressValueError:
            continue
    if any(not any(address in network for network in ALLOWED_IP_NETWORKS) for address in addresses):
        found.append("ipv4")
    if any(pattern.search(line) for pattern in HOSTNAMES):
        found.append("provider-hostname")
    if any(pattern.search(line) for pattern in paths):
        found.append("internal-path")
    if any(pattern.search(line) for pattern in literals):
        found.append("extra-literal")
    if any(pattern.search(line) for pattern in regexes):
        found.append("extra-regex")
    return tuple(found)


def scan(source, data, paths, literals, regexes):
    if b"\0" in data:
        return []
    label = safe_source(source, paths, literals, regexes)
    findings = []
    for number, line in enumerate(split_lf(data.decode("utf-8", errors="replace")), 1):
        findings.extend(f"{label}:{number} [{rule}]" for rule in matches(line, paths, literals, regexes))
    return findings


def safe_source(source, paths, literals, regexes):
    if any(ord(character) < 32 or ord(character) == 127 for character in source):
        return "<file>"
    return "<file>" if matches(source, paths, literals, regexes, allow_pragma=False) else source


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    if result.returncode:
        raise ValueError("git command failed")
    return result.stdout


def file_bytes(path):
    if path.is_symlink():
        return os.readlink(path).encode("utf-8", errors="replace")
    return path.read_bytes()


def staged_lines(repo):
    diff = git(repo, "-c", "core.quotePath=false", "diff", "--cached", "--diff-filter=d",
               "--no-ext-diff", "--no-color", "--no-renames", "--unified=0")
    source = None
    number = None
    for line in split_lf(diff.decode("utf-8", errors="replace")):
        if line.startswith("diff --git "):
            source = None
            number = None
        elif number is None and line.startswith("+++ ") and line != "+++ /dev/null":
            if line.startswith("+++ b/"):
                source = line[6:]
            else:
                quoted = re.fullmatch(r'\+\+\+ "b/((?:[^"\\]|\\(?:[abfnrtv"\\]|[0-7]{3}))*)"', line)
                if not quoted:
                    raise ValueError("invalid staged diff")
                escapes = {b'a': b'\a', b'b': b'\b', b'f': b'\f', b'n': b'\n',
                           b'r': b'\r', b't': b'\t', b'v': b'\v', b'"': b'"', b'\\': b'\\'}
                source = re.sub(rb'\\([abfnrtv"\\]|[0-7]{3})',
                                lambda match: (bytes([int(match[1], 8)]) if len(match[1]) == 3
                                               else escapes[match[1]]),
                                quoted.group(1).encode("utf-8")).decode("utf-8", errors="replace")
            number = None
        elif line.startswith("@@ "):
            hunk = HUNK.match(line)
            if not hunk or source is None:
                raise ValueError("invalid staged diff")
            number = int(hunk.group(1))
        elif number is not None and line.startswith("+"):
            yield source, number, line[1:]
            number += 1
        elif number is not None and line.startswith(" "):
            number += 1


def tree_entries(root):
    if not root.is_dir():
        raise ValueError("tree root must be a directory")

    def on_error(error):
        raise error

    entries = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False, onerror=on_error):
        current = Path(dirpath)
        kept = []
        for name in sorted(dirnames):
            if name in TREE_SKIP_DIRS:
                continue
            candidate = current / name
            if candidate.is_symlink():
                entries.append(((candidate.relative_to(root)).as_posix(), candidate))
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            candidate = current / name
            entries.append((candidate.relative_to(root).as_posix(), candidate))
    return sorted(entries, key=lambda item: item[0])


def main(argv=None):
    parser = SafeParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--repo", type=Path)
    modes.add_argument("--tree", type=Path)
    modes.add_argument("--files", type=Path, nargs="+")
    modes.add_argument("--stdin", action="store_true")
    modes.add_argument("--commit-msg", type=Path)
    modes.add_argument("--git-staged", action="store_true")
    parser.add_argument("--extra-patterns", type=Path)
    parser.add_argument("--exclude-prefix", action="append", default=[])
    args = parser.parse_args(argv)
    if args.exclude_prefix and (args.stdin or args.files or args.commit_msg):
        parser.error("invalid exclusion mode")
    prefixes = tuple(prefix.removesuffix("/") for prefix in args.exclude_prefix)
    if any(not prefix or prefix.startswith("/") or ".." in prefix.split("/")
           or "" in prefix.split("/") for prefix in prefixes):
        parser.error("invalid exclusion prefix")
    try:
        paths, literals, regexes = extra_patterns(args.extra_patterns or os.environ.get("INFRA_LEAK_EXTRA_PATTERNS"))
        findings = []
        excluded = set()
        if args.stdin:
            findings = scan("<stdin>", sys.stdin.buffer.read(), paths, literals, regexes)
        elif args.commit_msg:
            findings = scan("<commit-msg>", file_bytes(args.commit_msg), paths, literals, regexes)
        elif args.files:
            for path in args.files:
                findings.extend(scan(str(path), file_bytes(path), paths, literals, regexes))
        elif args.git_staged:
            for source, number, line in staged_lines(Path.cwd()):
                if excluded_path(source, prefixes):
                    excluded.add(source)
                    continue
                label = safe_source(source, paths, literals, regexes)
                findings.extend(f"{label}:{number} [{rule}]" for rule in matches(line, paths, literals, regexes))
        elif args.tree is not None:
            for relative, path in tree_entries(args.tree):
                if excluded_path(relative, prefixes):
                    excluded.add(relative)
                    continue
                findings.extend(scan(relative, file_bytes(path), paths, literals, regexes))
        else:
            repo = args.repo or Path.cwd()
            for raw_path in git(repo, "ls-files", "-z").split(b"\0"):
                if not raw_path:
                    continue
                relative = os.fsdecode(raw_path)
                if excluded_path(relative, prefixes):
                    excluded.add(relative)
                    continue
                findings.extend(scan(relative, file_bytes(repo / relative), paths, literals, regexes))
    except (OSError, UnicodeError, ValueError, re.error):
        print("error: unable to scan input or pattern configuration", file=sys.stderr)
        return 2
    if excluded:
        print(f"excluded-files: {len(excluded)}", file=sys.stderr)
    for finding in findings:
        print(finding)
    print(f"findings: {len(findings)}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
