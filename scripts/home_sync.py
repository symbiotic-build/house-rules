#!/usr/bin/env python3
"""Reconcile agent homes (skills, managed instruction blocks, and hooks) for `house-rules`."""

import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
import sys
import time

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None


MARKERS = re.compile(r"<!-- (house-rules|forge|groundwork):(begin|end) -->")
KIMI_MARKERS = re.compile(
    r"(?m)^# house-rules:begin\n.*?^# house-rules:end\n?",
    re.S,
)
PYTHON = re.compile(r"python([0-9]+(\.[0-9]+)*t?)?(\.exe)?")
BUILD_HOOK_KEYS = ("BUILD_HOOK", "BUILD_HOOK_LOG")
HOOK_FILES = {"CLAUDE_CONFIG_DIR": ("settings.json", "claude"), "CODEX_HOME": ("hooks.json", "codex")}


def _status(path, *, follow_symlinks=True):
    try:
        return path.stat() if follow_symlinks else path.lstat()
    except FileNotFoundError:
        return None


def is_dir(path):
    info = _status(path)
    return info is not None and stat.S_ISDIR(info.st_mode)


def is_file(path):
    info = _status(path)
    return info is not None and stat.S_ISREG(info.st_mode)


def is_link(path):
    info = _status(path, follow_symlinks=False)
    return info is not None and stat.S_ISLNK(info.st_mode)


def present(path):
    return _status(path, follow_symlinks=False) is not None


def children(path):
    with os.scandir(path) as entries:
        return sorted(Path(entry.path) for entry in entries)


def load_session_context(lib_dir):
    path = Path(lib_dir) / "session_context.py"
    if not is_file(path):
        raise ValueError(f"installed session_context.py is missing: {path}")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("house_rules_session_context", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def custom_file(custom_root, fallback_root, relative):
    for base in (custom_root, Path(fallback_root) / "custom" if fallback_root else None):
        if base is not None:
            candidate = Path(base) / relative
            if present(candidate):
                return candidate
    return None


def sync_env(custom_root, fallback_root=None):
    config = custom_file(custom_root, fallback_root, "sync.env")
    result = []
    if config is not None:
        for number, line in enumerate(config.read_text(encoding="utf-8").splitlines(), 1):
            tokens = shlex.split(line, comments=True)
            if not tokens:
                continue
            if len(tokens) != 1 or "=" not in tokens[0]:
                raise ValueError(f"{config}:{number}: expected KEY=path")
            result.append((f"{config}:{number}", *tokens[0].split("=", 1)))
    return result


def build_hook_settings(custom_root, fallback_root=None):
    on, log = True, None
    for where, key, value in sync_env(custom_root, fallback_root):
        if key == "BUILD_HOOK":
            if value not in ("on", "off"):
                raise ValueError(f"{where}: BUILD_HOOK must be on or off, not {value!r}")
            on = value == "on"
        elif key == "BUILD_HOOK_LOG":
            expanded = Path(value).expanduser()
            if not expanded.is_absolute():
                raise ValueError(f"{where}: BUILD_HOOK_LOG must be an absolute path, not {value!r}")
            log = str(expanded)
    return on, log


def receipts(custom_root, fallback_root=None, config_dir=None):
    dirs = [d for d in (custom_file(custom_root, fallback_root, "installations"), Path(config_dir) / "installations" if config_dir else None) if d is not None and is_dir(d)]
    result, seen = [], set()
    for directory in dirs:
        for path in children(directory):
            if path.suffix != ".json" or path.name.startswith("sync-") or str(path.resolve()) in seen:
                continue
            seen.add(str(path.resolve()))
            receipt = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(receipt, dict):
                raise ValueError(f"receipt must be an object: {path}")
            result.append((path, receipt))
    return result


def saved_checkout_root(config_dir, custom_root=None):
    for _, receipt in reversed(receipts(custom_root, None, config_dir)):
        val = receipt.get("checkout_root")
        if isinstance(val, str) and Path(val).is_dir():
            return Path(val)
    return None


def replaced_hooks(custom_root, fallback_root=None, config_dir=None):
    commands = set()
    for path, receipt in receipts(custom_root, fallback_root, config_dir):
        listed = receipt.get("replaced_hooks", [])
        if not isinstance(listed, list) or any(not isinstance(value, str) or not value for value in listed):
            raise ValueError(f"invalid receipt replaced_hooks: {path}")
        commands.update(listed)
    return commands


def ownership_roots(default_link, custom_root, fallback_root=None, home=None, config_dir=None, extra_roots=()):
    """Collect literal and resolved roots whose skill links and hooks belong to House Rules."""
    roots = {str(default_link), *(str(r) for r in extra_roots if r)}
    if default_link.exists():
        roots.add(str(default_link.resolve()))
    for r in (fallback_root, *extra_roots):
        if r is not None:
            roots.add(str(r))
            if Path(r).exists():
                roots.add(str(Path(r).resolve()))
    if home is not None:
        roots.add(str(Path(home) / ".cache" / "house-rules" / "default"))
        roots.add(str(Path(home) / ".house-rules" / "default"))
    for path, receipt in receipts(custom_root, fallback_root, config_dir):
        previous = receipt.get("previous_roots", [])
        if not isinstance(previous, list):
            raise ValueError(f"invalid receipt roots: {path}")
        recorded = [receipt.get("source_root", str(default_link)), *previous]
        if any(not isinstance(value, str) or not Path(value).is_absolute() for value in recorded):
            raise ValueError(f"invalid receipt roots: {path}")
        roots.update(recorded)
    return roots


def skill_ownership_dirs(default_link, custom_root, fallback_root=None, home=None, config_dir=None, extra_roots=()):
    """All `skills/` parent directories that mark a symlink as House-Rules-owned."""
    dirs = {str(Path(root) / "skills") for root in ownership_roots(default_link, custom_root, fallback_root, home, config_dir, extra_roots)}
    for base in (
        custom_root,
        Path(fallback_root) / "custom" if fallback_root else None,
        Path(home) / ".config" / "house-rules" / "custom" if home else None,
        Path(home) / ".house-rules" / "custom" if home else None,
    ):
        if base is None:
            continue
        base_path = Path(base)
        dirs.add(str(base_path / "skills"))
        if base_path.exists():
            dirs.add(str(base_path.resolve() / "skills"))
    return dirs


def is_owned_skill_link(dest, skill_name, allowed_skill_dirs):
    if not is_link(dest):
        return False
    raw = Path(os.readlink(dest))
    if raw.name != skill_name:
        return False
    parent = (dest.parent / raw).parent if not raw.is_absolute() else raw.parent
    candidates = {os.path.abspath(str(parent))}
    if parent.exists():
        candidates.add(str(parent.resolve()))
    return bool(candidates & allowed_skill_dirs)


def discover_homes(custom_root, fallback_root, home):
    """Discover active agent homes (Claude Code, Codex, Kimi Code, Antigravity)."""
    defaults = {
        "CLAUDE_CONFIG_DIR": Path(os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude")),
        "CODEX_HOME": Path(os.environ.get("CODEX_HOME", home / ".codex")),
        "KIMI_CODE_HOME": Path(os.environ.get("KIMI_CODE_HOME", home / ".kimi-code")),
        "ANTIGRAVITY_CONFIG_DIR": Path(os.environ.get("ANTIGRAVITY_CONFIG_DIR", home / ".gemini" / "config")),
    }
    selected = []
    for key, path in defaults.items():
        if key in os.environ and (not path.is_absolute() or not is_dir(path)):
            raise ValueError(f"{key} must be an existing absolute directory")
        if present(path) and not is_dir(path):
            raise ValueError(f"{key} default home is not a directory: {path}")
        if is_dir(path):
            selected.append((key, path.absolute()))
    for where, key, value in sync_env(custom_root, fallback_root):
        if key in BUILD_HOOK_KEYS:
            continue
        if key not in defaults or not value:
            raise ValueError(f"{where}: unknown key or empty home")
        path = Path(value).expanduser()
        if not path.is_absolute() or not is_dir(path):
            raise ValueError(f"{where}: home must be an existing absolute directory")
        selected.append((key, path))
    for key, path in selected:
        if not path.is_absolute():
            raise ValueError(f"{key} must be an absolute directory")
        if key == "CODEX_HOME" and not any(is_file(path / name) for name in ("config.toml", "auth.json")):
            raise ValueError(f"not a Codex home (no config.toml or auth.json): {path}")
    return list(dict.fromkeys(selected))


def protected_paths(selected):
    return [(path / "skills/.system").resolve() for key, path in selected if key == "CODEX_HOME"]


def check_protected(path, selected):
    resolved = path.resolve()
    if any(resolved == system or system in resolved.parents for system in protected_paths(selected)):
        raise ValueError(f"path aliases protected Codex .system content: {path}")


def skill_destinations(selected, home):
    """Return (install_dirs, shadow_dirs) for House Rules skill symlinks."""
    install_dirs, shadow_dirs = set(), set()
    for key, product_home in selected:
        if key == "CLAUDE_CONFIG_DIR":
            install_dirs.add(product_home / "skills")
        elif key in ("CODEX_HOME", "KIMI_CODE_HOME"):
            install_dirs.add(home / ".agents" / "skills")
            shadow_dirs.add(product_home / "skills")
        elif key == "ANTIGRAVITY_CONFIG_DIR":
            install_dirs.add(home / ".agents" / "skills")
    return sorted(install_dirs), sorted(shadow_dirs - install_dirs)


def _legacy_codex_roots(config_dir, home):
    mapping = {}
    for path in (Path(config_dir) / "codex-plugin-links.json" if config_dir else None, Path(home) / ".config/house-rules/codex-plugin-links.json" if home else None):
        if path and is_file(path):
            for dest, roots in (json.loads(path.read_text(encoding="utf-8")).items() if is_file(path) else ()):
                bucket = mapping.setdefault(str(Path(dest).resolve()) if Path(dest).exists() else os.path.abspath(dest), set())
                for r in (roots if isinstance(roots, list) else ()):
                    bucket.update({os.path.abspath(r), *([str(Path(r).resolve())] if Path(r).exists() else [])})
    return mapping


def discover_skills(default_link, custom_root=None, *, public_source=None, custom_source=None, include_custom=True):
    """Collect public and optional custom skills with literal (non-resolved) link targets.

    Returns (skills, overrides) where skills maps skill_name -> literal Path and overrides
    maps skill_name -> shadowed public Path when a custom skill replaces a same-name public skill.
    """
    skills = {}
    overrides = {}
    public_dir, pub_scan = Path(default_link) / "skills", Path(public_source or default_link) / "skills"
    if is_dir(pub_scan):
        for entry in children(pub_scan):
            if is_dir(entry) and is_file(entry / "SKILL.md"):
                if entry.name == ".system":
                    raise ValueError(".system is reserved; cannot install a House Rules skill there")
                skills[entry.name] = public_dir / entry.name
    if include_custom and custom_root is not None:
        custom_dir, cust_scan = Path(custom_root) / "skills", Path(custom_source or custom_root) / "skills"
        if is_dir(cust_scan):
            for entry in children(cust_scan):
                if is_dir(entry) and is_file(entry / "SKILL.md"):
                    if entry.name == ".system":
                        raise ValueError(".system is reserved; cannot install a House Rules skill there")
                    if entry.name in skills:
                        overrides[entry.name] = skills[entry.name]
                    skills[entry.name] = custom_dir / entry.name
    return dict(sorted(skills.items())), dict(sorted(overrides.items()))


def reconcile_skills(skills, destinations, shadow_dirs, allowed_skill_dirs, selected,
                     *, per_dest_dirs=None, dry_run=False, check_only=False, emit=None):
    """Create, update, or prune House-Rules-owned skill symlinks without touching foreign entries."""
    linked, removed, unchanged, conflicts, prev_targets, _emit = [], [], [], [], {}, emit or (lambda *_: None)
    owned_for = lambda f: allowed_skill_dirs | (per_dest_dirs or {}).get(str(f.resolve()) if f.exists() else os.path.abspath(str(f)), set())
    for folder in destinations:
        check_protected(folder, selected)
        owned_dirs = owned_for(folder)
        if not dry_run and not check_only:
            folder.mkdir(parents=True, exist_ok=True)
        existing = {entry.name: entry for entry in children(folder)} if present(folder) else {}
        for name in sorted(set(skills) | set(existing)):
            if name == ".system":
                continue
            dest = folder / name
            exists = name in existing
            ours = exists and is_owned_skill_link(dest, name, owned_dirs)
            if name in skills:
                wanted = str(skills[name])
                if exists and not ours:
                    conflicts.append(f"same-name skill conflict (not owned by House Rules): {dest}")
                elif is_link(dest) and os.readlink(dest) == wanted:
                    unchanged.append(str(dest))
                else:
                    prev_targets[str(dest)] = os.readlink(dest) if is_link(dest) else None
                    if not dry_run and not check_only:
                        tmp = folder / f".{name}.{secrets.token_hex(6)}"
                        os.symlink(wanted, tmp)
                        try:
                            os.replace(tmp, dest)
                        except BaseException:
                            if os.path.lexists(tmp):
                                os.unlink(tmp)
                            raise
                    linked.append((str(dest), wanted))
                    _emit("link", (str(dest), wanted, prev_targets[str(dest)]))
            elif ours:
                prev_targets[str(dest)] = os.readlink(dest)
                if not dry_run and not check_only:
                    os.unlink(dest)
                removed.append(str(dest))
                _emit("remove", (str(dest), prev_targets[str(dest)]))
    for folder in shadow_dirs:
        if not present(folder):
            continue
        check_protected(folder, selected)
        owned_dirs = owned_for(folder)
        for entry in children(folder):
            if entry.name == ".system":
                continue
            if is_owned_skill_link(entry, entry.name, owned_dirs):
                prev_targets[str(entry)] = os.readlink(entry)
                if not dry_run and not check_only:
                    os.unlink(entry)
                removed.append(str(entry))
                _emit("remove", (str(entry), prev_targets[str(entry)]))
            elif entry.name in skills:
                conflicts.append(f"same-name shadowing skill conflict: {entry}")
    return {"linked": linked, "removed": removed, "unchanged": unchanged, "conflicts": conflicts, "previous": prev_targets}


def managed_block_template(default_link, custom_root=None, *, public_source=None, hooked=False):
    text = (Path(public_source or default_link) / "INSTALL-AGENTS.md").read_text(encoding="utf-8")
    match = re.search(r"```markdown\n(.*?)\n\s*```", text, re.S)
    if not match:
        raise ValueError("managed block template is missing in INSTALL-AGENTS.md")
    block = "\n".join(line.removeprefix("   ") for line in match.group(1).splitlines())
    if not block.startswith("<!-- house-rules:begin -->") or not block.endswith("<!-- house-rules:end -->"):
        raise ValueError("invalid managed block template in INSTALL-AGENTS.md")
    if hooked:
        block = block.replace(
            "At session start and after every context compaction or reset, read `<HOUSE_RULES_ROOT>/INDEX.md`.",
            "At session start and after every context compaction or reset, follow the repository's resolved rules from session context and run `house-rules path` for repository-specific files; when session context is absent, read `<HOUSE_RULES_ROOT>/INDEX.md`.",
        )
        block = block.replace("`<HOUSE_RULES_ROOT>/STRUCTURE.md`", "`STRUCTURE.md` via `house-rules path` (or `<HOUSE_RULES_ROOT>/STRUCTURE.md` when session context is absent)")
        block = block.replace("`<HOUSE_RULES_ROOT>/rules/writing.md`", "`rules/writing.md` via `house-rules path` (or `<HOUSE_RULES_ROOT>/rules/writing.md` when session context is absent)")
    if custom_root is not None:
        block = block.replace("<HOUSE_RULES_ROOT>/custom/INDEX.md", str(Path(custom_root) / "INDEX.md"))
    return block.replace("<HOUSE_RULES_ROOT>", str(default_link))


def instruction_targets(selected):
    targets = []
    for key, product_home in selected:
        if key == "CLAUDE_CONFIG_DIR":
            targets.append(product_home / "CLAUDE.md")
        elif key == "CODEX_HOME":
            override = product_home / "AGENTS.override.md"
            targets.append(override if present(override) else product_home / "AGENTS.md")
        elif key == "KIMI_CODE_HOME":
            targets.append(product_home / "AGENTS.md")
        elif key == "ANTIGRAVITY_CONFIG_DIR":
            targets.append(product_home / "GEMINI.md")
    return sorted(set(targets))


def backup_copy(path, data, mode):
    stamp = time.strftime("%Y%m%dT%H%M%S")
    for number in range(1000):
        backup = path.with_name(f"{path.name}.house-rules-backup-{stamp}" + (f"-{number}" if number else ""))
        try:
            handle = os.open(str(backup), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode & 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
        except BaseException:
            if os.path.lexists(backup):
                os.unlink(backup)
            raise
        return backup
    raise ValueError(f"no free backup name beside {path}")


def atomic_write(path, new_text, *, mode=0o644, backup=True):
    """Write `new_text` atomically, resolving symlink targets and creating a timestamped backup."""
    target = path.resolve() if is_link(path) else path
    old_bytes = target.read_bytes() if present(target) else None
    new_bytes = new_text.encode("utf-8")
    if old_bytes == new_bytes:
        return None
    file_mode = stat.S_IMODE(target.stat().st_mode) if old_bytes is not None else mode
    backup_path = backup_copy(target, old_bytes, file_mode) if (backup and old_bytes is not None) else None
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(6)}")
    handle = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, file_mode)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(new_bytes)
        os.chmod(tmp, file_mode)
        os.replace(tmp, target)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
    return backup_path


def planned_backup(path):
    target = path.resolve() if is_link(path) else path
    return target.with_name(f"{target.name}.house-rules-backup-<timestamp>") if present(target) else None


def reconcile_blocks(default_link, selected, *, custom_root=None, public_source=None, dry_run=False, check_only=False, emit=None):
    blocks = {h: managed_block_template(default_link, custom_root=custom_root, public_source=public_source, hooked=h) for h in (True, False)}
    updated, unchanged, findings = [], [], []
    for path in instruction_targets(selected):
        block = blocks[path.name != "GEMINI.md"]
        if is_link(path) and not is_file(path):
            findings.append(f"instruction symlink has no regular target: {path}")
            continue
        check_protected(path, selected)
        text = path.read_text(encoding="utf-8") if present(path) else ""
        markers = list(MARKERS.finditer(text))
        if not markers:
            if check_only:
                findings.append(f"missing block: {path}")
                continue
            new_text = (text.rstrip("\n") + "\n\n" + block + "\n") if text.strip() else (block + "\n")
        elif (len(markers) != 2 or markers[0].group(2) != "begin" or
              markers[1].group(2) != "end" or markers[0].group(1) != markers[1].group(1)):
            findings.append(f"malformed or multiple managed blocks: {path}")
            continue
        elif text[markers[0].start():markers[1].end()] == block:
            unchanged.append(str(path))
            continue
        else:
            if check_only:
                findings.append(f"stale block: {path}")
                continue
            new_text = text[:markers[0].start()] + block + text[markers[1].end():]
        backup_path = planned_backup(path) if dry_run else atomic_write(path, new_text)
        updated.append((str(path), str(backup_path) if backup_path else None))
        (emit or (lambda *_: None))("block", updated[-1])
    return {"updated": updated, "unchanged": unchanged, "findings": findings}


def _session_args(args):
    return args in (["codex"], ["approved"], ["approved", "codex"], ["supply-chain"], ["supply-chain", "codex"]) or (
        len(args) == 2 and args[0] == "claude" and args[1].isdigit())


def _build_args(args):
    return args[:1] in (["claude"], ["codex"]) and (
        len(args) == 1 or (len(args) == 3 and args[1] == "--log"))


def _exec_form(tokens, script="scripts/session_context.py"):
    return (len(tokens) >= 5 and Path(tokens[0]).name == "house-rules" and Path(tokens[0]).is_absolute()
            and tokens[1:4] == ["exec", "--hook", script])


def _same_file(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _session_owner(handler, scripts, replaced, python):
    cmd = handler.get("command") if isinstance(handler, dict) else None
    if not isinstance(cmd, str):
        return None
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = []
    if len(tokens) in (4, 5) and tokens[1] == "-I" and tokens[2] in scripts and _session_args(tokens[3:]) and (
            PYTHON.fullmatch(Path(tokens[0]).name) or _same_file(tokens[0], python)):
        return "ours"
    if _exec_form(tokens) and _session_args(tokens[4:]):
        return "ours"
    return "replaced" if cmd in replaced else None


def _build_owner(handler, scripts, generator, python):
    cmd = handler.get("command") if isinstance(handler, dict) else None
    try:
        tokens = shlex.split(cmd) if isinstance(cmd, str) else []
    except ValueError:
        tokens = []
    if len(tokens) >= 4 and tokens[1] == "-I" and tokens[2] in scripts and _build_args(tokens[3:]):
        return bool(PYTHON.fullmatch(Path(tokens[0]).name) or _same_file(tokens[0], python))
    return _exec_form(tokens, generator.BUILD_HOOK) and _build_args(tokens[4:])


def _snake(event):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()


def _install_json_hooks(path, expected, owners, generator, *, dry_run=False):
    raw = path.read_bytes() if present(path) else None
    settings = json.loads(raw.decode("utf-8")) if raw is not None else {}
    if not isinstance(settings, dict):
        raise ValueError(f"hook file is not a JSON object: {path}")
    modified, changed = generator.merge_json_hook_events(settings, expected, owners, path)
    if not modified:
        return None, False, []
    backup_path = planned_backup(path) if dry_run else atomic_write(path, json.dumps(settings, indent=2) + "\n", mode=0o600)
    return backup_path, True, changed


def _render_kimi_block(entry):
    return (
        "# house-rules:begin\n"
        "[[hooks]]\n"
        f"event = {json.dumps(entry['event'])}\n"
        f"command = {json.dumps(entry['command'])}\n"
        f"timeout = {entry['timeout']}\n"
        "# house-rules:end\n"
    )


def _safe_split(command):
    if not isinstance(command, str):
        return []
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _toml_val(v):
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, list): return "[" + ", ".join(_toml_val(x) for x in v) + "]"
    if isinstance(v, dict): return "{ " + ", ".join(f"{json.dumps(k, ensure_ascii=False)} = {_toml_val(x)}" for k, x in v.items()) + " }"
    return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v)


def _skip_toml_str(text, i):
    for q in ('"""', "'''"):
        if text.startswith(q, i):
            i += 3
            while i < len(text):
                if q == '"""' and text[i] == "\\":
                    i += 2; continue
                if text.startswith(q, i):
                    end = i + 3
                    while end < len(text) and text[end] == q[0] and end - i < 5:
                        end += 1
                    return end
                i += 1
            return len(text)
    q, i = text[i], i + 1
    while i < len(text):
        if q == '"' and text[i] == "\\":
            i += 2; continue
        if text[i] == q:
            return i + 1
        i += 1
    return len(text)


def _find_inline_hooks(text):
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if text[i] == "#":
            i = text.find("\n", i); i = n if i < 0 else i + 1; continue
        if text[i] == "[":
            return None  # reached first [table] / [[array]] header; no top-level hooks key
        start = i
        if text[i] in ('"', "'"):
            k_end = _skip_toml_str(text, i)
        else:
            km = re.match(r"[A-Za-z0-9_-]+", text[i:])
            k_end = i + km.end() if km else i
        eq = re.match(r"[ \t]*=[ \t]*\[", text[k_end:]) if k_end > start else None
        is_hooks_key = False
        if eq and tomllib is not None:
            with contextlib.suppress(tomllib.TOMLDecodeError):
                is_hooks_key = list(tomllib.loads(f"{text[start:k_end]} = 1").keys()) == ["hooks"]
        if is_hooks_key:
            j, depth = k_end + eq.end() - 1, 0
            while j < n:
                ch = text[j]
                if ch in ('"', "'"):
                    j = _skip_toml_str(text, j); continue
                if ch == "#":
                    j = text.find("\n", j); j = n if j < 0 else j + 1; continue
                if ch == "[": depth += 1
                elif ch == "]":
                    depth -= 1
                    if depth == 0:
                        end = text.find("\n", j + 1)
                        return start, (end + 1 if end >= 0 else n)
                j += 1
            return None
        while i < n and text[i] != "\n":
            if text[i] == "#":
                i = text.find("\n", i); i = n if i < 0 else i + 1; break
            i = _skip_toml_str(text, i) if text[i] in ('"', "'") else i + 1
    return None


def _is_ours_kimi(t, scripts):
    tok = _safe_split(t.get("command") if isinstance(t, dict) else None)
    return (len(tok) >= 3 and tok[1] == "-I" and tok[2] in scripts) or _exec_form(tok)


def _install_kimi_hook(path, expected_entry, scripts, *, dry_run=False):
    if tomllib is None:
        return None, False, f"cannot update Kimi hook without Python 3.11+ TOML validator: {path}"
    text = path.read_text(encoding="utf-8") if present(path) else ""
    try:
        tables = (tomllib.loads(text) if text.strip() else {}).get("hooks")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        return None, False, f"unreadable Kimi config {path}: {error}"
    tables = tables if isinstance(tables, list) else []
    ours, foreign = [t for t in tables if _is_ours_kimi(t, scripts)], [t for t in tables if not _is_ours_kimi(t, scripts)]
    if ours == [expected_entry]:
        return None, False, None
    block = _render_kimi_block(expected_entry)
    inline = _find_inline_hooks(text)
    if inline:
        ftxt = "\n\n".join("[[hooks]]\n" + "\n".join(f"{k} = {_toml_val(v)}" for k, v in t.items()) for t in foreign)
        new_text = "\n\n".join(p for p in ((text[:inline[0]] + text[inline[1]:]).rstrip("\n"), ftxt, block.rstrip("\n")) if p) + "\n"
    else:
        working = KIMI_MARKERS.sub("", text)
        for m in reversed(list(re.finditer(r"(?m)^[ \t]*\[\[hooks\]\][ \t]*\n", working))):
            nxt = re.search(r"(?m)^\s*\[", working[m.end():])
            end = m.end() + nxt.start() if nxt else len(working)
            with contextlib.suppress(tomllib.TOMLDecodeError):
                ch = tomllib.loads(working[m.start():end]).get("hooks", [])
                if len(ch) == 1 and _is_ours_kimi(ch[0], scripts):
                    working = working[:m.start()] + working[end:]
        new_text = (working.rstrip("\n") + "\n\n" + block) if working.strip() else block
    try:
        val = tomllib.loads(new_text).get("hooks", [])
    except tomllib.TOMLDecodeError as error:
        return None, False, f"refusing to write invalid Kimi TOML for {path}: {error}"
    if [t for t in val if not _is_ours_kimi(t, scripts)] != foreign or [t for t in val if _is_ours_kimi(t, scripts)] != [expected_entry]:
        return None, False, f"Kimi TOML validation mismatch for {path}; file left unchanged"
    backup_path = planned_backup(path) if dry_run else atomic_write(path, new_text, mode=0o600)
    return backup_path, True, None


def reconcile_hooks(default_link, custom_root, fallback_root, selected, command_path, python_exe, home,
                    *, config_dir=None, lib_dir=None, public_source=None, custom_index=None, extra_roots=(), dry_run=False, check_only=False, emit=None):
    """Install or verify Claude Code, Codex, and Kimi hooks running via `house-rules exec --hook`."""
    generator = load_session_context(lib_dir or Path(__file__).resolve().parent)
    roots = ownership_roots(default_link, custom_root, fallback_root, home, config_dir, extra_roots) | {str(Path(home) / ".house-rules/cache/default")}
    scripts = {str(Path(r) / "scripts/session_context.py") for r in roots}
    build_scripts = {str(Path(r) / generator.BUILD_HOOK) for r in roots}
    replaced = replaced_hooks(custom_root, fallback_root, config_dir)
    on, log = build_hook_settings(custom_root, fallback_root)
    owners = {
        "SessionStart": lambda h: _session_owner(h, scripts, replaced, python_exe) is not None,
        generator.BUILD_EVENT: lambda h: _build_owner(h, build_scripts, generator, python_exe)
        or (isinstance(h, dict) and h.get("command") in replaced),
    }
    registered, trust_keys, findings = [], [], []
    for key, product_home in selected:
        if key in HOOK_FILES:
            filename, product = HOOK_FILES[key]
            path = product_home / filename
            check_protected(path, selected)
            expected = {
                "SessionStart": generator.hooks(product, python_exe, default_link, command_path),
                generator.BUILD_EVENT: generator.build_hook(product, python_exe, default_link, command_path, log=log)
                if on else None,
            }
            if check_only:
                raw = path.read_bytes() if present(path) else b"{}"
                try:
                    settings = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as error:
                    findings.append(f"unreadable hook file {path}: {error}")
                    continue
                hooks_map = settings.get("hooks", {}) if isinstance(settings, dict) else {}
                for event, wanted_entry in expected.items():
                    entries = hooks_map.get(event, []) if isinstance(hooks_map, dict) else []
                    owned = [e for e in entries if isinstance(e, dict) and isinstance(e.get("hooks"), list)
                             and any(owners[event](h) for h in e["hooks"])]
                    wanted = [wanted_entry] if wanted_entry is not None else []
                    if owned != wanted:
                        findings.append(f"stale or missing {event} hook (run `house-rules install`): {path}")
                continue
            try:
                backup_path, modified, changed = _install_json_hooks(path, expected, owners, generator, dry_run=dry_run)
            except (OSError, ValueError) as error:
                raise ValueError(f"{path}: {error}") from error
            if modified:
                registered.append((str(path), str(backup_path) if backup_path else None))
                (emit or (lambda *_: None))("hook", registered[-1])
                if product == "codex":
                    for event, idx, n in changed:
                        trust_keys.append(f"{path}:{_snake(event)}:{idx}:{n}")
                        (emit or (lambda *_: None))("trust", trust_keys[-1])
        elif key == "KIMI_CODE_HOME":
            path = product_home / "config.toml"
            expected_entry = generator.hooks("kimi", python_exe, default_link, command_path)["hooks"][0]
            if check_only:
                if tomllib is None:
                    findings.append(f"cannot check Kimi hook without Python 3.11+: {path}")
                    continue
                try:
                    parsed = tomllib.loads(path.read_text(encoding="utf-8")) if present(path) else {}
                except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
                    findings.append(f"unreadable Kimi config {path}: {error}")
                    continue
                tables = parsed.get("hooks") if isinstance(parsed.get("hooks"), list) else []
                ours = [t for t in tables if isinstance(t, dict) and _exec_form(_safe_split(t.get("command")))]
                if ours != [expected_entry]:
                    findings.append(f"stale or missing Kimi hook (run `house-rules install`): {path}")
                continue
            backup_path, changed, conflict = _install_kimi_hook(path, expected_entry, scripts, dry_run=dry_run)
            if conflict:
                findings.append(conflict)
            elif changed:
                registered.append((str(path), str(backup_path) if backup_path else None))
                (emit or (lambda *_: None))("hook", registered[-1])
    ctx_failures = []
    rev_id, packed, too_long = generator.parts(Path(public_source or default_link).resolve(), ctx_failures, custom_index=custom_index)
    findings.extend(f"missing or unreadable required context file: {m}" for m in ctx_failures)
    if len(packed) > generator.SLOTS:
        findings.append(f"session context needs {len(packed)} parts; the hook registers {generator.SLOTS}")
    for name, heading in too_long:
        findings.append(f"session context section too long for one part: {name}, heading \"{heading}\"")
    return {"registered": registered, "trust_keys": trust_keys, "findings": findings, "source_revision": rev_id}


def _home_prefixes(key, home_str, user_home):
    p = [home_str.rstrip("/") + "/"]
    if key != "CLAUDE_CONFIG_DIR":
        p.append(str(Path(user_home) / ".agents/skills").rstrip("/") + "/")
    return tuple(p)


def write_install_receipts(config_dir, default_link, custom_root, report, *, checkout_root=None, extra_roots=(), user_home=None, dry_run=False):
    inst_dir, uhome, written = Path(config_dir) / "installations", Path(user_home or Path.home()), []
    for key, home_str in report["homes"]:
        hid = hashlib.sha256(os.path.abspath(home_str).encode("utf-8")).hexdigest()[:12]
        path = inst_dir / f"{key.lower()}-{hid}.json"
        written.append(path)
        if dry_run:
            continue
        prior = json.loads(path.read_text(encoding="utf-8")) if is_file(path) else {}
        prefs = _home_prefixes(key, home_str, uhome)
        h_linked = [[d, t] for d, t in report["skills"]["linked"] if d.startswith(prefs)]
        h_removed = [d for d in report["skills"]["removed"] if d.startswith(prefs)]
        h_unchanged = [d for d in report["skills"]["unchanged"] if d.startswith(prefs)]
        prev_targets = dict(prior.get("previous_skill_targets") or {})
        for d, t in report["skills"]["previous"].items():
            if d.startswith(prefs) and d not in prev_targets:
                prev_targets[d] = t
        h_blocks = [[p, b] for p, b in report["blocks"]["updated"] if p.startswith(prefs)]
        h_hooks = [[p, b] for p, b in report["hooks"]["registered"] if p.startswith(prefs)]
        backups = dict(prior.get("backups") or {})
        created = set(prior.get("created_files") or [])
        for p, b in [*h_blocks, *h_hooks]:
            if b:
                backups.setdefault(p, []).append(b)
            elif p not in backups:
                created.add(p)
        prev_roots = sorted(set(prior.get("previous_roots") or []) | {str(r) for r in (checkout_root, *extra_roots) if r})
        hashes = {}
        for p in sorted({*[p for p, _ in h_blocks], *[p for p, _ in h_hooks], *[p for p in report["blocks"]["unchanged"] if p.startswith(prefs)]}):
            if is_file(Path(p)):
                hashes[p] = hashlib.sha256(Path(p).read_bytes()).hexdigest()
        payload = {"source_root": str(default_link), "source_revision": report.get("source_revision", "unknown"),
                   "checkout_root": str(checkout_root) if checkout_root else prior.get("checkout_root"),
                   "custom_root": str(custom_root), "product": key, "home": home_str, "previous_roots": prev_roots,
                   "skills_inventory": sorted({*[d for d, _ in h_linked], *h_unchanged}), "skills_linked": h_linked,
                   "skills_removed": h_removed, "previous_skill_targets": prev_targets, "blocks_updated": h_blocks,
                   "hooks_registered": h_hooks, "created_files": sorted(created), "backups": backups, "content_hashes": hashes,
                   "trust_keys": [k for k in report["hooks"]["trust_keys"] if k.startswith(prefs)],
                   "verification": {"clean": not report["findings"], "findings": report["findings"]}}
        inst_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(payload, indent=2) + "\n", mode=0o600, backup=False)
    return written


def sync_homes(default_link, custom_root, command_path, *, config_dir=None, lib_dir=None, fallback_root=None,
               extra_roots=(), public_source=None, custom_source=None, home=None, python_exe=None,
               include_custom=True, dry_run=False, refresh_only=False, check_only=False, emit=None):
    """Run full home reconciliation (`install`) or safe skill-only refresh (`refresh`)."""
    home = Path(home) if home is not None else Path.home()
    python_exe = python_exe or sys.executable
    active_custom = Path(custom_source) if custom_source else (Path(custom_root) if custom_root and (Path(custom_root).is_dir() or Path(custom_root).is_symlink()) else None)
    selected = discover_homes(active_custom, fallback_root, home)
    build_hook_settings(active_custom, fallback_root)  # validate BUILD_HOOK before any home writes
    if not refresh_only and not check_only and any(k == "KIMI_CODE_HOME" for k, _ in selected) and tomllib is None:
        return {"homes": [(k, str(p)) for k, p in selected], "skills": {"linked": [], "removed": [], "unchanged": [], "conflicts": [], "previous": {}},
                "overrides": {}, "blocks": {"updated": [], "unchanged": [], "findings": []}, "hooks": {"registered": [], "trust_keys": [], "findings": []},
                "refused": True, "findings": ["cannot update Kimi hook without Python 3.11+ TOML validator; no home files changed"]}
    skills, overrides = discover_skills(default_link, custom_root, public_source=public_source, custom_source=custom_source, include_custom=include_custom)
    destinations, shadow_dirs = skill_destinations(selected, home)
    allowed_dirs = skill_ownership_dirs(default_link, custom_root, fallback_root, home, config_dir, extra_roots) | {str(home / ".house-rules/cache/default/skills")}
    skill_res = reconcile_skills(skills, destinations, shadow_dirs, allowed_dirs, selected, per_dest_dirs=_legacy_codex_roots(config_dir, home), dry_run=dry_run, check_only=check_only, emit=emit)
    block_res = reconcile_blocks(default_link, selected, custom_root=custom_root, public_source=public_source, dry_run=dry_run, check_only=(check_only or refresh_only), emit=emit)
    c_idx = (active_custom / "INDEX.md") if (active_custom and is_file(active_custom / "INDEX.md")) else None
    hook_res = reconcile_hooks(default_link, active_custom, fallback_root, selected, str(command_path), python_exe, home, config_dir=config_dir, lib_dir=lib_dir, public_source=public_source, custom_index=c_idx, extra_roots=extra_roots, dry_run=dry_run, check_only=(check_only or refresh_only), emit=emit)
    findings = [*skill_res["conflicts"], *block_res["findings"], *hook_res["findings"]]
    if check_only:
        findings.extend(f"missing or stale skill link: {dest}" for dest, _ in skill_res["linked"])
        findings.extend(f"stale or shadowing skill link: {dest}" for dest in skill_res["removed"])
    return {
        "homes": [(k, str(p)) for k, p in selected], "skills": skill_res, "overrides": {k: str(v) for k, v in overrides.items()},
        "blocks": block_res, "hooks": hook_res, "source_revision": hook_res["source_revision"], "findings": findings,
    }
