#!/usr/bin/env python3
"""Run House Rules static checks, fast unit checks, or the full parallel suite with timings.

Usage:
  fast_check.py           # static scans + fast pure-unit checks (< 5 s target on dev machines)
  fast_check.py --static  # static scans + stdin AST guard only (< 1 s target on dev machines)
  fast_check.py --all     # static scans + all discovery suites in parallel with --chunk-classes
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
JUNIT = str(ROOT / "skills/spec-writing/scripts/junit_unittest.py")


def _static_jobs(py):
    return [
        ("infra-leaks", [py, "-B", "scripts/check_public_infra_leaks.py", "--repo", "."], None),
        ("secret-leaks", [py, "-B", "scripts/scan_secret_leaks.py", "--repo", "."], None),
        ("skill-graph", [py, "-B", "scripts/check_skill_graph.py", "--repo", "."], None),
        ("stdin-ast", [py, "-B", "-m", "unittest",
                       "test_check_review_staging.ReviewStagingTest.test_every_subprocess_declares_standard_input"],
         {"PYTHONPATH": str(ROOT / "scripts")}),
    ]


def _fast_unit_jobs(py):
    return [
        ("checks-unit", [py, "-B", "-m", "unittest", "discover", "-s", "scripts/checks", "-p", "test_*.py"], None),
        ("infra-leaks-test", [py, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_check_public_infra_leaks.py"], None),
        ("secret-leaks-test", [py, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_scan_secret_leaks.py"], None),
        ("skill-graph-test", [py, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_check_skill_graph.py"], None),
        ("home-sync-test", [py, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_home_sync.py"], None),
        ("build-doctor-test", [py, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_rust_local_build_doctor.py"], None),
        ("pr-ready-pure", [py, "-B", "-m", "unittest", "discover", "-s", "skills/pr-ready/scripts", "-p", "test_verdict.py"], None),
        ("grok-final-test", [py, "-B", "-m", "unittest", "discover", "-s", "skills/pr-ready/scripts", "-p", "test_grok_final.py"], None),
        ("rules-changelog-test", [py, "-B", "-m", "unittest", "discover", "-s", "skills/pr-ready/scripts", "-p", "test_rules_changelog.py"], None),
        ("transcript-gaps-test", [py, "-B", "-m", "unittest", "discover", "-s", "skills/operator-protocol/scripts", "-p", "test_transcript_gaps.py"], None),
    ]


def _all_suite_jobs(py, jobs, report_dir):
    return [
        ("scripts", [py, "-B", JUNIT, "--jobs", str(jobs), "--chunk-classes",
                     "--report", str(report_dir / "scripts.xml"), "discover", "-s", "scripts", "-p", "test_*.py"], None),
        ("scripts-checks", [py, "-B", "-m", "unittest", "discover", "-s", "scripts/checks", "-p", "test_*.py"], None),
        ("operator-protocol", [py, "-B", JUNIT, "--jobs", str(jobs), "--chunk-classes",
                               "--report", str(report_dir / "operator-protocol.xml"),
                               "discover", "-s", "skills/operator-protocol/scripts", "-p", "test_*.py"], None),
        ("agent-lanes", [py, "-B", JUNIT, "--jobs", str(jobs), "--chunk-classes",
                         "--report", str(report_dir / "agent-lanes.xml"),
                         "discover", "-s", "skills/agent-lanes/scripts", "-p", "test_*.py"], None),
        ("pr-ready", [py, "-B", JUNIT, "--jobs", str(jobs), "--chunk-classes",
                      "--report", str(report_dir / "pr-ready.xml"),
                      "discover", "-s", "skills/pr-ready/scripts", "-p", "test_*.py"], None),
        ("spec-writing", [py, "-B", JUNIT, "--jobs", str(jobs), "--chunk-classes",
                          "--report", str(report_dir / "spec-writing.xml"),
                          "discover", "-s", "skills/spec-writing/scripts", "-p", "test_*.py"], None),
    ]


def _run_job(item):
    name, cmd, extra_env = item
    env = {**os.environ, **extra_env} if extra_env else None
    start = time.monotonic()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return name, proc.returncode, time.monotonic() - start, proc.stdout, proc.stderr


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--static", action="store_true", help="run static scans and stdin AST guard only")
    mode.add_argument("--all", action="store_true", help="run static scans plus every discovery suite in parallel")
    parser.add_argument("--jobs", type=int, default=max(2, min(4, os.cpu_count() or 2)),
                        help="workers per suite for --all (default: min(4, cpu_count))")
    args = parser.parse_args(argv)
    py = sys.executable

    started = time.monotonic()
    failed = 0
    if args.static:
        jobs = _static_jobs(py)
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            results = list(pool.map(_run_job, jobs))
    elif args.all:
        with tempfile.TemporaryDirectory(prefix="hr-fast-check-") as report_tmp:
            # Skip standalone stdin-ast here because scripts discovery already executes it.
            static_non_unittest = [job for job in _static_jobs(py) if job[0] != "stdin-ast"]
            jobs = static_non_unittest + _all_suite_jobs(py, args.jobs, Path(report_tmp))
            with ThreadPoolExecutor(max_workers=min(len(jobs), max(2, (os.cpu_count() or 2)))) as pool:
                results = list(pool.map(_run_job, jobs))
    else:
        jobs = _static_jobs(py) + _fast_unit_jobs(py)
        with ThreadPoolExecutor(max_workers=min(len(jobs), max(4, (os.cpu_count() or 4)))) as pool:
            results = list(pool.map(_run_job, jobs))

    for name, rc, elapsed, out, err in results:
        status = "OK" if rc == 0 else f"FAIL({rc})"
        print(f"{elapsed:5.2f}s  {status:8s}  {name}")
        if rc != 0:
            failed += 1
            detail = (err or out).strip()
            if detail:
                print(detail, file=sys.stderr)
    total = time.monotonic() - started
    print(f"total: {total:.2f}s ({len(results) - failed}/{len(results)} ok)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
