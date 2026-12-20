#!/usr/bin/env python3
"""Assemble declarative Level-2 plugin bundles and Codex skill links from the neutral House Rules core."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys

import house_rules
import session_context
import sync


TARGETS = ("agy", "claude-code", "codex")
HOOK_COMMAND_SCRIPT = re.compile(r"<HOUSE_RULES_ROOT>/([A-Za-z0-9_./-]+)")
DOCS = ("INDEX.md", "PREFERENCES.md", "STRUCTURE.md", "INSTALL-AGENTS.md",
        "CUSTOM.md", "CUSTOM-INDEX.example.md")


def render_markdown(text, house_rules_root, custom_root):
    rendered = text.replace("<HOUSE_RULES_ROOT>", str(house_rules_root))
    rendered = rendered.replace("<CUSTOM_INDEX>", str(custom_root / "INDEX.md"))
    return rendered.replace("<CUSTOM_RULES_DIR>", str(custom_root / "rules"))


def render_hooks_json(text, python_executable, house_rules_root):
    quoted_python = shlex.quote(str(python_executable))

    def replace_script(match):
        return shlex.quote(str(house_rules_root / match.group(1)))

    def transform(node):
        if isinstance(node, str):
            return HOOK_COMMAND_SCRIPT.sub(replace_script, node.replace("<PYTHON>", quoted_python))
        if isinstance(node, list):
            return [transform(item) for item in node]
        if isinstance(node, dict):
            return {key: transform(value) for key, value in node.items()}
        return node

    return json.dumps(transform(json.loads(text)), indent=2) + "\n"


def discover_skills(source_root, *, include_custom=False, custom_root=None):
    """Collect public skills and optional custom/skills entries (custom wins on name conflict)."""
    skills = {}
    bases = [source_root / "skills"]
    if include_custom:
        overlay_root = Path(custom_root) if custom_root is not None else source_root / "custom"
        bases.append(overlay_root / "skills")
    for base in bases:
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            skill_file = entry / "SKILL.md"
            if entry.is_dir() and skill_file.is_file():
                skills[entry.name] = entry.resolve()
    return dict(sorted(skills.items()))


def copy_skill_tree(src, dst):
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))


def copy_custom_rules(source_root, rules_dir, *, custom_root=None):
    overlay_root = Path(custom_root) if custom_root is not None else source_root / "custom"
    copied = []
    custom_index = overlay_root / "INDEX.md"
    if custom_index.is_file():
        target = rules_dir / "custom-INDEX.md"
        shutil.copy2(custom_index, target)
        copied.append(target)
    custom_rules_dir = overlay_root / "rules"
    if custom_rules_dir.is_dir():
        dest_dir = rules_dir / "custom"
        dest_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(custom_rules_dir.glob("*.md")):
            if item.is_file():
                target = dest_dir / item.name
                shutil.copy2(item, target)
                copied.append(target)
    return copied


def materialize_skills(skills, skills_dir):
    skills_dir.mkdir(parents=True, exist_ok=True)
    for name, src in skills.items():
        copy_skill_tree(src, skills_dir / name)


def copy_prompts_tree(source_root, bundle):
    prompts_dir = source_root / "prompts"
    if prompts_dir.is_dir():
        shutil.copytree(prompts_dir, bundle / "prompts",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))


def copy_governing_docs(source_root, bundle, *, copy_rules=True):
    for name in DOCS:
        if (source_root / name).is_file():
            shutil.copy2(source_root / name, bundle / name)
    for directory in (("rules", "docs") if copy_rules else ("docs",)):
        src = source_root / directory
        if src.is_dir():
            shutil.copytree(src, bundle / directory, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    copy_prompts_tree(source_root, bundle)


def generated_hooks(product, python_executable, house_rules_root, command):
    on, log = sync.build_hook_settings(house_rules_root)
    hook_command = command or str(house_rules_root / "scripts" / "house_rules.py")
    entries = {"SessionStart": [session_context.hooks(
        product, python_executable, house_rules_root, house_rules=hook_command)]}
    if on:
        entries["PreToolUse"] = [session_context.build_hook(
            product, python_executable, house_rules_root, log=log)]
    if command is None:
        for entry in entries["SessionStart"]:
            for handler in entry["hooks"]:
                handler["command"] = shlex.join([
                    str(python_executable), "-I", *shlex.split(handler["command"])])
    return json.dumps({"hooks": entries}, indent=2) + "\n"


def machine_overlay(house_rules_root):
    configured = house_rules.config_home() / "custom"
    return configured if (configured / "INDEX.md").is_file() else house_rules_root / "custom"


def check_policy_root(custom_root, machine_root):
    if (custom_root / "INDEX.md").is_file() or any((custom_root / "rules").glob("*.md")):
        if not (machine_root / "INDEX.md").is_file() or custom_root.resolve() != machine_root.resolve():
            raise ValueError(f"custom policy root {custom_root} cannot be delivered by generated hooks; "
                             f"make the complete overlay available at {machine_root} or run "
                             f"<checkout>/scripts/house_rules.py install from the overlay checkout")


def assemble_agy(source_root, out_dir, *, python_executable, house_rules_root,
                 include_custom=False, custom_root=None):
    template_dir = source_root / "plugins" / "agy"
    bundle = out_dir / "agy"
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / "rules").mkdir(parents=True)
    copy_governing_docs(source_root, bundle, copy_rules=False)
    for rule in (source_root / "rules").glob("*.md"):
        (bundle / "rules" / rule.name).write_text(
            "---\ntrigger: manual\n---\n" + rule.read_text(encoding="utf-8"), encoding="utf-8")
    shutil.copy2(template_dir / "plugin.json", bundle / "plugin.json")
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    (bundle / "hooks.json").write_text(
        render_hooks_json((template_dir / "hooks.json").read_text(encoding="utf-8"),
                          python_executable, house_rules_root),
        encoding="utf-8",
    )
    overlay_root = Path(custom_root) if custom_root is not None else house_rules_root / "custom"
    agents_text = (template_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    if not include_custom:
        agents_text = "\n".join(line for line in agents_text.split("\n") if "<CUSTOM_INDEX>" not in line)
        agents_text = agents_text.replace("4. Load task skills", "3. Load task skills")
    (bundle / "rules" / "AGENTS.md").write_text(
        render_markdown(agents_text, house_rules_root, overlay_root),
        encoding="utf-8",
    )
    skills = discover_skills(source_root, include_custom=include_custom, custom_root=overlay_root)
    materialize_skills(skills, bundle / "skills")
    return {"target": "agy", "bundle": str(bundle), "skills": sorted(skills)}


def assemble_claude_code(source_root, out_dir, *, python_executable, house_rules_root,
                         include_custom=False, custom_root=None, command=None):
    template_dir = source_root / "plugins" / "claude-code"
    bundle = out_dir / "claude-code"
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / ".claude-plugin").mkdir(parents=True)
    (bundle / "hooks").mkdir(parents=True)
    (bundle / "rules").mkdir(parents=True)
    copy_governing_docs(source_root, bundle)
    shutil.copy2(template_dir / ".claude-plugin" / "plugin.json",
                 bundle / ".claude-plugin" / "plugin.json")
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    license_file = source_root / "LICENSE"
    if license_file.is_file():
        shutil.copy2(license_file, bundle / "LICENSE")
    (bundle / "hooks" / "hooks.json").write_text(
        generated_hooks("claude", python_executable, house_rules_root, command),
        encoding="utf-8",
    )
    if include_custom:
        copy_custom_rules(source_root, bundle / "rules", custom_root=house_rules.config_home() / "custom")
    skills = discover_skills(source_root, include_custom=include_custom, custom_root=custom_root)
    materialize_skills(skills, bundle / "skills")
    return {"target": "claude-code", "bundle": str(bundle), "skills": sorted(skills)}


def is_owned_skill_link(dest, skill_name, allowed_skill_roots):
    if not dest.is_symlink():
        return not dest.exists()
    raw_target = Path(os.readlink(dest))
    if raw_target.name != skill_name:
        return False
    raw_parent = (dest.parent / raw_target).parent if not raw_target.is_absolute() else raw_target.parent
    candidates = {Path(os.path.abspath(raw_parent))}
    if raw_parent.exists():
        candidates.add(raw_parent.resolve())
    allowed = set()
    for root in allowed_skill_roots:
        allowed.add(Path(os.path.abspath(root)))
        if root.exists():
            allowed.add(root.resolve())
    return bool(candidates & allowed)


def link_codex_skills(skills, agents_skills_dir, allowed_skill_roots, *, dry_run=False):
    agents_skills_dir = Path(agents_skills_dir)
    if not dry_run:
        agents_skills_dir.mkdir(parents=True, exist_ok=True)
    planned_link, planned_unlink, unchanged, skipped = [], [], [], []
    for dest in sorted(agents_skills_dir.iterdir()) if agents_skills_dir.is_dir() else ():
        if dest.name not in skills and dest.is_symlink() and is_owned_skill_link(
                dest, dest.name, allowed_skill_roots):
            planned_unlink.append(dest.name)
            if not dry_run:
                dest.unlink()
    for name, src in skills.items():
        dest = agents_skills_dir / name
        if dest.is_symlink() or dest.exists():
            if not is_owned_skill_link(dest, name, allowed_skill_roots):
                skipped.append({"name": name, "reason": "conflict with non-house-rules entry"})
                continue
            if dest.is_symlink() and Path(os.readlink(dest)) == src:
                unchanged.append(name)
                continue
            if not dry_run:
                dest.unlink()
        if not dry_run:
            dest.symlink_to(src)
        planned_link.append(name)
    return {"dry_run": dry_run, "planned_link": planned_link,
            "planned_unlink": planned_unlink, "unchanged": unchanged, "skipped": skipped}


def assemble_codex(source_root, out_dir, *, python_executable, house_rules_root,
                   include_custom=False, custom_root=None,
                   codex_skills_dir=None, dry_run=False, command=None):
    template_dir = source_root / "plugins" / "codex"
    bundle = out_dir / "codex"
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    (bundle / "hooks.json").write_text(
        generated_hooks("codex", python_executable, house_rules_root, command),
        encoding="utf-8",
    )
    skills = discover_skills(source_root, include_custom=include_custom, custom_root=custom_root)
    (bundle / "skills-manifest.json").write_text(
        json.dumps({name: str(path) for name, path in skills.items()}, indent=2) + "\n",
        encoding="utf-8",
    )
    report = {"target": "codex", "bundle": str(bundle), "skills": sorted(skills)}
    if codex_skills_dir is not None:
        overlay_root = Path(custom_root) if custom_root is not None else source_root / "custom"
        allowed_roots = [
            source_root / "skills",
            house_rules_root / "skills",
            overlay_root / "skills",
            house_rules_root / "custom" / "skills",
        ]
        receipt = house_rules.config_home() / "codex-plugin-links.json"
        records = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
        allowed_roots.extend(Path(root) for root in records.get(str(Path(codex_skills_dir).resolve()), []))
        report["link_result"] = link_codex_skills(
            skills, codex_skills_dir, allowed_roots, dry_run=dry_run
        )
        if not dry_run:
            records[str(Path(codex_skills_dir).resolve())] = [str((overlay_root / "skills").resolve())]
            receipt.parent.mkdir(parents=True, exist_ok=True)
            receipt.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    return report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument("--house-rules-root", type=Path,
                        help="House Rules checkout path referenced in adapters/hooks (defaults to --source-root)")
    parser.add_argument("--python", default=sys.executable,
                        help="Python interpreter path embedded in generated hooks.json")
    parser.add_argument("--command", type=Path,
                        help="Absolute path to an executable house-rules command")
    parser.add_argument("--target", choices=(*TARGETS, "all"), default="all")
    parser.add_argument("--out", default=Path(".tmp/plugins"), type=Path)
    parser.add_argument("--include-custom", action="store_true",
                        help="Include custom/skills and custom/rules overlay if present")
    parser.add_argument("--custom-root", type=Path,
                        help="Custom overlay: defaults to <house-rules-root>/custom for agy; "
                             "for claude-code and codex, defaults to house_rules.config_home()/custom "
                             "when INDEX.md exists there, else <house-rules-root>/custom "
                             "(policies require the global index)")
    parser.add_argument("--link-codex-skills", type=Path,
                        help="Optional ~/.agents/skills destination to symlink discovered skills")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview --link-codex-skills changes without modifying the target directory")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    source_root = args.source_root.resolve()
    # Preserve symlinked checkouts (e.g. a stable main symlink) passed via --house-rules-root.
    house_rules_root = Path(os.path.abspath(args.house_rules_root)) if args.house_rules_root else source_root
    out_dir = args.out if args.out.is_absolute() else (source_root / args.out)
    custom_root = args.custom_root.resolve() if args.custom_root else None
    selected = TARGETS if args.target == "all" else (args.target,)
    overlay_root = custom_root or house_rules_root / "custom"
    machine_root = machine_overlay(house_rules_root)
    runtime_root = house_rules_root.resolve()
    if out_dir.resolve() in (source_root, runtime_root):
        raise ValueError(f"output path {out_dir.resolve()} overlaps assembly input checkout")
    inputs = [path.resolve() for path in (overlay_root, machine_root,
              *(source_root / name for name in ("plugins", "skills", "prompts", "rules", "docs")),
              *(house_rules_root / name for name in ("plugins", "skills", "prompts", "rules", "docs", "custom")))]
    for target in selected:
        bundle = (out_dir / target).resolve()
        if any(bundle == root or bundle in root.parents
               for root in (source_root, runtime_root, Path(os.path.abspath(house_rules_root)))):
            raise ValueError(f"bundle path {bundle} overlaps assembly input checkout")
        for source in inputs:
            if bundle == source or bundle in source.parents or source in bundle.parents:
                raise ValueError(f"bundle path {bundle} overlaps assembly input {source}")
    detected = shutil.which("house-rules") if args.command is None else None
    command = args.command or (Path(detected) if detected and Path(detected).is_absolute() and
                               os.access(detected, os.X_OK) else None)
    if args.command and (command.name != "house-rules" or not command.is_absolute() or
                         not command.is_file() or not os.access(command, os.X_OK)):
        raise ValueError("--command needs an executable absolute path to house-rules")
    if args.include_custom and any(target in selected for target in ("claude-code", "codex")):
        configured_root = house_rules.config_home() / "custom"
        effective_overlay = custom_root if custom_root is not None else machine_root
        check_policy_root(effective_overlay, configured_root)
        if "claude-code" in selected:
            check_policy_root(configured_root, configured_root)
    results = []
    if "agy" in selected:
        results.append(assemble_agy(
            source_root, out_dir, python_executable=args.python,
            house_rules_root=house_rules_root, include_custom=args.include_custom,
            custom_root=custom_root,
        ))
    if "claude-code" in selected:
        results.append(assemble_claude_code(
            source_root, out_dir, python_executable=args.python,
            house_rules_root=house_rules_root, include_custom=args.include_custom,
            custom_root=custom_root or machine_root, command=str(command) if command else None,
        ))
    if "codex" in selected:
        results.append(assemble_codex(
            source_root, out_dir, python_executable=args.python,
            house_rules_root=house_rules_root, include_custom=args.include_custom,
            custom_root=custom_root or machine_root, codex_skills_dir=args.link_codex_skills,
            dry_run=args.dry_run, command=str(command) if command else None,
        ))
    if args.json:
        print(json.dumps({"results": results}, indent=2))
    else:
        for item in results:
            print(f"{item['target']}: {item['bundle']} ({len(item['skills'])} skills)")
            if "link_result" in item:
                link_res = item["link_result"]
                labels = ("planned_link", "planned_unlink") if link_res["dry_run"] else ("linked", "unlinked")
                print(f"  {'dry-run: ' if link_res['dry_run'] else ''}{labels[0]}={len(link_res['planned_link'])} "
                      f"{labels[1]}={len(link_res['planned_unlink'])} "
                      f"unchanged={len(link_res['unchanged'])} skipped={len(link_res['skipped'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
