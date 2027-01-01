#!/usr/bin/env python3
"""Refuse a workspace-wide cargo test or clippy run before an agent's shell call starts it.

Usage: build_hook.py <claude|codex> [--log PATH]   (the PreToolUse hook input on standard input)

INSTALL-AGENTS.md §3 step 10 registers it as the PreToolUse hook of Claude Code and of every Codex
home. Both products send a shell call's command as `tool_input.command` under the tool name `Bash`,
and read the same two channels: exit status 2 with the reason on standard error blocks the call,
and exit status 0 lets it run. The first argument names the product in the log.

The hook takes one decision per command, from build_command.py's findings:
- refused: a `cargo test`, `cargo nextest run` or `cargo clippy` with no `-p`/`--package`, or with
  `--workspace` or `--all`. The call is blocked, and standard error says why and what to run instead.
- warned: every other build_command.py finding, such as a missing test-name filter, no single clippy
  target, `make test` or `ctest` without a selector. The call runs.
- unsure: text the parser cannot read exactly, because the shell expands it or feeds it in: a
  here-document or here-string, a parameter expansion (`$NAME`, `${NAME}`, `$@`), command or
  process substitution, backticks, a command run by `eval` or `xargs`, a compound command (one that
  starts with a reserved word such as `if`, `then`, `do` or `{`), or a command that does not parse.
  `eval` and `xargs` count only as the program a command runs, not as an argument. The call runs, even when it would otherwise be refused.
Every other command runs and is not logged; an unsure command is logged only when its text names a
checked program (cargo, ctest, make, ninja, cmake), since no other command could be refused.

Each refused, warned or unsure decision appends one JSON line per rule to the log: time, harness,
session id when the input has one, working folder, decision, rule and the command, with the value of
each NAME=value assignment and the argument after each flag named like token, key, secret or password
replaced by <redacted>. Redaction reads whole shell words, with quotes and escapes, and the scripts
quoted inside them, such as a `bash -c` script; an unclosed quote runs to the end of the command, so
all of it is redacted. A command holding a substitution (`$(`, backticks, `${`, `<(` or `>(`) is
logged as <redacted> as a whole, because the word that holds a secret cannot be told apart reliably.
When a shell call also matches `self_protection` (an unquoted output redirection or mutating command
targeting House Rules state/cache, hook or MCP configs, or lockfiles), the hook allows the call,
warns on standard error, and logs `<suppressed: protected path write>` instead of the command body
so inline credentials written to settings files never enter the log. Claude Code also invokes the
hook for `Edit`, `Write` and `MultiEdit` calls, logging only the tool name and path.
The log is PATH, else $XDG_STATE_HOME/house-rules/build-hook.jsonl, else
~/.local/state/house-rules/build-hook.jsonl. A log that cannot be written changes no decision; the
hook says so on standard error.

Input that cannot be read exits 1 with the reason on standard error: both products show it and run
the command, so a broken hook never stops a session.
"""
import contextlib
import io
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_command  # noqa: E402
import findings  # noqa: E402

BLOCK = 2
PRODUCTS = ("claude", "codex")
SHELL_TOOLS = {"Bash"}  # the tool name both products give a shell call
EDIT_TOOLS = {"Edit", "Write", "MultiEdit"}
LOG_FILE = "build-hook.jsonl"
CLEAR_RULES = {"crate_wide_test", "crate_wide_clippy"}  # refused when build_command.py marks them workspace-wide
SELF_PROTECT_RULE = "self_protection"
PROTECTED_BASENAMES = {"mcp-skills.lock", "beacon.lock", "mcp_config.json", ".mcp.json"}
HOME_CONFIG_FILES = {
    "CLAUDE_CONFIG_DIR": ("settings.json", "settings.local.json"),
    "CODEX_HOME": ("hooks.json", "config.toml"),
    "KIMI_CODE_HOME": ("config.toml",),
    "ANTIGRAVITY_CONFIG_DIR": ("mcp_config.json",),
}
HOME_KEYS = tuple(HOME_CONFIG_FILES)
ENV_EXPAND_VARS = ("HOME", "HOUSE_RULES_HOME", "HOUSE_RULES_CACHE", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", *HOME_KEYS)
MUTATING_COMMANDS = {"rm", "mv", "cp", "chmod", "chown", "ln", "touch", "truncate", "tee", "install", "dd", "patch"}
GIT_MUTATING = {"checkout", "restore", "apply", "reset", "rm", "mv"}
PROTECTED_PATH_FALLBACK = re.compile(
    r"(?:^|/)\.house-rules(?:/|$)"
    r"|(?:^|/)\.claude/settings(?:\.local)?\.json$"
    r"|(?:^|/)\.claude\.json$"
    r"|(?:^|/)\.codex[^/]*/(?:hooks\.json|config\.toml)$"
    r"|(?:^|/)\.kimi-code/config\.toml$"
    r"|(?:^|/)\.gemini/(?:config|antigravity)/mcp_config\.json$"
)
# Text the shell expands or feeds in, so the parser cannot tell what runs: (rule, pattern).
UNSURE = (("here_document", re.compile(r"<<")),
          ("parameter_expansion", re.compile(r"\$(?:[A-Za-z_{@*#?$!0-9-])")),
          ("command_substitution", re.compile(r"\$\(")),
          ("backticks", re.compile(r"`")),
          ("process_substitution", re.compile(r"[<>]\(")))
INDIRECT = ("eval", "xargs")  # programs that run their arguments as a command the parser does not read
# Words that start a compound command, whose parts the parser reads as separate simple commands.
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "select", "case", "esac",
            "function", "{", "}", "!", "[[", "]]", "coproc"}
SUBSTITUTION = re.compile(r"\$\(|`|\$\{|[<>]\(")  # text whose word boundaries the redaction cannot trust
CHECKED = re.compile(r"(?<![\w.-])(?:[\w./-]*/)?(?:cargo|ctest|g?make|ninja|cmake)(?![\w.-])")
WORD_END = set(";&|()<>")  # unquoted characters that end a shell word, beside whitespace
SECRET_FLAG = re.compile(r"(-{1,2}[\w-]*(?:token|key|secret|password)[\w-]*)(=.*)?", re.IGNORECASE | re.DOTALL)
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=", re.DOTALL)


def default_log():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "house-rules" / LOG_FILE


def shell_words(text):
    """(start, end, unquoted text) for each shell word; quotes and backslashes join a word, as the shell does.

    An unclosed quote runs to the end of the text.
    """
    result, index = [], 0
    while index < len(text):
        if text[index].isspace() or text[index] in WORD_END:
            index += 1
            continue
        start, value = index, []
        while index < len(text) and not (text[index].isspace() or text[index] in WORD_END):
            char = text[index]
            if char == "\\":
                value.append(text[index + 1:index + 2])
                index += 2
            elif char == "'":
                close = text.find("'", index + 1)
                close = len(text) if close < 0 else close
                value.append(text[index + 1:close])
                index = close + 1
            elif char == '"':
                index += 1
                while index < len(text) and text[index] != '"':
                    if text[index] == "\\":
                        index += 1
                    value.append(text[index:index + 1])
                    index += 1
                index += 1
            else:
                value.append(char)
                index += 1
        result.append((start, min(index, len(text)), "".join(value)))
    return result


def redact(command):
    """The command with assignment values and the values of secret-named flags replaced by <redacted>.

    A command holding a substitution is <redacted> as a whole.
    """
    if SUBSTITUTION.search(command):
        return "<redacted>"
    replacements, secret_next = [], False
    for start, end, word in shell_words(command):
        flag = SECRET_FLAG.fullmatch(word)
        assignment = ASSIGNMENT.match(word)
        if secret_next:
            replacements.append((start, end, "<redacted>"))
        elif flag and flag[2]:
            replacements.append((start, end, f"{flag[1]}=<redacted>"))
        elif assignment and not word.startswith("-"):
            replacements.append((start, end, f"{assignment[1]}=<redacted>"))
        elif command[start:end] != word and redact(word) != word:  # a quoted script, such as bash -c's
            replacements.append((start, end, shlex.quote(redact(word))))
        secret_next = bool(flag) and not flag[2] and not secret_next
    for start, end, text in reversed(replacements):
        command = command[:start] + text + command[end:]
    return command


def indirect(text):
    """The unsure rules for the simple commands of the text, inside `sh -c` scripts too.

    A command run by eval or xargs gives its program's name; a compound command gives compound_command.
    """
    result = []
    for _, tokens in build_command.split_commands(text):
        command = build_command.unwrap(tokens)
        name = Path(command[0]).name if command else None
        if command and command[0] in RESERVED:
            result.append("compound_command")
        elif name in INDIRECT:
            result.append(name)
        elif name in build_command.SHELLS:
            script = build_command.shell_script(command[1:])
            result.extend(indirect(script) if script is not None else [])
    return result


def _protected_roots_and_files():
    """Resolve active House Rules roots/caches and agent home config files from env and sync.env."""
    home = Path.home()
    if os.environ.get("HOUSE_RULES_HOME"):
        cfg_home = Path(os.environ["HOUSE_RULES_HOME"]).expanduser()
        cache_dir = Path(os.environ["HOUSE_RULES_CACHE"]).expanduser() if os.environ.get("HOUSE_RULES_CACHE") else cfg_home / "cache"
    else:
        cfg_home = Path(os.environ["XDG_CONFIG_HOME"]).expanduser() / "house-rules" if os.environ.get("XDG_CONFIG_HOME") else home / ".house-rules"
        if os.environ.get("HOUSE_RULES_CACHE"):
            cache_dir = Path(os.environ["HOUSE_RULES_CACHE"]).expanduser()
        elif os.environ.get("XDG_CACHE_HOME"):
            cache_dir = Path(os.environ["XDG_CACHE_HOME"]).expanduser() / "house-rules"
        else:
            cache_dir = home / ".house-rules" / "cache"
    roots = {os.path.abspath(str(cfg_home)), os.path.abspath(str(cache_dir)),
             os.path.abspath(str(home / ".house-rules"))}
    homes = [
        ("CLAUDE_CONFIG_DIR", Path(os.environ.get("CLAUDE_CONFIG_DIR", str(home / ".claude"))).expanduser()),
        ("CODEX_HOME", Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()),
        ("KIMI_CODE_HOME", Path(os.environ.get("KIMI_CODE_HOME", str(home / ".kimi-code"))).expanduser()),
        ("ANTIGRAVITY_CONFIG_DIR", Path(os.environ.get("ANTIGRAVITY_CONFIG_DIR", str(home / ".gemini" / "config"))).expanduser()),
    ]
    sync_env = cfg_home / "custom" / "sync.env"
    if sync_env.is_file():
        with contextlib.suppress(OSError, UnicodeDecodeError):
            for line in sync_env.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError):
                    tokens = shlex.split(line, comments=True)
                    if len(tokens) == 1 and "=" in tokens[0]:
                        key, val = tokens[0].split("=", 1)
                        if key in HOME_KEYS and val:
                            homes.append((key, Path(val).expanduser()))
    files = {os.path.abspath(str(home / ".claude.json")),
             os.path.abspath(str(home / ".gemini" / "antigravity" / "mcp_config.json"))}
    for kind, base in homes:
        for rel in HOME_CONFIG_FILES.get(kind, ()):
            files.add(os.path.abspath(str(base / rel)))
    return roots, files


def _expand_token(token, cwd=None):
    cleaned = token.strip("'\"")
    if cleaned.startswith("of="):
        cleaned = cleaned[3:]
    if cleaned.startswith("~") and (len(cleaned) == 1 or cleaned[1] == "/"):
        cleaned = str(Path.home()) + cleaned[1:]
    for var in ENV_EXPAND_VARS:
        val = str(Path.home()) if var == "HOME" else os.environ.get(var)
        if val:
            cleaned = cleaned.replace(f"${{{var}}}", val).replace(f"${var}", val)
    if cwd and cleaned and not os.path.isabs(cleaned) and not cleaned.startswith("-"):
        cleaned = os.path.join(cwd, cleaned)
    return cleaned


def _is_protected_path(token, cwd=None, resolved=None):
    cleaned = _expand_token(token, cwd=cwd)
    if not cleaned:
        return False
    base = os.path.basename(cleaned.rstrip("/"))
    if base in PROTECTED_BASENAMES:
        return True
    roots, files = resolved if resolved is not None else _protected_roots_and_files()
    abs_path = os.path.abspath(cleaned)
    if abs_path in files:
        return True
    for root in roots:
        if abs_path == root or abs_path.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return bool(PROTECTED_PATH_FALLBACK.search(cleaned))


def _unquoted_redirection_targets(command):
    """Extract decoded targets of unquoted output redirections (`>`, `>>`, `>|`, `&>`, `&>>`, `1>`, `2>`)."""
    targets, i, n, quote, word_start = [], 0, len(command), None, True
    while i < n:
        ch = command[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
            word_start = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            word_start = False
            i += 2
            continue
        if ch == "#" and word_start:
            end = command.find("\n", i)
            i = n if end < 0 else end + 1
            word_start = True
            continue
        if ch in ("'", '"'):
            quote = ch
            word_start = False
            i += 1
            continue
        is_redir, step = False, 0
        if ch == ">":
            is_redir, step = True, (2 if command[i:i + 2] in (">>", ">|") else 1)
        elif ch == "&" and command[i:i + 2] == "&>":
            is_redir, step = True, (3 if command[i:i + 3] == "&>>" else 2)
        elif ch.isdigit() and command[i + 1:i + 2] == ">" and (i == 0 or command[i - 1].isspace() or command[i - 1] in ";&|("):
            is_redir, step = True, (3 if command[i + 1:i + 3] in (">>", ">|") else 2)
        if is_redir:
            j = i + step
            if command[j:j + 1] == "&":
                i = j + 1
                word_start = True
                continue
            while j < n and command[j].isspace():
                j += 1
            start, inner_q = j, None
            while j < n:
                c = command[j]
                if inner_q:
                    if c == "\\" and inner_q == '"' and j + 1 < n:
                        j += 2
                        continue
                    if c == inner_q:
                        inner_q = None
                    j += 1
                    continue
                if c == "\\" and j + 1 < n:
                    j += 2
                    continue
                if c in ("'", '"'):
                    inner_q = c
                    j += 1
                    continue
                if c.isspace() or c in WORD_END:
                    break
                j += 1
            if j > start:
                decoded = shell_words(command[start:j])
                if decoded:
                    targets.append(decoded[0][2])
            i = j
            word_start = True
            continue
        word_start = ch.isspace() or ch in WORD_END
        i += 1
    return targets


def _file_operands(name, args):
    """Return (file_operands, inline_script_args) without treating sed/perl/python/node expressions as paths."""
    if name == "cp":
        non_flags = [a for a in args if not a.startswith("-")]
        t = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-t", "--target-directory")]
        return (t if t else non_flags[-1:]), []
    if name in ("sed", "perl"):
        files, scripts, skip_next, has_expr, i = [], [], False, False, 0
        while i < len(args):
            a = args[i]
            if skip_next:
                skip_next = False
                i += 1
                continue
            if a in ("-e", "-f", "--expression", "--file"):
                has_expr = True
                if i + 1 < len(args) and a in ("-e", "--expression"):
                    scripts.append(args[i + 1])
                skip_next = True
            elif a.startswith(("--expression=", "--file=")):
                has_expr = True
                if a.startswith("--expression="):
                    scripts.append(a.split("=", 1)[1])
            elif a.startswith(("-e", "-f")) and len(a) > 2:
                has_expr = True
                if a.startswith("-e"):
                    scripts.append(a[2:])
            elif a == "-i" or (a.startswith("-") and not a.startswith("--") and a.endswith("i")):
                if name == "sed" and i + 1 < len(args) and args[i + 1] == "":
                    skip_next = True
            elif a.startswith("-"):
                pass
            elif not has_expr:
                has_expr = True
                scripts.append(a)
            else:
                files.append(a)
            i += 1
        return files, scripts
    if name.startswith("python") or name == "node":
        for i, a in enumerate(args):
            if a in ("-c", "-e") and i + 1 < len(args):
                return args[i + 2:], [args[i + 1]]
        return [], []
    return args, []


def _self_protection_hits(command, cwd=None, resolved=None):
    """Return protected paths mutated by unquoted output redirections or mutating commands."""
    resolved = resolved if resolved is not None else _protected_roots_and_files()
    hits = []
    for target in _unquoted_redirection_targets(command):
        if _is_protected_path(target, cwd=cwd, resolved=resolved):
            hits.append(target)
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            commands = build_command.split_commands(command)
    except SystemExit:
        commands = []
    for _, tokens in commands:
        cmd = build_command.unwrap(tokens)
        if not cmd:
            continue
        name, args = Path(cmd[0]).name, cmd[1:]
        if name in build_command.SHELLS:
            script = build_command.shell_script(args)
            if script:
                hits.extend(_self_protection_hits(script, cwd=cwd, resolved=resolved))
            continue
        mutates = (
            name in MUTATING_COMMANDS
            or (name in ("sed", "perl") and any(a == "-i" or a.startswith("-i") for a in args))
            or (name == "git" and bool(args) and args[0] in GIT_MUTATING)
            or ((name.startswith("python") or name == "node") and any(a in ("-c", "-e") for a in args))
        )
        if not mutates:
            continue
        file_args, script_args = _file_operands(name, args)
        for arg in file_args:
            if _is_protected_path(arg, cwd=cwd, resolved=resolved):
                hits.append(arg)
        if (name.startswith("python") or name == "node") and any(
            _is_protected_path(part, cwd=cwd, resolved=resolved) or any(b in part for b in PROTECTED_BASENAMES) or any(r in part for r in resolved[0])
            for s in script_args for part in (s,)
        ):
            hits.append("<inline script>")
    return list(dict.fromkeys(hits))


def decide(command, cwd=None):
    """(decision, [(rule, message)]): decision is refused, warned, unsure, or None for a command that matched no rule."""
    protect = _self_protection_hits(command, cwd=cwd)
    protect_rules = [(SELF_PROTECT_RULE, "command modifies a protected House Rules, hook, MCP, or lockfile path")] if protect else []
    unsure = [rule for rule, pattern in UNSURE if pattern.search(command)]
    found = []
    if not unsure:
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                unsure = list(dict.fromkeys(indirect(command)))
                found = [] if unsure else build_command.check(command)
        except SystemExit:
            unsure = ["parse_error"]
    if unsure:
        rules = ([(rule, None) for rule in unsure] if CHECKED.search(command) else []) + protect_rules
        if not rules:
            return None, []
        return ("unsure" if CHECKED.search(command) else "warned"), rules
    if not found:
        return ("warned", protect_rules) if protect_rules else (None, [])
    clear = [item for item in found if item["rule"] in CLEAR_RULES and item.get("workspace")]
    if not clear:
        return "warned", [(item["rule"], item["message"]) for item in found] + protect_rules
    return "refused", [(item["rule"], item["message"]) for item in clear] + protect_rules


def log(path, harness, data, decision, rules, command, *, suppress_command=None):
    """Append one JSON line per rule; returns the error text when the log cannot be written, else None."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    session = data.get("session_id") if isinstance(data.get("session_id"), str) else None
    folder = data.get("cwd") if isinstance(data.get("cwd"), str) else os.getcwd()
    logged_command = suppress_command if suppress_command is not None else redact(command)
    lines = "".join(json.dumps({"time": stamp, "harness": harness, **({"session_id": session} if session else {}),
                                "cwd": folder, "decision": decision, "rule": rule, "command": logged_command},
                               ensure_ascii=False) + "\n" for rule, _ in rules)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(lines)
    except OSError as error:
        return f"House Rules build-command hook: the {decision} decision could not be logged in {path}: {error}\n"
    return None


def pre_tool_use(harness, path, data, stderr):
    tool_name = data.get("tool_name")
    tool_input = data.get("tool_input")
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else os.getcwd()
    if tool_name in EDIT_TOOLS and isinstance(tool_input, dict):
        file_path = tool_input.get("file_path")
        if isinstance(file_path, str) and _is_protected_path(file_path, cwd=cwd):
            msg = f"edit targets protected House Rules/hook/lockfile path: {file_path}"
            failure = log(path, harness, data, "warned", [(SELF_PROTECT_RULE, msg)], "", suppress_command=f"{tool_name} {file_path}")
            stderr.write(f"House Rules self-protection warning: {msg}\n" + (failure or ""))
        return 0
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if tool_name not in SHELL_TOOLS or not isinstance(command, str):
        return 0
    decision, rules = decide(command, cwd=cwd)
    if decision is None:
        return 0
    protect_hits = [msg for rule, msg in rules if rule == SELF_PROTECT_RULE and msg]
    suppress = "<suppressed: protected path write>" if protect_hits else None
    failure = log(path, harness, data, decision, rules, command, suppress_command=suppress)
    if decision != "refused":
        for message in protect_hits:
            stderr.write(f"House Rules self-protection warning: {message}\n")
        if failure:
            stderr.write(failure)
        return 0
    build_rules = [(rule, msg) for rule, msg in rules if rule != SELF_PROTECT_RULE]
    stderr.write("House Rules build-command hook refused this command before it ran: it runs across every crate, "
                 "and local runs stay targeted (rules/delivery.md §Verification); CI runs the full suite.\n" +
                 "".join(f"- {rule}: {message}\n" for rule, message in build_rules) +
                 "".join(f"House Rules self-protection warning: {message}\n" for message in protect_hits) +
                 "Run a targeted command instead (pass `-p <crate>` with a test-name filter for tests, or "
                 "`-p <crate>` with one target such as `--lib` for clippy, keeping the repository's "
                 "applicable profile, including `--release`, `--profile`, or the implicit default).\n" + (failure or ""))
    return BLOCK


def main(argv=None, stdin=sys.stdin, stderr=sys.stderr):
    argv = sys.argv[1:] if argv is None else argv
    if not (argv[:1] in ([product] for product in PRODUCTS) and
            (len(argv) == 1 or (len(argv) == 3 and argv[1] == "--log" and Path(argv[2]).is_absolute()))):
        stderr.write("usage: build_hook.py <claude|codex> [--log ABSOLUTE-PATH]   (the hook input on standard input)\n")
        return findings.INPUT_ERROR
    path = Path(argv[2]) if len(argv) == 3 else default_log()
    try:
        data = json.loads(stdin.read())
    except (OSError, UnicodeDecodeError, ValueError) as error:
        stderr.write(f"House Rules build-command hook: the hook input is not JSON: {error}\n")
        return findings.INPUT_ERROR
    if not isinstance(data, dict):
        stderr.write("House Rules build-command hook: the hook input is not a JSON object\n")
        return findings.INPUT_ERROR
    return pre_tool_use(argv[0], path, data, stderr)


if __name__ == "__main__":
    sys.exit(main())
