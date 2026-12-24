#!/usr/bin/env python3
"""Compile @rule includes and ordered packs; registered specs use the shared checker."""
import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent.parent.parent
COMPILER = "skills/pr-ready/scripts/prompt.py"
DOC_TOOL = "skills/spec-writing/scripts/spec_docs.py"
DOC_INPUTS = ("skills/pr-ready/scripts/prepare.py", DOC_TOOL, "skills/spec-writing/scripts/runtime.json",
              "skills/spec-writing/scripts/requirements.lock",
              "skills/spec-writing/references/format-contract.json", "rules/writing.md")
DOC_METADATA = ("docs/ENTITIES.json", "docs/DOCUMENTS.json")
INCLUDE = re.compile(r"@rule house-rules:(.*)")
NAME = re.compile(r"[a-z0-9-]+")
PROFILE_TIERS = ("frontier", "mid", "local")
FENCE = re.compile(r"^\s*(?:>\s*)*(```+|~~~+)")
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).+?\1(?!`)")
MARKDOWN_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)]+)\)")
SCHEME_LINK = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:")


class PromptError(Exception):
    """An input cannot be compiled; no compilation output may be published."""


class CompiledPack(bytes):
    """Compiled bytes with an in-memory lens span for deferred task assembly."""

    def __new__(cls, data, lens_span=None, lens_last=False):
        pack = super().__new__(cls, data)
        pack.lens_span = lens_span
        pack.lens_last = lens_last
        return pack


def relative_path(name):
    """Validate a whole-file repository path before handing it to Git."""
    if not name:
        raise PromptError("empty include path at repository root")
    if "\x00" in name or "\n" in name or "\r" in name:
        raise PromptError("NUL byte or newline in include path")
    if "#" in name:
        raise PromptError("section references are not allowed: " + name)
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise PromptError("path outside repository root: " + name)
    if path.as_posix() in (".", ""):
        raise PromptError("empty include path at repository root")
    return path.as_posix()


def fingerprint(data):
    """Describe the exact bytes of an input or output."""
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class WorkingTree:
    """Legacy expansion source; commit-built packs never use its disk reads."""

    def __init__(self, root):
        self.root = Path(root).resolve()

    def read(self, name, *, optional=False):
        name = relative_path(name)
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root):
            raise PromptError("path outside repository root: " + name)
        if optional and not path.exists():
            return None
        data = path.read_bytes()
        return data, {"path": name, **fingerprint(data)}

    def compiler(self):
        """Fingerprint the running compiler file for working-tree previews."""
        data = Path(__file__).read_bytes()
        return {"path": COMPILER, **fingerprint(data)}


class Commit:
    """Read only requested regular files through one replacement-protected batch."""

    def __init__(self, repo, rev):
        self.repo = Path(repo)
        try:
            self.revision = self.git("rev-parse", "--verify", "--end-of-options", rev + "^{commit}").decode().strip()
        except PromptError as exc:
            raise PromptError("cannot resolve commit " + rev + ": " + str(exc)) from exc
        self.batch = None
        self.batch_owner = self
        self.files = {}

    def git(self, *args):
        result = subprocess.run(["git", "--no-replace-objects", "-C", str(self.repo), *args],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        if result.returncode:
            raise PromptError("Git " + args[0] + " failed: " + result.stderr.decode("utf-8", "replace").strip())
        return result.stdout

    def read(self, name, *, optional=False):
        name = relative_path(name)
        if name in self.files:
            result = self.files[name]
            if result is None and not optional:
                raise PromptError("missing file at " + self.revision[:12] + ": " + name)
            return result
        # Native cost: one exact path lookup, then one batch request per new file.
        entry = self.git("ls-tree", "-z", self.revision, "--", ":(literal)" + name)
        if not entry:
            self.files[name] = None
            if optional:
                return None
            raise PromptError("missing file at " + self.revision[:12] + ": " + name)
        records = entry.split(b"\0")
        if len(records) != 2 or records[1]:
            raise PromptError("ambiguous Git path: " + name)
        metadata, returned = records[0].split(b"\t", 1)
        mode, kind, blob = metadata.decode("ascii").split()
        if returned != name.encode("utf-8") or mode not in ("100644", "100755") or kind != "blob":
            raise PromptError("not a regular file at " + self.revision[:12] + ": " + name)
        owner = self.batch_owner
        if owner.batch is None:
            owner.batch = subprocess.Popen(["git", "--no-replace-objects", "-C", str(self.repo),
                                            "cat-file", "--batch"], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        owner.batch.stdin.write((self.revision + ":" + name + "\n").encode("utf-8"))
        owner.batch.stdin.flush()
        header = owner.batch.stdout.readline().split()
        if len(header) != 3 or header[0].decode("ascii") != blob or header[1] != b"blob":
            raise PromptError("invalid Git blob response: " + name)
        size = int(header[2])
        data = owner.batch.stdout.read(size)
        if len(data) != size or owner.batch.stdout.read(1) != b"\n":
            raise PromptError("incomplete Git blob: " + name)
        result = data, {"path": name, "commit": self.revision, "blob": blob, **fingerprint(data)}
        self.files[name] = result
        return result

    def close(self):
        """Close the batch and propagate a Git failure before publication."""
        if self.batch is not None:
            child, self.batch = self.batch, None
            child.stdin.close()
            try:
                status = child.wait(timeout=5)
                error = child.stderr.read().decode("utf-8", "replace")
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise PromptError("Git cat-file did not finish")
            finally:
                child.stdout.close()
                child.stderr.close()
            if status:
                raise PromptError("Git cat-file failed: " + error.strip())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def compiler(self):
        """Pin assembly code as well as its rule inputs."""
        data, entry = self.read(COMPILER)
        if Path(__file__).read_bytes() != data:
            raise PromptError("compiler differs from " + self.revision[:12] + "; run the compiler from that commit")
        return entry


class Expansion:
    """One compilation: cycle check, exclusion, omission, repeat check, then recursive render."""

    def __init__(self, source, session=False, excludes=()):
        self.source = source
        self.session = session
        self.excludes = {relative_path(p) for p in excludes}
        self.files = []
        self.seen = set()
        self.omitted = []
        self.repeats = []
        self.shared_declared = False
        self.part = 1

    def visit(self, name, stack=(), *, entry_file=False):
        name = relative_path(name)
        if name in self.excludes:
            return ""
        if name in stack:
            raise PromptError("include cycle: " + name)
        data, entry = self.source.read(name)
        if name.startswith("rules/"):
            self.shared_declared = True
            if self.session and not entry_file:
                if name not in self.omitted:
                    self.omitted.append(name)
                return ""
        if name in self.seen:
            self.repeats.append({"path": name, "part": self.part})
            return ""
        self.seen.add(name)
        self.files.append(entry)
        return self.render(data.decode("utf-8"), (*stack, name))

    def render(self, text, stack=()):
        parts = []
        for line in text.splitlines(keepends=True):
            match = INCLUDE.fullmatch(line.removesuffix("\n").removesuffix("\r"))
            parts.append(self.visit(match[1], stack) if match else line)
        return "".join(parts)

    def loading(self):
        mode = ("session; shared rules come from the live House Rules index." if self.session else
                "compiled shared rules; canonical owners are included in this pack.")
        return "Loading path: " + mode + "\n\n"

    def expand(self, text=None, file=None):
        """Render legacy input and its loading metadata through the shared owner."""
        result = self.visit(file, entry_file=True) if file is not None else self.render(text)
        if self.shared_declared or any(e["path"].startswith("prompts/roles/") for e in self.files):
            result = self.loading() + result
        return result


def expand(text=None, *, file=None, root=ROOT, source=None, session=False):
    """Expand files once in first-include order; retain the legacy loading header."""
    expansion = Expansion(source or WorkingTree(root), session)
    try:
        result = expansion.expand(text, file)
        return result, [e["path"] for e in expansion.files]
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise PromptError(str(exc)) from exc


def expand_role(file, *, root=ROOT):
    """Split leading includes from role text with one duplicate-suppression scope."""
    expansion = Expansion(WorkingTree(root))
    file = relative_path(file)
    data, entry = expansion.source.read(file)
    expansion.seen.add(file)
    expansion.files.append(entry)
    lines = data.decode("utf-8").splitlines(keepends=True)
    boundary = 0
    for line in lines:
        if not INCLUDE.fullmatch(line.removesuffix("\n").removesuffix("\r")):
            break
        boundary += 1
    head = expansion.render("".join(lines[:boundary]), (file,))
    own = expansion.render("".join(lines[boundary:]), (file,))
    return expansion.loading() + head, own, [entry["path"] for entry in expansion.files]


def target_rules(source):
    """Include both target rule files unchanged, with the bible before AGENTS.md."""
    parts = []
    files = []
    for path in (".agents/rules.md", "AGENTS.md"):
        selected = source.read(path, optional=True)
        if selected is not None:
            data, entry = selected
            data.decode("utf-8")  # Invalid target text fails without a lossy conversion.
            heading = f"Repository rules (<target>/{path} at {source.revision[:12]}):\n"
            parts.append(ending(heading.encode() + data))
            files.append(entry)
    text = (b"\n".join(parts) if parts else
            b"Repository rules: this repository has no rules of its own.\n")
    return text, {"commit": source.revision, "files": files}


def ending(data):
    """Every nonempty part ends in a newline; empty parts contribute nothing."""
    return data + b"\n" if data and not data.endswith(b"\n") else data


def logical_source(name):
    """Task provenance is a logical name or owner/repository#issue, never a file path."""
    if not (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or
            (re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+", name) and
             not any(part in (".", "..") for part in name.split("#", 1)[0].split("/")))):
        raise PromptError("task source must be a logical identifier, never a machine path")
    return name


def review_plan(lenses):
    """Describe the responsibilities of the reviewers actually dispatched."""
    all_roles = ["technical", "readability", "design/cost", "failure/recovery", "whole-scenario"]
    specialists = {"naming-readability": ["readability"],
                   "design-spec": all_roles,
                   "correctness-security-concurrency": ["technical", "failure/recovery"],
                   "spec-architecture-quality": ["technical", "readability", "design/cost", "whole-scenario"]}
    return [{"id": lens, "responsibilities": all_roles if lens.startswith("generalist-") or lens == "generic"
             else specialists.get(lens, ["technical"])} for lens in lenses]


def documentation_context(source, target, assignment=None, *, base=None, plan=None, derive_assignment=False):
    """Use the matching shared selector on captured target bytes, never a live helper."""
    metadata = [target.read(path, optional=True) for path in DOC_METADATA]
    if not any(item is not None for item in metadata):
        if assignment is not None:
            raise PromptError("documentation assignment requires docs/ENTITIES.json and docs/DOCUMENTS.json")
        return None
    if not all(item is not None for item in metadata):
        raise PromptError("mandatory documentation context needs both docs/ENTITIES.json and docs/DOCUMENTS.json")
    if assignment is None and not derive_assignment:
        raise PromptError("mandatory documentation context needs an explicit --assignment JSON file")
    derive_assignment = derive_assignment and assignment is None
    if derive_assignment and base is None:
        raise PromptError("derived documentation review requires a comparison base")
    if plan is not None and base is None:
        raise PromptError("documentation review requires an explicit --target-base revision")
    # The snapshot owner uses one native tree inventory and one batch of required
    # blobs. Code/asset links use inventory existence, without reading their bytes.
    tools = []
    with tempfile.TemporaryDirectory(prefix="spec-docs-tool-") as directory:
        root = Path(directory)
        for path in DOC_INPUTS:
            data, entry = source.read(path)
            tools.append(entry)
            destination = root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        policy_spec = importlib.util.spec_from_file_location("_pack_credential_policy", root / "skills/pr-ready/scripts/prepare.py")
        policy = importlib.util.module_from_spec(policy_spec)
        policy_spec.loader.exec_module(policy)
        name = "_pack_spec_docs_" + fingerprint((root / DOC_TOOL).read_bytes())["sha256"]
        spec = importlib.util.spec_from_file_location(name, root / DOC_TOOL)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
            if isinstance(assignment, (str, bytes)):
                diagnostics = module.Diagnostics()
                assignment = module.load_json(assignment, "assignment", diagnostics)
                if diagnostics.errors:
                    raise module.SpecDocsError(diagnostics)
            if not derive_assignment:
                if not isinstance(assignment, dict) or not module.strings(assignment.get("required_test_reviews", [])):
                    module.fail("D02", "malformed declaration: assignment needs an object and test selectors", "assignment")
                assignment = dict(assignment)
            snapshot = module.Snapshot.from_git(target.repo, rev=target.revision)
            corpus = module.load_corpus(snapshot)
            if base is not None:
                corpus.base = module.load_corpus(module.Snapshot.from_git(target.repo, rev=base), comparison=True)
            if derive_assignment:
                sections = module.changed_sections(corpus.base, corpus)
                if not sections:
                    diagnostics = module.check(corpus)
                    if diagnostics.errors:
                        raise module.SpecDocsError(diagnostics)
                    return None
                assignment = {"version": 1, "sections": sections}
            if plan is not None:
                assignment["review_plan"] = plan
            if base is not None:
                tests = {test for change in module.requirement_changes(corpus.base, corpus).changes
                         for test in change["tests"]}
                assignment["required_test_reviews"] = sorted(tests | set(assignment.get("required_test_reviews", [])))
            context = module.select_context(corpus, assignment)
            warnings = [str(w) for w in context.diagnostics.warnings]
            if policy.redact(context.content.decode()) != context.content.decode():
                raise PromptError("mandatory documentation context contains credential-bearing content; remove credentials before preparation")
        except module.SpecDocsError as exc:
            raise PromptError(policy.redact(str(exc))) from exc
        finally:
            sys.modules.pop(name, None)
    return {"content": context.content, "manifest": context.manifest,
            "size_bytes": context.size_bytes, "tools": tools, "warnings": warnings}


def documentation_part(context):
    """Report the selector's exact byte size beside its complete mandatory output."""
    heading = f"# Mandatory documentation context ({context['size_bytes']} UTF-8 bytes)\n\n"
    warnings = "\n".join(context["warnings"])
    return heading.encode() + context["content"] + ("\n" + warnings + "\n").encode()


def build_pack(source, *, role=None, lens=None, includes=(), tasks=(), target=None, omit_shared_rules=False,
               assignment=None, budget_bytes=None, target_base=None, plan=None, structured=False, excludes=()):
    """Assemble revision, role, lens, extras, repository rules and literal tasks in order."""
    if target is not None and target.repo.resolve() == source.repo.resolve():
        # Different revisions in one repository still use one batch process.
        target.batch_owner = source.batch_owner
    compiler = source.compiler()
    manifest = {"format": 1, "compiler": compiler, "house_rules_revision": source.revision,
                "files": [], "parts": [], "skipped_repeats": [], "omitted_shared_rules": [], "target": None}
    expansion = Expansion(source, omit_shared_rules, excludes)
    structured = structured or any(structured_task(Path(file).read_bytes()) for file, _ in tasks)
    parts = [f"House Rules revision: {source.revision}\n".encode()]
    lens_index = None
    if plan is None and role == "reviewer":
        plan = review_plan([lens or "generalist-a"])
    context = (documentation_context(source, target, assignment, base=target_base, plan=plan)
               if target is not None else None)
    requested = []
    for kind, name in (("role", role), ("lens", lens)):
        if name is not None:
            if not NAME.fullmatch(name):
                raise PromptError("invalid " + kind + " name: " + name)
            folder = "roles" if kind == "role" else "lenses"
            requested.append((kind, f"prompts/{folder}/{name}.md"))
    if structured:
        requested = [item for item in requested if item[0] != "lens"]
    if context is not None and structured:
        # Mandatory shared rules own their includes before any lens can.
        requested.insert(1 if role is not None else 0, ("include", "rules/specifications.md"))
    requested.extend(("include", path) for path in includes)
    if structured and lens is not None:
        requested.append(("lens", f"prompts/lenses/{lens}.md"))
    for kind, path in requested:
        expansion.part = len(manifest["parts"]) + 1
        manifest["parts"].append({"kind": kind, "path": relative_path(path)})
        data = expansion.visit(path).encode("utf-8")
        if data:
            if kind == "lens":
                lens_index = len(parts)
            parts.append(data)
    if target is not None:
        data, manifest["target"] = target_rules(target)
        parts.append(data)
        manifest["parts"].append({"kind": "target"})
        if context is not None:
            if not structured:
                expansion.part = len(manifest["parts"]) + 1
                manifest["parts"].append({"kind": "include", "path": "rules/specifications.md"})
                parts.append(expansion.visit("rules/specifications.md").encode("utf-8"))
            parts.append(documentation_part(context))
            manifest["documentation"] = {k: v for k, v in context.items() if k != "content"}
            manifest["parts"].append({"kind": "documentation"})
    elif assignment is not None:
        raise PromptError("documentation assignment requires --target")
    if expansion.shared_declared or role is not None:
        # Loading metadata belongs to the first text part, not a separate pack part.
        if len(parts) > 1:
            parts[1] = expansion.loading().encode() + parts[1]
        else:
            parts.append(expansion.loading().encode().rstrip(b"\n") + b"\n")
    lens_span = None
    if lens_index is not None:
        start = sum(len(ending(p)) + 1 for p in parts[:lens_index] if p)
        lens_span = (start, start + len(ending(parts[lens_index])))
    pack = CompiledPack(b"\n".join(ending(p) for p in parts if p), lens_span)
    manifest.update(files=expansion.files, skipped_repeats=expansion.repeats,
                    omitted_shared_rules=expansion.omitted)
    if budget_bytes is not None:
        if type(budget_bytes) is not int or budget_bytes < 0:
            raise PromptError("pack byte budget must be a nonnegative integer")
        manifest["budget_bytes"] = budget_bytes
    return append_tasks(pack, manifest, tasks)


def structured_task(data):
    """Recognize the preparer's final structured-context heading."""
    return data.rstrip(b"\n").endswith(b"\n# 7. Lens instructions")


def extract_skill_triggers(index_text):
    """Extract canonical INDEX.md precedence rules and 1-hop trigger list."""
    sections = []
    if "## Always load" in index_text:
        preamble = index_text.split("## Always load", 1)[0]
        precedence = [line.strip() for line in preamble.splitlines() if line.strip().startswith("- ")]
        if precedence:
            sections.append("## Instruction precedence\n\n" + "\n".join(precedence))
    if "## Load when the task needs it" in index_text:
        body = index_text.split("## Load when the task needs it", 1)[1].split("\n## ", 1)[0]
        rows = []
        for line in body.splitlines():
            match = re.match(r"^- ([^:]+): load \[([^]]+)\]\(([^)]+)\)\.$", line.strip())
            if match:
                rows.append(f"- {match.group(1)}: `{match.group(3)}` ({match.group(2)})")
        if rows:
            sections.append("## Available skills and task rules (load only when triggered)\n\n" + "\n".join(rows))
    return "\n\n".join(sections) + "\n" if sections else ""


def flatten_relative_links(text):
    """Strip local Markdown pointer links to plain labels while preserving code blocks and URLs."""
    out = []
    in_fence = False
    fence_char = ""

    def replace_links(segment):
        def _sub(match):
            label, target = match.group(1), match.group(2)
            if SCHEME_LINK.match(target):
                return match.group(0)
            return label

        return MARKDOWN_LINK.sub(_sub, segment)

    for line in text.splitlines(keepends=True):
        fence_match = FENCE.match(line)
        if fence_match:
            ch = fence_match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_char = ch
            elif ch == fence_char:
                in_fence = False
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        parts = []
        pos = 0
        for code in INLINE_CODE.finditer(line):
            parts.append(replace_links(line[pos:code.start()]))
            parts.append(code.group(0))
            pos = code.end()
        parts.append(replace_links(line[pos:]))
        out.append("".join(parts))
    return "".join(out)


def compile_profile_modules(expansion, paths, excluded, section_name, module_entries):
    """Expand and flatten one ordered group of cohesive modules."""
    blocks = []
    for raw_path in paths:
        path = relative_path(raw_path)
        if path in excluded or path in expansion.seen:
            continue
        before = len(expansion.files)
        expanded = expansion.visit(path)
        for entry in expansion.files[before:]:
            module_entries.append({**entry, "section": section_name})
        text = flatten_relative_links(expanded).strip()
        if text:
            blocks.append(text.encode("utf-8"))
    return blocks


PACKS_MANIFEST = "prompts/packs.json"
PACK_PROFILE_FIELDS = {"description", "universal", "modules", "tier_modules", "include_skill_triggers"}


def load_pack_profiles(source):
    """Read and validate the compiler's own prompts/packs.json declaration."""
    packs_data, _ = source.read(PACKS_MANIFEST)
    try:
        parsed = json.loads(packs_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PromptError(f"invalid {PACKS_MANIFEST}: {exc}") from exc
    if not isinstance(parsed, dict) or parsed.get("version") != 1:
        raise PromptError(f"{PACKS_MANIFEST}: version must be 1")
    unknown_top = sorted(set(parsed) - {"version", "pack_profiles", "workers"})
    if unknown_top:
        raise PromptError(f"{PACKS_MANIFEST}: unknown field {unknown_top[0]}")
    profiles = parsed.get("pack_profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise PromptError(f"{PACKS_MANIFEST}: pack_profiles must be a non-empty object")
    for pname, entry in profiles.items():
        if not isinstance(entry, dict):
            raise PromptError(f"{PACKS_MANIFEST}: pack_profiles.{pname} must be an object")
        unknown = sorted(set(entry) - PACK_PROFILE_FIELDS)
        if unknown:
            raise PromptError(f"{PACKS_MANIFEST}: pack_profiles.{pname}: unknown field {unknown[0]}")
        for list_field in ("universal", "modules"):
            items = entry.get(list_field, [])
            if not isinstance(items, list) or not all(isinstance(p, str) and p.endswith(".md") for p in items):
                raise PromptError(f"{PACKS_MANIFEST}: pack_profiles.{pname}.{list_field} must list .md paths")
            for p in items:
                relative_path(p)
        tiers = entry.get("tier_modules", {})
        if not isinstance(tiers, dict):
            raise PromptError(f"{PACKS_MANIFEST}: pack_profiles.{pname}.tier_modules must be an object")
        for tier_name, tier_items in tiers.items():
            if tier_name not in PROFILE_TIERS:
                raise PromptError(
                    f"{PACKS_MANIFEST}: pack_profiles.{pname}.tier_modules.{tier_name}: invalid tier; allowed: {', '.join(PROFILE_TIERS)}")
            if not isinstance(tier_items, list) or not all(isinstance(p, str) and p.endswith(".md") for p in tier_items):
                raise PromptError(
                    f"{PACKS_MANIFEST}: pack_profiles.{pname}.tier_modules.{tier_name} must list .md paths")
            for p in tier_items:
                relative_path(p)
        triggers = entry.get("include_skill_triggers", False)
        if not isinstance(triggers, bool):
            raise PromptError(f"{PACKS_MANIFEST}: pack_profiles.{pname}.include_skill_triggers must be boolean")
    return profiles


WORKER_ACCESS = ("read-only", "write", "task")
TOOL_PROFILES = ("coding", "review", "security", None)
# Instructions that only help when the launcher supplies the worker's tool profile.
TOOL_RULES = "prompts/util/code-intel-review.md"


def load_worker(source, name):
    """One worker's prompt, access and tool profile: what a dispatcher or harness needs to start it."""
    load_pack_profiles(source)
    workers = json.loads(source.read(PACKS_MANIFEST)[0].decode("utf-8")).get("workers", {})
    if not isinstance(workers, dict) or name not in workers:
        available = ", ".join(sorted(workers)) if isinstance(workers, dict) else ""
        raise PromptError(f"unknown worker {name!r}; available: {available or 'none'}")
    entry = workers[name]
    omit = entry.get("omit", []) if isinstance(entry, dict) else None
    if (not isinstance(omit, list) or not all(isinstance(path, str) for path in omit) or
            set(entry) - {"omit"} not in ({"role", "access", "tool_profile"}, {"profile", "access", "tool_profile"}) or
            entry["access"] not in WORKER_ACCESS or entry["tool_profile"] not in TOOL_PROFILES):
        raise PromptError(f"{PACKS_MANIFEST}: workers.{name} needs role or profile, access and tool_profile")
    for path in omit:
        source.read(path)  # A renamed file must fail here, not silently return to the pack.
    return entry


def build_profile_pack(source, *, profile, tier="frontier", includes=(), excludes=(),
                       tasks=(), target=None, assignment=None, target_base=None,
                       plan=None, budget_bytes=None):
    """Compile a flat, zero-hop, prefix-cache-first pack from prompts/packs.json."""
    if tier not in PROFILE_TIERS:
        raise PromptError(f"invalid tier {tier!r}; allowed: {', '.join(PROFILE_TIERS)}")
    profiles = load_pack_profiles(source)
    if profile not in profiles:
        available = ", ".join(sorted(profiles)) or "none"
        raise PromptError(f"unknown pack profile {profile!r}; available: {available}")
    spec = profiles[profile]
    excluded = {relative_path(p) for p in excludes}
    expansion = Expansion(source, session=False, excludes=excluded)
    module_entries = []

    universal_blocks = compile_profile_modules(
        expansion, spec.get("universal", ()), excluded, "universal", module_entries)
    task_blocks = compile_profile_modules(
        expansion, spec.get("modules", ()), excluded, "profile", module_entries)
    tier_paths = (spec.get("tier_modules") or {}).get(tier, ())
    task_blocks.extend(compile_profile_modules(
        expansion, tier_paths, excluded, "tier", module_entries))
    if includes:
        task_blocks.extend(compile_profile_modules(
            expansion, includes, excluded, "include", module_entries))
    if spec.get("include_skill_triggers") and "INDEX.md" not in excluded:
        index_data, index_entry = source.read("INDEX.md")
        triggers = extract_skill_triggers(index_data.decode("utf-8")).strip()
        if triggers:
            module_entries.append({**index_entry, "section": "triggers"})
            task_blocks.append(triggers.encode("utf-8"))

    non_task_parts = []
    if universal_blocks:
        non_task_parts.append(b"\n\n".join(universal_blocks))
    if task_blocks:
        non_task_parts.append(b"\n\n".join(task_blocks))
    prefix_bytes = ending(b"\n\n".join(non_task_parts))

    target_info = None
    doc_manifest = None
    emitted_parts = [prefix_bytes] if prefix_bytes else []
    if profile == "pr_review" and plan is None:
        plan = review_plan(["generalist-a"])
    if target is not None:
        if isinstance(source, Commit) and target.repo.resolve() == source.repo.resolve():
            target.batch_owner = source.batch_owner
        repo_bytes, target_info = target_rules(target)
        emitted_parts.append(ending(repo_bytes))
        context = documentation_context(source, target, assignment, base=target_base, plan=plan)
        if context is not None:
            if "rules/specifications.md" in excluded:
                raise PromptError("cannot exclude rules/specifications.md when mandatory documentation is selected")
            spec_blocks = compile_profile_modules(
                expansion, ("rules/specifications.md",), excluded, "documentation", module_entries)
            for block in spec_blocks:
                emitted_parts.append(ending(block))
            doc_manifest = {k: v for k, v in context.items() if k != "content"}
            emitted_parts.append(ending(documentation_part(context)))
    elif assignment is not None:
        raise PromptError("documentation assignment requires --target")

    task_manifest = []
    task_blobs = []
    for file, name in tasks:
        data = Path(file).read_bytes()
        data.decode("utf-8")
        task_manifest.append({"source": logical_source(name), **fingerprint(data)})
        if data:
            task_blobs.append(data)
    for idx, data in enumerate(task_blobs):
        if idx < len(task_blobs) - 1:
            trimmed = data.rstrip(b"\n")
            if trimmed:
                emitted_parts.append(trimmed + b"\n")
        else:
            emitted_parts.append(ending(data))

    pack = b"\n".join(emitted_parts)
    if budget_bytes is not None:
        if type(budget_bytes) is not int or budget_bytes < 0:
            raise PromptError("pack byte budget must be a nonnegative integer")
        if len(pack) > budget_bytes:
            raise PromptError(
                f"D25 complete pack requires {len(pack)} UTF-8 bytes; available budget is {budget_bytes}")

    compiler_entry = source.compiler()
    manifest = {
        "format": 2,
        "mode": "profile",
        "profile": profile,
        "tier": tier,
        "compiler": compiler_entry,
        "house_rules_revision": getattr(source, "revision", None),
        "prefix": fingerprint(prefix_bytes),
        "modules": module_entries,
        "excluded": sorted(excluded),
        "skipped_repeats": expansion.repeats,
        "target": target_info,
        "tasks": task_manifest,
        "pack": fingerprint(pack),
    }
    if doc_manifest is not None:
        manifest["documentation"] = doc_manifest
    if budget_bytes is not None:
        manifest["budget_bytes"] = budget_bytes
    return pack, manifest


def append_tasks(pack, manifest, tasks):
    """Finish a compiled pack with literal tasks, without rereading pinned inputs."""
    parts = []
    lens_span = getattr(pack, "lens_span", None)
    lens_last = getattr(pack, "lens_last", False)
    for file, name in tasks:
        data = ending(Path(file).read_bytes())
        data.decode("utf-8")
        manifest["parts"].append({"kind": "task", "source": logical_source(name), **fingerprint(data)})
        if data:
            parts.append(data)
            # The preparer's existing final heading also identifies structured
            # context when its change had to fall back to pack for size.
            lens_last |= structured_task(data)
    if lens_span is not None and lens_last:
        start, end = lens_span
        lens = pack[start:end]
        parts = [part for part in (pack[:start].removesuffix(b"\n"),
                                  pack[end:].removeprefix(b"\n"), *parts) if part]
        prefix = b"\n".join(parts)
        pack = CompiledPack(b"\n".join((prefix, lens)), (len(prefix) + 1, len(prefix) + 1 + len(lens)), True)
        old_parts = list(manifest["parts"])
        lens_part = next(part for part in old_parts if part["kind"] == "lens")
        manifest["parts"] = [part for part in old_parts if part is not lens_part] + [lens_part]
        for repeat in manifest["skipped_repeats"]:
            part = old_parts[repeat["part"] - 1]
            repeat["part"] = next(n for n, entry in enumerate(manifest["parts"], 1) if entry is part)
    else:
        pack = CompiledPack(b"\n".join([pack, *parts]), lens_span, lens_last)
    if "budget_bytes" in manifest and len(pack) > manifest["budget_bytes"]:
        raise PromptError(f"D25 complete pack requires {len(pack)} UTF-8 bytes; available budget is {manifest['budget_bytes']}")
    manifest["pack"] = fingerprint(pack)
    return pack, manifest


def manifest_bytes(manifest):
    """Stable JSON for an exact compiled-input record."""
    return (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")


def publish(destination, pack, manifest):
    """Publish both artifacts together through one sibling directory rename."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise PromptError("output destination exists: " + str(destination))
    staging = Path(tempfile.mkdtemp(prefix="." + destination.name + "-", dir=destination.parent))
    try:
        (staging / "pack.txt").write_bytes(pack)
        (staging / "manifest.json").write_bytes(manifest_bytes(manifest))
        # Recheck after writing; a concurrent destination must never be overwritten.
        if destination.exists() or destination.is_symlink():
            raise PromptError("output destination exists: " + str(destination))
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


class Parser(argparse.ArgumentParser):
    """All invalid input has the same one-line failure contract."""

    def error(self, message):
        raise PromptError(message)


class TaskOption(argparse.Action):
    """Retain task order and enforce immediately adjacent source annotations."""

    def __call__(self, parser, namespace, value, option_string=None):
        tasks = list(namespace.tasks or [])
        if option_string == "--task":
            tasks.append((value, "inline"))
        else:
            tasks[-1] = (tasks[-1][0], logical_source(value))
        namespace.tasks = tasks


def preparer_context(request):
    """Keep legacy preparer compilation here while reporting remains standalone."""
    common, instructions, target_rules_text, context, sections = "", "", "", None, None
    reservation = 0
    role = request.get("role", "reviewer")
    if role not in ("reviewer", "triager"):
        raise PromptError("invalid preparer role: " + str(role))
    if request["full"]:
        common, instructions, _ = expand_role(f"prompts/roles/{role}.md", root=ROOT)
        if role == "reviewer":
            lens, _ = expand(file="prompts/lenses/" + request["lens"] + ".md")
            for reviewer in request.get("reservation_reviewers", []):
                selected, _ = expand(file="prompts/lenses/" + reviewer + ".md")
                reservation = max(reservation, len(selected) - len(lens))
            instructions = instructions.rstrip("\n") + "\n\n" + lens
            if request.get("check"):
                # Every lens of a check round ends with the same check-round rules.
                check_round, _ = expand(file="prompts/util/check-round.md")
                instructions = instructions.rstrip("\n") + "\n\n" + check_round
    if (request["full"] and request.get("repo") and request.get("head")) or request["documentation"]:
        with Commit(request["repo"], request["head"]) as target:
            if request["full"]:
                rules_bytes, _ = target_rules(target)
                target_rules_text = rules_bytes.decode("utf-8").rstrip("\n")
            if request["documentation"]:
                assignment = Path(request["assignment"]).read_bytes() if request["assignment"] else None
                selected = documentation_context(WorkingTree(ROOT), target, assignment, base=request["base"],
                                                 plan=(review_plan(request.get("reviewers") or [request["lens"]])
                                                       if role == "reviewer" else None),
                                                 derive_assignment=request.get("derive", False))
                if selected is not None:
                    context = documentation_part(selected).decode("utf-8")
                    sections = selected["manifest"]["assignment"]["sections"]
    return dict(common=common, instructions=instructions, target_rules=target_rules_text,
                documentation=context, sections=sections, reservation=reservation)


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", nargs="?")
    parser.add_argument("--preparer-context", help=argparse.SUPPRESS)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--session", action="store_true")
    for option in ("rev", "repo", "role", "lens", "profile", "worker", "target", "target-rev", "target-base", "out", "manifest", "assignment"):
        parser.add_argument("--" + option)
    parser.add_argument("--tier", choices=PROFILE_TIERS)
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--budget-bytes", type=int)
    parser.add_argument("--reviewers", nargs="+", help="complete round reviewer list for shared documentation context")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--task", dest="tasks", action=TaskOption)
    parser.add_argument("--task-source", dest="tasks", action=TaskOption)
    parser.add_argument("--no-target", action="store_true")
    parser.add_argument("--no-tools", action="store_true", help="the launcher supplies no code-intelligence server")
    try:
        argv = list(sys.argv[1:] if argv is None else argv)
        # argparse actions see values, not intervening options: validate adjacency first.
        for n, token in enumerate(argv):
            if token == "--task-source" or token.startswith("--task-source="):
                preceding_task = ((n >= 2 and argv[n - 2] == "--task" and not argv[n - 1].startswith("--")) or
                                  (n >= 1 and argv[n - 1].startswith("--task=")))
                if not preceding_task:
                    raise PromptError("--task-source requires an immediately preceding --task")
        args = parser.parse_args(argv)
        if args.preparer_context is not None:
            sys.stdout.write(json.dumps(preparer_context(json.loads(args.preparer_context))))
            return 0
        for option in ("rev", "repo", "profile", "target", "target_rev", "target_base", "out", "manifest", "assignment"):
            if getattr(args, option) == "":
                raise PromptError("--" + option.replace("_", "-") + " must not be empty")
        worker, omitted = None, []
        if args.no_tools and args.worker is None:
            raise PromptError("--no-tools requires --worker")
        if args.worker is not None:
            if args.role is not None or args.profile is not None or args.file is not None or args.session:
                raise PromptError("--worker cannot be combined with --role, --profile, --session, or an entry file")
            if args.rev is None:
                raise PromptError("--worker requires --rev")
            with Commit(args.repo if args.repo is not None else ROOT, args.rev) as packs:
                worker = load_worker(packs, args.worker)
            args.role, args.profile = worker.get("role"), worker.get("profile")
            omitted = [*worker.get("omit", []), *([TOOL_RULES] if args.no_tools else [])]
        if args.profile is not None:
            if args.role is not None or args.lens is not None or args.file is not None or args.session:
                raise PromptError("--profile cannot be combined with --role, --lens, --session, or an entry file")
            if args.target is not None and args.no_target:
                raise PromptError("--target and --no-target are mutually exclusive")
            if args.list and (args.out is not None or args.manifest is not None):
                raise PromptError("--list cannot be combined with --out or --manifest")
            if (args.target_rev is not None or args.target_base is not None) and args.target is None:
                raise PromptError("--target-rev and --target-base require --target")
            if args.out is not None and args.manifest is not None:
                raise PromptError("--out and --manifest are mutually exclusive")
            if args.out is not None and args.rev is None:
                raise PromptError("--out requires --rev for dispatch publication")
            if not sys.stdin.isatty() and sys.stdin.buffer.read(1):
                raise PromptError("standard-input text cannot be combined with pack parts; pass input via --task")
            with ExitStack() as stack:
                repo_root = Path(args.repo) if args.repo is not None else ROOT
                source = (stack.enter_context(Commit(repo_root, args.rev))
                          if args.rev is not None else WorkingTree(repo_root))
                if args.rev is not None:
                    source.compiler()
                target = (stack.enter_context(Commit(args.target, args.target_rev if args.target_rev is not None else "HEAD"))
                          if args.target is not None else None)
                output, manifest = build_profile_pack(
                    source, profile=args.profile, tier=args.tier or "frontier",
                    includes=args.include, excludes=[*args.exclude, *omitted], tasks=args.tasks or (),
                    target=target, assignment=Path(args.assignment).read_bytes() if args.assignment else None,
                    target_base=args.target_base, plan=review_plan(args.reviewers) if args.reviewers else None,
                    budget_bytes=args.budget_bytes)
                used = [e["path"] for e in manifest["modules"]]
        else:
            if args.tier is not None or args.exclude:
                raise PromptError("--tier and --exclude require --profile")
            pack_mode = bool(args.role is not None or args.lens is not None or args.include or args.tasks or
                             args.target is not None or args.no_target or args.out is not None or
                             args.assignment is not None or args.budget_bytes is not None or args.reviewers is not None)
            if (pack_mode or args.manifest is not None or args.target_rev is not None or args.repo is not None) and args.rev is None:
                raise PromptError("--rev is required for pack mode and manifest output")
            if args.out is not None and args.manifest is not None:
                raise PromptError("--out and --manifest are mutually exclusive")
            if pack_mode and args.file is not None:
                raise PromptError("entry file cannot be combined with pack parts")
            if pack_mode and ((args.target is not None) + args.no_target != 1):
                raise PromptError("pack mode requires exactly one of --target or --no-target")
            if (args.target_rev is not None or args.target_base is not None) and args.target is None:
                raise PromptError("--target-rev and --target-base require --target")
            if pack_mode and not sys.stdin.isatty() and sys.stdin.buffer.read(1):
                raise PromptError("standard-input text cannot be combined with pack parts")
            with ExitStack() as stack:
                source = (stack.enter_context(Commit(args.repo if args.repo is not None else ROOT, args.rev))
                          if args.rev is not None else WorkingTree(ROOT))
                if pack_mode:
                    target = (stack.enter_context(Commit(args.target, args.target_rev if args.target_rev is not None else "HEAD"))
                              if args.target is not None else None)
                    output, manifest = build_pack(source, role=args.role, lens=args.lens, includes=args.include,
                                                  tasks=args.tasks or (), target=target, omit_shared_rules=args.session,
                                                  assignment=Path(args.assignment).read_bytes() if args.assignment else None,
                                                  budget_bytes=args.budget_bytes, target_base=args.target_base,
                                                  excludes=omitted, plan=review_plan(args.reviewers) if args.reviewers else None)
                    used = [e["path"] for e in manifest["files"]]
                else:
                    compiler = source.compiler() if args.rev is not None else None
                    text = None if args.file else sys.stdin.buffer.read().decode("utf-8")
                    expansion = Expansion(source, args.session)
                    result = expansion.expand(text, args.file)
                    output = result.encode("utf-8")
                    used = [e["path"] for e in expansion.files]
                    manifest = {"format": 1, "compiler": compiler, "house_rules_revision": source.revision if args.rev is not None else None,
                                "files": expansion.files, "parts": [], "target": None,
                                "omitted_shared_rules": expansion.omitted, "skipped_repeats": expansion.repeats,
                                "pack": fingerprint(output)}
        if worker is not None:
            manifest["worker"] = {"name": args.worker, "access": worker["access"],
                                  "tool_profile": None if args.no_tools else worker["tool_profile"],
                                  "omitted": omitted}
        # Close and check every Git reader before any output is written.
        if args.list:
            output = "".join(path + "\n" for path in used).encode()
            manifest["pack"] = fingerprint(output)
        if args.out is not None:
            publish(args.out, output, manifest)
        else:
            if args.manifest is not None:
                Path(args.manifest).write_bytes(manifest_bytes(manifest))
            sys.stdout.buffer.write(output)
            sys.stdout.buffer.flush()
        return 0
    except (PromptError, OSError, UnicodeError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print("prompt: " + " ".join(str(exc).splitlines()), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
