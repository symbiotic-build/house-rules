#!/usr/bin/env python3
"""Check and optionally repair local Rust build-host health (RAM, cache daemons, battery, targets)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def parse_vm_stat(text: str, page_size: int = 16384) -> dict[str, float]:
    """Parse macOS vm_stat output into GiB metrics."""
    m_ps = re.search(r"page size of (\d+) bytes", text)
    if m_ps:
        page_size = int(m_ps.group(1))
    counts: dict[str, int] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*\"?([^\"]+?)\"?:\s+(\d+)\.", line)
        if m:
            counts[m.group(1).strip().lower()] = int(m.group(2))
    free = counts.get("pages free", 0)
    inactive = counts.get("pages inactive", 0)
    speculative = counts.get("pages speculative", 0)
    purgeable = counts.get("pages purgeable", 0)
    available_bytes = (free + inactive + speculative + purgeable) * page_size
    free_bytes = free * page_size
    swapouts = counts.get("swapouts", 0)
    return {
        "page_size": page_size,
        "free_gib": round(free_bytes / (1024**3), 2),
        "available_gib": round(available_bytes / (1024**3), 2),
        "_available_gib_exact": available_bytes / (1024**3),
        "swapouts": swapouts,
    }


def parse_proc_meminfo(text: str) -> dict[str, float]:
    """Parse Linux /proc/meminfo into GiB metrics."""
    vals: dict[str, int] = {}
    for line in text.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s+kB", line)
        if m:
            vals[m.group(1)] = int(m.group(2)) * 1024
    free_b = vals.get("MemFree", 0)
    avail_b = vals.get("MemAvailable", free_b)
    return {
        "free_gib": round(free_b / (1024**3), 2),
        "available_gib": round(avail_b / (1024**3), 2),
        "_available_gib_exact": avail_b / (1024**3),
    }


def check_memory(min_available_gib: float) -> tuple[dict[str, Any], list[str]]:
    findings: list[str] = []
    if sys.platform == "darwin":
        proc = subprocess.run(["vm_stat"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        if proc.returncode != 0:
            return {"error": proc.stderr.strip()}, ["vm_stat failed"]
        stats = parse_vm_stat(proc.stdout)
    elif Path("/proc/meminfo").is_file():
        stats = parse_proc_meminfo(Path("/proc/meminfo").read_text(encoding="utf-8"))
    else:
        return {"skipped": True}, []
    available_exact = stats.pop("_available_gib_exact", stats.get("available_gib", 0.0))
    if available_exact < min_available_gib:
        findings.append(
            f"low available RAM ({available_exact:.3f} GiB) is below {min_available_gib:.2f} GiB threshold; "
            "avoid parallel builds or whole-workspace index links"
        )
    return stats, findings


def check_power() -> tuple[dict[str, Any], list[str]]:
    if sys.platform != "darwin" or not shutil.which("pmset"):
        return {"skipped": True}, []
    proc = subprocess.run(["pmset", "-g", "batt"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    if proc.returncode != 0:
        return {"error": proc.stderr.strip()}, []
    text = proc.stdout.strip()
    on_battery = "Battery Power" in text
    findings = []
    if on_battery:
        findings.append("running on battery power: prefer targeted tests over heavy builds")
    return {"on_battery": on_battery, "summary": text.splitlines()[0] if text else ""}, findings


def check_caches(home: Path, apply_fix: bool = False) -> tuple[dict[str, Any], list[str]]:
    findings: list[str] = []
    info: dict[str, Any] = {"stores": [], "kache_daemon": None, "fixed": []}
    candidates = [
        home / "Library/Caches/kache",
        home / ".cache/kache",
        home / "p/.cache/kache",
        home / ".forge/store",
    ]
    kache_stores = [str(p) for p in candidates[:3] if p.exists()]
    info["stores"] = [str(p) for p in candidates if p.exists()]
    if len(kache_stores) > 1:
        findings.append(f"multiple kache stores detected ({', '.join(kache_stores)}); keep one store per host")

    kache_bin = shutil.which("kache")
    if kache_bin:
        proc = subprocess.run([kache_bin, "status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
        out = (proc.stdout + "\n" + proc.stderr).strip()
        offline = "offline" in out.lower() or proc.returncode != 0
        info["kache_daemon"] = "offline" if offline else "online"
        if offline:
            if apply_fix and sys.platform == "darwin":
                uid = os.getuid()
                for plist in sorted((home / "Library/LaunchAgents").glob("*kache*.plist")):
                    subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
                    subprocess.run(["launchctl", "kickstart", "-k", f"gui/{uid}/{plist.stem}"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
                    info["fixed"].append(f"restarted {plist.name}")
                recheck = subprocess.run([kache_bin, "status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
                if "offline" not in (recheck.stdout + recheck.stderr).lower() and recheck.returncode == 0:
                    info["kache_daemon"] = "online"
                else:
                    findings.append("kache daemon is offline (auto-restart did not bring it online)")
            else:
                findings.append("kache daemon is offline; run `rust_local_build_doctor.py --fix` or check LaunchAgents")
    return info, findings


def check_target_roots(roots: list[Path], max_target_gib: float) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[str] = []
    entries: list[dict[str, Any]] = []
    if not shutil.which("du"):
        return entries, findings
    for root in roots:
        if not root.is_dir():
            findings.append(f"invalid target root (not a directory): {root}")
            continue
        for child in sorted(root.iterdir()):
            t = child / "target"
            if t.is_dir() and not t.is_symlink():
                proc = subprocess.run(["du", "-sk", str(t)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
                if proc.returncode == 0 and proc.stdout.strip():
                    kib = int(proc.stdout.split()[0])
                    exact_gib = kib / (1024 * 1024)
                    gib = round(exact_gib, 2)
                    entries.append({"path": str(t), "gib": gib})
                    if exact_gib > max_target_gib:
                        findings.append(f"oversized unshared target dir ({exact_gib:.3f} GiB exceeds {max_target_gib:.2f} GiB): {t}")
    return entries, findings


def run_doctor(
    *,
    home: Path | None = None,
    min_available_gib: float = 8.0,
    max_target_gib: float = 30.0,
    target_roots: list[Path] | None = None,
    apply_fix: bool = False,
) -> dict[str, Any]:
    home = home or Path.home()
    all_findings: list[str] = []
    mem, mem_f = check_memory(min_available_gib)
    pwr, pwr_f = check_power()
    cache, cache_f = check_caches(home, apply_fix=apply_fix)
    targets, tgt_f = check_target_roots(target_roots or [], max_target_gib)
    all_findings.extend(mem_f)
    all_findings.extend(pwr_f)
    all_findings.extend(cache_f)
    all_findings.extend(tgt_f)
    return {
        "ok": not all_findings,
        "findings": all_findings,
        "memory": mem,
        "power": pwr,
        "caches": cache,
        "targets": targets,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix", action="store_true", help="attempt safe remediations (e.g. restart offline cache daemon)")
    parser.add_argument("--json", action="store_true", help="print JSON output")
    parser.add_argument("--min-available-gib", type=float, default=8.0)
    parser.add_argument("--max-target-gib", type=float, default=30.0)
    parser.add_argument(
        "--target-root",
        type=Path,
        action="append",
        default=[],
        help="parent directory whose immediate subdirectories' target/ folders are checked (default: none)",
    )
    args = parser.parse_args(argv)

    report = run_doctor(
        min_available_gib=args.min_available_gib,
        max_target_gib=args.max_target_gib,
        target_roots=args.target_root,
        apply_fix=args.fix,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        mem = report["memory"]
        print(f"memory: free={mem.get('free_gib', '?')} GiB available={mem.get('available_gib', '?')} GiB")
        print(f"caches: stores={report['caches'].get('stores', [])} kache={report['caches'].get('kache_daemon')}")
        if report["caches"].get("fixed"):
            print(f"fixed: {report['caches']['fixed']}")
        for f in report["findings"]:
            print(f"FINDING: {f}")
        if not report["findings"]:
            print("rust-local-build doctor: ok")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
