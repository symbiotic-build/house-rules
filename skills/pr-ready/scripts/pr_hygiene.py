#!/usr/bin/env python3
"""Standalone CLI wrapper for deterministic PR diff telemetry and test-hygiene checks."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

_PREPARE_PATH = Path(__file__).with_name("prepare.py")
_SPEC = importlib.util.spec_from_file_location("_prepare_hygiene_impl", _PREPARE_PATH)
_prepare = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_prepare)

analyze_hygiene = _prepare.analyze_hygiene
render_hygiene_section = _prepare.render_hygiene_section


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--since")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on-red-flag", action="store_true")
    args = parser.parse_args(argv)
    repo = Path(_prepare.git(Path(args.repo).resolve(), "rev-parse", "--show-toplevel").strip())
    base = _prepare.git(repo, "merge-base", args.base, args.head).strip()
    head = _prepare.git(repo, "rev-parse", "--verify", args.head + "^{commit}").strip()
    since = _prepare.git(repo, "rev-parse", "--verify", args.since + "^{commit}").strip() if args.since else None
    report = analyze_hygiene(repo, base, head, since=since)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_hygiene_section(repo, base, head, since=since))
        if report["flags"]:
            print("\nRemediation: run a Simplifier / Test-De-bloat specialist pass to delete speculative guards, "
                  "extract shared fixture builders, and collapse duplicate harnesses into compact table-driven unit tests.")
    return 2 if args.fail_on_red_flag and report["flags"] else 0


if __name__ == "__main__":
    sys.exit(main())
