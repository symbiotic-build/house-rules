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


TARGETS = ("agy", "claude-code", "codex")
HOOK_COMMAND_SCRIPT = re.compile(r"<HOUSE_RULES_ROOT>/([A-Za-z0-9_./-]+)")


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


def materialize_skills(skills, skills_dir, *, link_mode="copy"):
    skills_dir.mkdir(parents=True, exist_ok=True)
    for name, src in skills.items():
        dst = skills_dir / name
        if link_mode == "symlink":
            if dst.is_symlink() or dst.is_file():
                dst.unlink()
            elif dst.exists():
                shutil.rmtree(dst)
            dst.symlink_to(src)
        else:
            copy_skill_tree(src, dst)


def copy_prompts_tree(source_root, bundle):
    prompts_dir = source_root / "prompts"
    if prompts_dir.is_dir():
        shutil.copytree(prompts_dir, bundle / "prompts",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))


def assemble_agy(source_root, out_dir, *, python_executable, house_rules_root,
                 include_custom=False, custom_root=None):
    template_dir = source_root / "plugins" / "agy"
    bundle = out_dir / "agy"
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / "rules").mkdir(parents=True)
    shutil.copy2(template_dir / "plugin.json", bundle / "plugin.json")
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    (bundle / "hooks.json").write_text(
        render_hooks_json((template_dir / "hooks.json").read_text(encoding="utf-8"),
                          python_executable, house_rules_root),
        encoding="utf-8",
    )
    overlay_root = Path(custom_root) if custom_root is not None else house_rules_root / "custom"
    (bundle / "rules" / "AGENTS.md").write_text(
        render_markdown((template_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8"),
                        house_rules_root, overlay_root),
        encoding="utf-8",
    )
    copy_prompts_tree(source_root, bundle)
    skills = discover_skills(source_root, include_custom=include_custom, custom_root=custom_root)
    materialize_skills(skills, bundle / "skills", link_mode="copy")
    return {"target": "agy", "bundle": str(bundle), "skills": sorted(skills)}


def assemble_claude_code(source_root, out_dir, *, python_executable, house_rules_root,
                         include_custom=False, custom_root=None):
    template_dir = source_root / "plugins" / "claude-code"
    bundle = out_dir / "claude-code"
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / ".claude-plugin").mkdir(parents=True)
    (bundle / "hooks").mkdir(parents=True)
    (bundle / "rules").mkdir(parents=True)
    shutil.copy2(template_dir / ".claude-plugin" / "plugin.json",
                 bundle / ".claude-plugin" / "plugin.json")
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    license_file = source_root / "LICENSE"
    if license_file.is_file():
        shutil.copy2(license_file, bundle / "LICENSE")
    (bundle / "hooks" / "hooks.json").write_text(
        render_hooks_json((template_dir / "hooks" / "hooks.json").read_text(encoding="utf-8"),
                          python_executable, house_rules_root),
        encoding="utf-8",
    )
    copy_prompts_tree(source_root, bundle)
    for doc_name in ("INDEX.md", "PREFERENCES.md", "STRUCTURE.md"):
        src_doc = source_root / doc_name
        if src_doc.is_file():
            shutil.copy2(src_doc, bundle / "rules" / doc_name)
    core_rules = source_root / "rules"
    if core_rules.is_dir():
        for rule in sorted(core_rules.glob("*.md")):
            shutil.copy2(rule, bundle / "rules" / rule.name)
    if include_custom:
        copy_custom_rules(source_root, bundle / "rules", custom_root=custom_root)
    skills = discover_skills(source_root, include_custom=include_custom, custom_root=custom_root)
    materialize_skills(skills, bundle / "skills", link_mode="copy")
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
    linked, skipped = [], []
    for name, src in skills.items():
        dest = agents_skills_dir / name
        if dest.is_symlink() or dest.exists():
            if not is_owned_skill_link(dest, name, allowed_skill_roots):
                skipped.append({"name": name, "reason": "conflict with non-house-rules entry"})
                continue
            if dest.is_symlink() and Path(os.readlink(dest)) == src:
                linked.append(name)
                continue
            if not dry_run:
                dest.unlink()
        if not dry_run:
            dest.symlink_to(src)
        linked.append(name)
    return {"linked": linked, "skipped": skipped}


def assemble_codex(source_root, out_dir, *, python_executable, house_rules_root,
                   include_custom=False, custom_root=None,
                   codex_skills_dir=None, dry_run=False):
    template_dir = source_root / "plugins" / "codex"
    bundle = out_dir / "codex"
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    shutil.copy2(template_dir / "README.md", bundle / "README.md")
    (bundle / "hooks.json").write_text(
        render_hooks_json((template_dir / "hooks.json").read_text(encoding="utf-8"),
                          python_executable, house_rules_root),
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
        report["link_result"] = link_codex_skills(
            skills, codex_skills_dir, allowed_roots, dry_run=dry_run
        )
    return report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument("--house-rules-root", type=Path,
                        help="House Rules checkout path referenced in adapters/hooks (defaults to --source-root)")
    parser.add_argument("--python", default=sys.executable,
                        help="Python interpreter path embedded in generated hooks.json")
    parser.add_argument("--target", choices=(*TARGETS, "all"), default="all")
    parser.add_argument("--out", default=Path(".tmp/plugins"), type=Path)
    parser.add_argument("--include-custom", action="store_true",
                        help="Include custom/skills and custom/rules overlay if present")
    parser.add_argument("--custom-root", type=Path,
                        help="Override custom/ overlay directory (defaults to <source-root>/custom)")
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
            custom_root=custom_root,
        ))
    if "codex" in selected:
        results.append(assemble_codex(
            source_root, out_dir, python_executable=args.python,
            house_rules_root=house_rules_root, include_custom=args.include_custom,
            custom_root=custom_root, codex_skills_dir=args.link_codex_skills,
            dry_run=args.dry_run,
        ))
    if args.json:
        print(json.dumps({"results": results}, indent=2))
    else:
        for item in results:
            print(f"{item['target']}: {item['bundle']} ({len(item['skills'])} skills)")
            if "link_result" in item:
                link_res = item["link_result"]
                print(f"  linked={len(link_res['linked'])} skipped={len(link_res['skipped'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
