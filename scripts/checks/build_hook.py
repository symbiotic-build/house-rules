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
logged as <redacted> as a whole, because the word that holds a secret cannot be told apart reliably. The log is PATH, else $XDG_STATE_HOME/house-rules/build-hook.jsonl, else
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
PROTECTED_PATH = re.compile(
    r"(?:^|/)\.house-rules(?:/|$)"
    r"|(?:^|/)mcp-skills\.lock$"
    r"|(?:^|/)beacon\.lock$"
    r"|(?:^|/)\.claude/settings(?:\.local)?\.json$"
    r"|(?:^|/)\.claude\.json$"
    r"|(?:^|/)\.codex[^/]*/hooks\.json$"
    r"|(?:^|/)\.codex[^/]*/config\.toml$"
    r"|(?:^|/)\.kimi-code/config\.toml$"
    r"|(?:^|/)\.gemini/(?:config|antigravity)/mcp_config\.json$"
    r"|(?:^|/)mcp_config\.json$"
    r"|(?:^|/)\.mcp\.json$"
)
MUTATING_COMMANDS = {"rm", "mv", "cp", "chmod", "chown", "ln", "touch", "truncate", "tee", "install", "dd", "patch"}
GIT_MUTATING = {"checkout", "restore", "apply", "reset", "rm", "mv"}
REDIR_TARGET = re.compile(r"(?:>>?|>\|)\s*([^\s;&|()<>]+)")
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


def _is_protected_path(token):
    cleaned = token.strip("'\"")
    if cleaned.startswith("of="):
        cleaned = cleaned[3:]
    if cleaned.startswith("~"):
        cleaned = str(Path.home()) + cleaned[1:]
    cleaned = cleaned.replace("$HOME", str(Path.home())).replace("${HOME}", str(Path.home()))
    return bool(PROTECTED_PATH.search(cleaned))


def _self_protection_hits(command):
    """Return protected paths mutated by shell redirections or mutating commands."""
    hits = []
    for match in REDIR_TARGET.finditer(command):
        if _is_protected_path(match.group(1)):
            hits.append(match.group(1).strip("'\""))
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            commands = build_command.split_commands(command)
    except SystemExit:
        commands = []
    for _, tokens in commands:
        cmd = build_command.unwrap(tokens)
        if not cmd:
            continue
        name = Path(cmd[0]).name
        args = cmd[1:]
        if name in build_command.SHELLS:
            script = build_command.shell_script(args)
            if script:
                hits.extend(_self_protection_hits(script))
            continue
        mutates = (
            name in MUTATING_COMMANDS
            or (name in ("sed", "perl") and any(a == "-i" or a.startswith("-i") for a in args))
            or (name == "git" and bool(args) and args[0] in GIT_MUTATING)
            or ((name.startswith("python") or name == "node") and any(a in ("-c", "-e") for a in args))
        )
        if not mutates:
            continue
        if name == "cp":
            non_flags = [a for a in args if not a.startswith("-")]
            targets = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-t", "--target-directory")]
            targets.extend(non_flags[-1:] if non_flags and not targets else [])
        else:
            targets = args
        for arg in targets:
            if _is_protected_path(arg):
                hits.append(arg.strip("'\""))
    return list(dict.fromkeys(hits))


def decide(command):
    """(decision, [(rule, message)]): decision is refused, warned, unsure, or None for a command that matched no rule."""
    protect = _self_protection_hits(command)
    protect_rules = [(SELF_PROTECT_RULE, f"command modifies protected House Rules/hook/lockfile path: {', '.join(protect)}")] if protect else []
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
    return "refused", [(item["rule"], item["message"]) for item in clear]


def log(path, harness, data, decision, rules, command):
    """Append one JSON line per rule; returns the error text when the log cannot be written, else None."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    session = data.get("session_id") if isinstance(data.get("session_id"), str) else None
    folder = data.get("cwd") if isinstance(data.get("cwd"), str) else os.getcwd()
    lines = "".join(json.dumps({"time": stamp, "harness": harness, **({"session_id": session} if session else {}),
                                "cwd": folder, "decision": decision, "rule": rule, "command": redact(command)},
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
    if tool_name in EDIT_TOOLS and isinstance(tool_input, dict):
        file_path = tool_input.get("file_path")
        if isinstance(file_path, str) and _is_protected_path(file_path):
            msg = f"edit targets protected House Rules/hook/lockfile path: {file_path}"
            failure = log(path, harness, data, "warned", [(SELF_PROTECT_RULE, msg)], f"{tool_name} {file_path}")
            stderr.write(f"House Rules self-protection warning: {msg}\n" + (failure or ""))
        return 0
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if tool_name not in SHELL_TOOLS or not isinstance(command, str):
        return 0
    decision, rules = decide(command)
    if decision is None:
        return 0
    failure = log(path, harness, data, decision, rules, command)
    if decision != "refused":
        for rule, message in rules:
            if rule == SELF_PROTECT_RULE and message:
                stderr.write(f"House Rules self-protection warning: {message}\n")
        if failure:
            stderr.write(failure)
        return 0
    stderr.write("House Rules build-command hook refused this command before it ran: it runs across every crate, "
                 "and local runs stay targeted (rules/delivery.md §Verification); CI runs the full suite.\n" +
                 "".join(f"- {rule}: {message}\n" for rule, message in rules) +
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
