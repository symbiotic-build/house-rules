#!/usr/bin/env python3
"""Cryptographic lockfile (`mcp-skills.lock`) for third-party/custom skills, hooks, and MCP servers.

Uses only the CPython 3.9+ standard library (`tomllib` when available on 3.11+).

Naming convention: all JSON keys, status values, and drift kinds use `lower_snake_case`
(`skills`, `hook_configs`, `hooks`, `mcp_servers`, `args_sha256`, `manifest_sha256`,
`target_sha256`, `hooks_sha256`, `env_keys`, `header_keys`, `url_sha256`).

Secret handling (`rules/opsec.md`): never stores or hashes raw secret values.
- MCP `env` and `headers` contribute sorted key names only (`env_keys`, `header_keys`).
- MCP `url` strips userinfo, query strings, and fragments before hashing (`scheme://host[:port]/path`).
- MCP `args` and hook `command` strings redact `NAME=value` assignments, values after secret-named
  flags, and shell substitutions (`$(`, backticks, `${`, `<(`, `>(`) before hashing.
"""

import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
import time
import urllib.parse

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None

LOCK_FILENAME = "mcp-skills.lock"
LOCK_VERSION = 1
MAX_BINARY_BYTES = 256 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
SYSTEM_BIN_PREFIXES = ("/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/")
PYTHON_INTERPRETER = re.compile(r"^python([0-9]+(\.[0-9]+)*t?)?$")
SKILL_MAX_DEPTH = 3
HOME_KEYS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "KIMI_CODE_HOME", "ANTIGRAVITY_CONFIG_DIR")
WORD_END = set(";&|()<>")
SECRET_FLAG = re.compile(r"(-{1,2}[\w-]*(?:token|key|secret|password|auth|bearer)[\w-]*)(=.*)?", re.IGNORECASE | re.DOTALL)
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=", re.DOTALL)
SUBSTITUTION = re.compile(r"\$\(|`|\$\{|[<>]\(")


def default_lock_path(config_dir):
    return Path(config_dir) / LOCK_FILENAME


def _utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _canonical_sha256(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _shell_words(text):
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


def _redact_command(command):
    if not isinstance(command, str):
        return command
    if SUBSTITUTION.search(command):
        return "<redacted>"
    replacements, secret_next = [], False
    for start, end, word in _shell_words(command):
        flag = SECRET_FLAG.fullmatch(word)
        assignment = ASSIGNMENT.match(word)
        if secret_next:
            replacements.append((start, end, "<redacted>"))
        elif flag and flag[2]:
            replacements.append((start, end, f"{flag[1]}=<redacted>"))
        elif assignment and not word.startswith("-"):
            replacements.append((start, end, f"{assignment[1]}=<redacted>"))
        elif command[start:end] != word and _redact_command(word) != word:
            replacements.append((start, end, shlex.quote(_redact_command(word))))
        secret_next = bool(flag) and not flag[2] and not secret_next
    for start, end, text in reversed(replacements):
        command = command[:start] + text + command[end:]
    return command


def _redact_args(args):
    sanitized, secret_next = [], False
    for arg in args:
        if not isinstance(arg, str):
            sanitized.append(arg)
            secret_next = False
            continue
        flag = SECRET_FLAG.fullmatch(arg)
        assignment = ASSIGNMENT.match(arg)
        if secret_next:
            sanitized.append("<redacted>")
        elif flag and flag[2]:
            sanitized.append(f"{flag[1]}=<redacted>")
        elif assignment and not arg.startswith("-"):
            sanitized.append(f"{assignment[1]}=<redacted>")
        elif SUBSTITUTION.search(arg):
            sanitized.append("<redacted>")
        else:
            sanitized.append(arg)
        secret_next = bool(flag) and not flag[2] and not secret_next
    return sanitized


def _sanitize_url(url_raw):
    """Return scheme://host[:port]/path with userinfo, query, and fragment stripped."""
    if url_raw is None:
        return None
    try:
        parts = urllib.parse.urlsplit(url_raw)
    except ValueError:
        return "<invalid_url>"
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    return urllib.parse.urlunsplit((parts.scheme.lower(), netloc, parts.path, "", ""))


def _sanitize_hooks_obj(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "command":
                out[k] = _redact_command(v)
            elif k == "headers" and isinstance(v, dict):
                out[k] = {"header_keys": sorted(str(hk) for hk in v.keys())}
            elif k == "url" and isinstance(v, str):
                out[k] = _sanitize_url(v)
            else:
                out[k] = _sanitize_hooks_obj(v)
        return out
    if isinstance(obj, list):
        return [_sanitize_hooks_obj(item) for item in obj]
    return obj


def _file_sha256(path, max_bytes=MAX_BINARY_BYTES):
    """Stream SHA-256 of a regular file. Returns (hex_digest, skip_reason)."""
    try:
        info = os.stat(str(path))
    except OSError:
        return None, "unreadable"
    if not stat.S_ISREG(info.st_mode):
        return None, "not_regular_file"
    if max_bytes is not None and info.st_size > max_bytes:
        return None, "exceeds_size_limit"
    digest = hashlib.sha256()
    try:
        with open(str(path), "rb") as handle:
            while True:
                chunk = handle.read(CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None, "unreadable"
    return digest.hexdigest(), None


def _is_under_any(path_str, prefixes):
    norm = os.path.abspath(path_str)
    for prefix in prefixes:
        if prefix is None:
            continue
        p = os.path.abspath(str(prefix))
        if norm == p or norm.startswith(p.rstrip(os.sep) + os.sep):
            return True
    return False


def _sync_env_homes(custom_root):
    """Read extra agent homes from `<custom_root>/sync.env` without failing on errors."""
    if custom_root is None:
        return []
    sync_env = Path(custom_root) / "sync.env"
    try:
        text = sync_env.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    result = []
    for line in text.splitlines():
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue
        if len(tokens) != 1 or "=" not in tokens[0]:
            continue
        key, value = tokens[0].split("=", 1)
        if key not in HOME_KEYS or not value:
            continue
        path = Path(value).expanduser()
        if path.is_absolute():
            result.append((key, path))
    return result


def _effective_sync_env_homes(custom_root, config_dir):
    """Read homes from the single effective sync.env (overlay first, else first receipt checkout_root)."""
    if custom_root is not None:
        with contextlib.suppress(OSError):
            if (Path(custom_root) / "sync.env").is_file():
                return _sync_env_homes(custom_root)
    if config_dir is None:
        return []
    inst_dir = Path(config_dir) / "installations"
    try:
        entries = sorted(inst_dir.iterdir()) if inst_dir.is_dir() else []
    except OSError:
        return []
    for path in entries:
        if path.suffix != ".json" or path.name.startswith("sync-"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        co = data.get("checkout_root")
        if isinstance(co, str) and Path(co).is_absolute():
            co_custom = Path(co) / "custom"
            with contextlib.suppress(OSError):
                if (co_custom / "sync.env").is_file():
                    return _sync_env_homes(co_custom)
            return []
    return []


def _dedup_existing_homes(candidates):
    seen, result = set(), []
    for kind, path in candidates:
        p = Path(path)
        key = (kind, os.path.abspath(str(p)))
        if key in seen:
            continue
        seen.add(key)
        try:
            if p.is_dir():
                result.append((kind, p))
        except OSError:
            continue
    return result


def _discover_default_homes(home, discovered_homes=None, custom_root=None, config_dir=None):
    """Return deduplicated list of (kind, Path) homes matching home_sync discovery."""
    if discovered_homes:
        return _dedup_existing_homes(discovered_homes)
    home = Path(home)
    candidates = [
        ("CLAUDE_CONFIG_DIR", Path(os.environ.get("CLAUDE_CONFIG_DIR", str(home / ".claude")))),
        ("CODEX_HOME", Path(os.environ.get("CODEX_HOME", str(home / ".codex")))),
        ("KIMI_CODE_HOME", Path(os.environ.get("KIMI_CODE_HOME", str(home / ".kimi-code")))),
        ("ANTIGRAVITY_CONFIG_DIR", Path(os.environ.get("ANTIGRAVITY_CONFIG_DIR", str(home / ".gemini" / "config")))),
    ]
    candidates.extend(_effective_sync_env_homes(custom_root, config_dir))
    return _dedup_existing_homes(candidates)


def _collect_skills(home, homes, public_roots, custom_root, warnings):
    """Hash installed non-public SKILL.md files (third-party and custom overlays)."""
    skill_roots = [Path(home) / ".agents" / "skills"]
    for kind, path in homes:
        if kind in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "KIMI_CODE_HOME"):
            skill_roots.append(path / "skills")
    dedup_roots, seen_roots = [], set()
    for root in skill_roots:
        key = str(root)
        if key not in seen_roots:
            seen_roots.add(key)
            dedup_roots.append(root)

    public_prefixes = []
    for r in public_roots:
        if r is None:
            continue
        public_prefixes.append(str(r))
        with contextlib.suppress(OSError):
            public_prefixes.append(os.path.realpath(str(r)))
    custom_prefixes = []
    if custom_root is not None:
        custom_prefixes.append(str(custom_root))
        with contextlib.suppress(OSError):
            custom_prefixes.append(os.path.realpath(str(custom_root)))

    skills = {}
    for root in dedup_roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            warnings.append(f"cannot inspect skill directory: {root}")
            continue
        stack = [(root, 0, False)]
        visited_real = set()
        while stack:
            folder, depth, via_link = stack.pop()
            try:
                with os.scandir(str(folder)) as entries:
                    items = sorted(entries, key=lambda e: e.name)
            except OSError:
                warnings.append(f"cannot scan skill directory: {folder}")
                continue
            for entry in items:
                if entry.name == ".system" or entry.name.startswith("."):
                    continue
                entry_path = Path(entry.path)
                try:
                    is_sym = entry.is_symlink()
                    if is_sym:
                        raw_target = os.readlink(entry.path)
                        abs_target = raw_target if os.path.isabs(raw_target) else os.path.abspath(os.path.join(str(folder), raw_target))
                        real_target = os.path.realpath(entry.path)
                        if _is_under_any(abs_target, public_prefixes) or _is_under_any(real_target, public_prefixes):
                            continue
                    if not entry.is_dir(follow_symlinks=True):
                        continue
                except OSError:
                    continue

                skill_md = entry_path / "SKILL.md"
                try:
                    has_skill = skill_md.is_file()
                except OSError:
                    has_skill = False
                if has_skill:
                    digest, reason = _file_sha256(skill_md)
                    if digest is None:
                        warnings.append(f"cannot hash skill file {skill_md}: {reason}")
                        continue
                    try:
                        real_skill = os.path.realpath(str(skill_md))
                    except OSError:
                        real_skill = str(skill_md)
                    origin = "custom" if _is_under_any(real_skill, custom_prefixes) else "third_party"
                    skills[str(skill_md)] = {"sha256": digest, "origin": origin}
                    continue

                if not is_sym and not via_link and depth + 1 < SKILL_MAX_DEPTH:
                    try:
                        real_dir = os.path.realpath(entry.path)
                    except OSError:
                        continue
                    if real_dir not in visited_real:
                        visited_real.add(real_dir)
                        stack.append((entry_path, depth + 1, False))
    return dict(sorted(skills.items()))


def _extract_hook_commands(hooks_obj):
    if isinstance(hooks_obj, dict):
        for entries in hooks_obj.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if isinstance(entry.get("command"), str):
                    yield entry["command"]
                handlers = entry.get("hooks")
                if isinstance(handlers, list):
                    for handler in handlers:
                        if isinstance(handler, dict) and isinstance(handler.get("command"), str):
                            yield handler["command"]
    elif isinstance(hooks_obj, list):
        for entry in hooks_obj:
            if isinstance(entry, dict) and isinstance(entry.get("command"), str):
                yield entry["command"]


def _script_paths_from_command(command):
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    found = []
    for token in tokens:
        if not token.startswith("/") or "\0" in token:
            continue
        if token.startswith(SYSTEM_BIN_PREFIXES) or PYTHON_INTERPRETER.fullmatch(os.path.basename(token)):
            continue
        candidate = Path(token)
        try:
            if candidate.is_file():
                found.append(str(candidate))
        except OSError:
            continue
    return found


def _collect_hooks(homes, warnings):
    """Hash sanitized hook config sections and referenced non-system executable/script paths."""
    hook_configs, hook_scripts = {}, {}
    for kind, path in homes:
        if kind == "CLAUDE_CONFIG_DIR":
            cfg, fmt = path / "settings.json", "json"
        elif kind == "CODEX_HOME":
            cfg, fmt = path / "hooks.json", "json"
        elif kind == "KIMI_CODE_HOME":
            cfg, fmt = path / "config.toml", "toml"
        else:
            continue
        try:
            if not cfg.is_file():
                continue
            raw = cfg.read_bytes()
        except OSError:
            warnings.append(f"cannot read hook config: {cfg}")
            continue
        if fmt == "json":
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                warnings.append(f"cannot parse JSON hook config: {cfg}")
                continue
        else:
            if tomllib is None:
                warnings.append(f"skipping TOML hook config (Python 3.11+ required): {cfg}")
                continue
            try:
                parsed = tomllib.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                warnings.append(f"cannot parse TOML hook config: {cfg}")
                continue
        hooks_obj = parsed.get("hooks") if isinstance(parsed, dict) else None
        if not hooks_obj:
            continue
        hook_configs[str(cfg)] = {
            "hooks_sha256": _canonical_sha256(_sanitize_hooks_obj(hooks_obj)),
            "kind": "config",
        }
        for cmd in _extract_hook_commands(hooks_obj):
            for script in _script_paths_from_command(cmd):
                if script in hook_scripts:
                    continue
                digest, reason = _file_sha256(script)
                if digest is not None:
                    hook_scripts[script] = {"sha256": digest, "kind": "script"}
                else:
                    warnings.append(f"cannot hash hook script {script}: {reason}")
    return dict(sorted(hook_configs.items())), dict(sorted(hook_scripts.items()))


def _mcp_entry(source, server_spec):
    """Build a secret-free lock entry for one MCP server spec."""
    command = server_spec.get("command") if isinstance(server_spec.get("command"), str) else None
    raw_args = server_spec.get("args") if isinstance(server_spec.get("args"), list) else []
    args = _redact_args(raw_args)
    cwd = server_spec.get("cwd") if isinstance(server_spec.get("cwd"), str) else None
    server_type = server_spec.get("type") if isinstance(server_spec.get("type"), str) else None
    env_raw = server_spec.get("env")
    env_keys = sorted(str(k) for k in env_raw.keys()) if isinstance(env_raw, dict) else []
    headers_raw = server_spec.get("headers")
    header_keys = sorted(str(k) for k in headers_raw.keys()) if isinstance(headers_raw, dict) else []
    url_raw = server_spec.get("url") if isinstance(server_spec.get("url"), str) else None
    safe_url = _sanitize_url(url_raw)
    url_sha256 = hashlib.sha256(safe_url.encode("utf-8")).hexdigest() if safe_url is not None else None

    manifest = {
        "command": command,
        "args": args,
        "cwd": cwd,
        "type": server_type,
        "env_keys": env_keys,
        "header_keys": header_keys,
        "url_sha256": url_sha256,
    }
    target = target_sha256 = None
    if command:
        candidate = None
        if os.path.isabs(command):
            if not command.startswith(SYSTEM_BIN_PREFIXES):
                candidate = Path(command)
        elif cwd and (command.startswith("./") or command.startswith("../") or os.sep in command):
            candidate = Path(cwd) / command
        if candidate is not None:
            try:
                if candidate.is_file():
                    resolved = os.path.realpath(str(candidate))
                    digest, _ = _file_sha256(resolved)
                    target, target_sha256 = resolved, digest
            except OSError:
                pass
    return {
        "source": str(source),
        "command": command,
        "args_sha256": _canonical_sha256(args),
        "env_keys": env_keys,
        "target": target,
        "target_sha256": target_sha256,
        "manifest_sha256": _canonical_sha256(manifest),
    }


def _collect_mcp_servers(home, homes, warnings):
    """Collect secret-free MCP server entries keyed by complete config path and server name."""
    servers = {}
    home = Path(home)
    json_sources = [home / ".claude.json"]
    for kind, path in homes:
        if kind == "CLAUDE_CONFIG_DIR":
            json_sources.append(path / "settings.json")
            json_sources.append(path / ".mcp.json")
        elif kind == "ANTIGRAVITY_CONFIG_DIR":
            json_sources.append(path / "mcp_config.json")
    seen_json = set()
    for src in json_sources:
        abs_src = os.path.abspath(str(src))
        if abs_src in seen_json:
            continue
        seen_json.add(abs_src)
        try:
            if not src.is_file():
                continue
            parsed = json.loads(src.read_text(encoding="utf-8"))
        except OSError:
            warnings.append(f"cannot read MCP config: {src}")
            continue
        except (UnicodeDecodeError, ValueError):
            warnings.append(f"cannot parse JSON MCP config: {src}")
            continue
        mcp_map = parsed.get("mcpServers") if isinstance(parsed, dict) else None
        if not isinstance(mcp_map, dict):
            continue
        for name, spec in sorted(mcp_map.items()):
            if isinstance(spec, dict):
                servers[f"{abs_src}#{name}"] = _mcp_entry(abs_src, spec)

    for kind, path in homes:
        if kind != "CODEX_HOME":
            continue
        cfg = path / "config.toml"
        abs_cfg = os.path.abspath(str(cfg))
        try:
            if not cfg.is_file():
                continue
            raw = cfg.read_text(encoding="utf-8")
        except OSError:
            warnings.append(f"cannot read Codex MCP config: {cfg}")
            continue
        except UnicodeDecodeError:
            warnings.append(f"cannot decode Codex MCP config: {cfg}")
            continue
        if tomllib is None:
            warnings.append(f"skipping TOML MCP config (Python 3.11+ required): {cfg}")
            continue
        try:
            parsed = tomllib.loads(raw)
        except ValueError:
            warnings.append(f"cannot parse TOML MCP config: {cfg}")
            continue
        mcp_map = parsed.get("mcp_servers") if isinstance(parsed, dict) else None
        if not isinstance(mcp_map, dict):
            continue
        for name, spec in sorted(mcp_map.items()):
            if isinstance(spec, dict):
                servers[f"{abs_cfg}#{name}"] = _mcp_entry(abs_cfg, spec)

    return dict(sorted(servers.items()))


def build_lockfile(*, home=None, config_dir=None, cache_dir=None, custom_root=None, discovered_homes=None):
    """Build the current lockfile snapshot and return (lock_dict, warnings)."""
    home = Path(home) if home is not None else Path.home()
    config_dir = Path(config_dir) if config_dir is not None else home / ".house-rules"
    cache_dir = Path(cache_dir) if cache_dir is not None else config_dir / "cache"
    custom_root = Path(custom_root) if custom_root is not None else config_dir / "custom"
    warnings = []
    homes = _discover_default_homes(home, discovered_homes, custom_root=custom_root, config_dir=config_dir)
    public_roots = (cache_dir / "default", cache_dir / "revisions")
    skills = _collect_skills(home, homes, public_roots, custom_root, warnings)
    hook_configs, hooks = _collect_hooks(homes, warnings)
    mcp_servers = _collect_mcp_servers(home, homes, warnings)
    snapshot = {
        "version": LOCK_VERSION,
        "generated_at": _utc_now(),
        "homes": [[kind, os.path.abspath(str(path))] for kind, path in homes],
        "skills": skills,
        "hook_configs": hook_configs,
        "hooks": hooks,
        "mcp_servers": mcp_servers,
    }
    return snapshot, warnings


def write_lockfile(lock_path, snapshot):
    """Atomically write `mcp-skills.lock` with owner-only permissions (0o600)."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = lock_path.with_name(f".{lock_path.name}.{secrets.token_hex(6)}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.chmod(str(tmp), 0o600)
        os.replace(str(tmp), str(lock_path))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(str(tmp))
        raise
    return lock_path


def _compare_hash_map(kind, expected, actual, field):
    drift = []
    for key in sorted(set(expected) | set(actual)):
        if key not in actual:
            drift.append({"kind": kind, "entry": key, "status": "missing", "detail": f"missing pinned {kind}"})
        elif key not in expected:
            drift.append({"kind": kind, "entry": key, "status": "unpinned", "detail": f"unpinned {kind} added"})
        else:
            exp_val = expected[key].get(field) if isinstance(expected[key], dict) else None
            act_val = actual[key].get(field) if isinstance(actual[key], dict) else None
            if exp_val != act_val:
                detail = f"{field} mismatch" if kind == "hook_config" else f"{field} mismatch (expected {str(exp_val)[:12]}, got {str(act_val)[:12]})"
                drift.append({
                    "kind": kind,
                    "entry": key,
                    "status": "modified",
                    "detail": detail,
                })
    return drift


def _compare_mcp_map(expected, actual):
    drift = []
    for key in sorted(set(expected) | set(actual)):
        if key not in actual:
            drift.append({"kind": "mcp_server", "entry": key, "status": "missing", "detail": "missing pinned mcp_server"})
        elif key not in expected:
            drift.append({"kind": "mcp_server", "entry": key, "status": "unpinned", "detail": "unpinned mcp_server added"})
        else:
            exp, act = expected[key], actual[key]
            changed = [f for f in ("manifest_sha256", "target_sha256") if exp.get(f) != act.get(f)]
            if changed:
                drift.append({
                    "kind": "mcp_server",
                    "entry": key,
                    "status": "modified",
                    "detail": f"{', '.join(changed)} mismatch",
                })
    return drift


def verify_lockfile(lock_path, *, home=None, config_dir=None, cache_dir=None, custom_root=None, discovered_homes=None):
    """Verify current skills, hooks, and MCP servers against `lock_path` in drift-reporting mode."""
    lock_path = Path(lock_path)
    if not lock_path.exists():
        return {"status": "missing_lockfile", "drift": [], "warnings": [], "error": None}
    try:
        pinned = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return {"status": "invalid_lockfile", "drift": [], "warnings": [], "error": str(error)}
    if not isinstance(pinned, dict) or pinned.get("version") != LOCK_VERSION:
        return {
            "status": "invalid_lockfile",
            "drift": [],
            "warnings": [],
            "error": f"expected version {LOCK_VERSION} JSON object",
        }
    for section in ("skills", "hook_configs", "hooks", "mcp_servers"):
        if not isinstance(pinned.get(section), dict):
            return {
                "status": "invalid_lockfile",
                "drift": [],
                "warnings": [],
                "error": f"missing or invalid section {section}",
            }
    home_path = Path(home) if home is not None else Path.home()
    cfg_dir = Path(config_dir) if config_dir is not None else home_path / ".house-rules"
    cache_path = Path(cache_dir) if cache_dir is not None else cfg_dir / "cache"
    custom_path = Path(custom_root) if custom_root is not None else cfg_dir / "custom"
    current_homes = _discover_default_homes(home_path, discovered_homes, custom_root=custom_path, config_dir=cfg_dir)
    raw_pinned_homes = pinned.get("homes")
    pinned_homes = [
        (entry[0], Path(entry[1]))
        for entry in (raw_pinned_homes if isinstance(raw_pinned_homes, list) else ())
        if isinstance(entry, list) and len(entry) == 2 and entry[0] in HOME_KEYS and isinstance(entry[1], str) and Path(entry[1]).is_absolute()
    ]
    merged_homes = _dedup_existing_homes([*current_homes, *pinned_homes])
    current, warnings = build_lockfile(
        home=home_path,
        config_dir=cfg_dir,
        cache_dir=cache_path,
        custom_root=custom_path,
        discovered_homes=merged_homes,
    )
    drift = []
    drift.extend(_compare_hash_map("skill", pinned["skills"], current["skills"], "sha256"))
    drift.extend(_compare_hash_map("hook_config", pinned["hook_configs"], current["hook_configs"], "hooks_sha256"))
    drift.extend(_compare_hash_map("hook", pinned["hooks"], current["hooks"], "sha256"))
    drift.extend(_compare_mcp_map(pinned["mcp_servers"], current["mcp_servers"]))
    return {"status": "drift" if drift else "ok", "drift": drift, "warnings": warnings, "error": None}


def format_drift_lines(result, lock_path=None):
    """Return human-readable warning lines for `house-rules refresh`."""
    status = result.get("status")
    lines = [f"WARNING: mcp-skills.lock: {w}" for w in result.get("warnings", ())]
    if status == "missing_lockfile":
        where = f" ({lock_path})" if lock_path else ""
        lines.append(f"WARNING: mcp-skills.lock is missing{where}; run `house-rules install` to pin skills, hooks, and MCP servers")
    elif status == "invalid_lockfile":
        lines.append(f"WARNING: mcp-skills.lock is invalid: {result.get('error')}; run `house-rules install` to rebuild it")
    elif status == "drift":
        for item in result.get("drift", ()):
            lines.append(f"WARNING: mcp-skills.lock drift [{item['status']}] {item['kind']} {item['entry']}: {item['detail']}")
    return lines


def _clip_utf16(text, max_units):
    if max_units <= 0:
        return ""
    if len(text.encode("utf-16-le")) // 2 <= max_units:
        return text
    kept, used = [], 0
    limit = max_units - 1
    for char in text:
        width = 1 + (ord(char) > 0xFFFF)
        if used + width > limit:
            break
        kept.append(char)
        used += width
    return "".join(kept) + "…"


def format_drift_summary(result, max_chars=450, prefix=""):
    """Return a single warning string capped at `max_chars` UTF-16 code units including `prefix`, or None when clean."""
    status = result.get("status")
    if status in ("ok", "missing_lockfile"):
        return None
    if status == "invalid_lockfile":
        body = f"mcp-skills.lock invalid ({result.get('error')}); run `house-rules install` to rebuild it."
    else:
        drift = result.get("drift", ())
        if not drift:
            return None
        counts = {}
        for item in drift:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        summary = ", ".join(f"{counts[k]} {k}" for k in sorted(counts))
        sample = "; ".join(f"{item['kind']}:{Path(item['entry']).name} ({item['status']})" for item in drift[:3])
        more = f"; +{len(drift) - 3} more" if len(drift) > 3 else ""
        body = f"mcp-skills.lock drift ({summary}): {sample}{more}. Run `house-rules refresh` to inspect or `house-rules install` to re-pin."
    full = prefix + body
    return _clip_utf16(full, max_chars)
