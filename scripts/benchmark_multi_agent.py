"""Evaluate routing on any host; measure the same cases sequentially on a Pi."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import platform
import signal
from statistics import median
import subprocess
import time
import sys
from tempfile import TemporaryDirectory, mkdtemp

from benchmark_catalog_case import catalog_names
from benchmark_history_recall import ROOT, SAMPLE_INTERVAL, sample_job
from benchmark_parallel_agent_case import CASES, empty_case
from benchmark_volume import recover_volume


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def clean_worker_group(pid_file):
    """Reap surviving members of this case's private process group on POSIX."""
    if not pid_file.exists():
        return False
    try:
        os.killpg(int(pid_file.read_text()), signal.SIGKILL)
    except ProcessLookupError:
        return False
    return True


def summarize(rows):
    scenarios = {}
    for row in rows:
        scenarios.setdefault(row["functional"]["case"], []).append(row)
    summaries = {}
    total_skipped = total_failed = total_boundary = 0
    for name, runs in scenarios.items():
        passed = sum(r["passed"] for r in runs)
        skipped = sum(r["outcome"] == "unsupported" for r in runs)
        boundary = sum(r["outcome"] == "boundary_only" for r in runs)
        total_boundary += boundary
        failed = len(runs) - passed - skipped - boundary
        total_skipped += skipped
        total_failed += failed
        peaks = [r["resources"]["peak_tree_rss_mib"] for r in runs if r["resources"]]
        controls = [r["functional"]["direct_control"]["status"] for r in runs if "direct_control" in r["functional"]]
        summaries[name] = {
            "runs": len(runs), "boundary_only": boundary, "passed": passed, "failed": failed, "unsupported": skipped,
            "median_elapsed_seconds": round(median(r["elapsed_seconds"] for r in runs), 3),
            "max_peak_tree_rss_mib": max(peaks, default=None),
            "direct_controls": {status: controls.count(status) for status in sorted(set(controls))},
            "tools_executed": sorted({c["tool"] for r in runs for c in r["functional"].get("calls", [])}),
            "failures": [{"run": r["run"], "reason": r["reason"]} for r in runs if r["outcome"] == "failed"],
            "unsupported_reasons": sorted({r["reason"] for r in runs if r["outcome"] == "unsupported"}),
        }
    return {"total_runs": len(rows), "passed_runs": sum(r["passed"] for r in rows),
            "boundary_only_runs": total_boundary,
            "failed_runs": total_failed, "unsupported_runs": total_skipped,
            "scenarios_with_unsupported_runs": sum(s["unsupported"] > 0 for s in summaries.values()),
            "fully_unsupported_scenarios": sum(s["unsupported"] == s["runs"] for s in summaries.values()),
            "scenarios": summaries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, help="Pi default 3; functional default 1")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--laptop", action="store_true", help="Measure resources on this laptop")
    mode.add_argument("--functional-only", action="store_true", help="Skip Pi resource measurements")
    parser.add_argument("--catalog", action="store_true", help="One natural request per registered tool plus a contextual file move")
    parser.add_argument("--case", action="append", help="Limit run to named case(s)")
    args = parser.parse_args()
    repeats = args.repeats if args.repeats is not None else (1 if args.functional_only else 3)
    if not 1 <= repeats <= 10:
        parser.error("--repeats must be from 1 to 10")
    model = Path("/proc/device-tree/model")
    hardware = model.read_text().strip("\0\n") if model.exists() else platform.machine()
    if not (args.functional_only or args.laptop) and "raspberry pi" not in hardware.casefold():
        parser.error("Resource benchmarks require a Raspberry Pi. Use --laptop to measure this host.")
    available = catalog_names() if args.catalog else list(CASES)
    selected = list(dict.fromkeys(args.case or available))
    if set(selected) - set(available):
        parser.error(f"Unknown case. Choices: {', '.join(available)}")
    catalog_size = None
    if args.catalog:
        # Registry initialization can create its log directory.
        with TemporaryDirectory() as state:
            env = {**os.environ, "EMBER_DATA_DIR": state}
            check = subprocess.check_output([sys.executable, "-B", "-c",
                     "import sys;sys.path.insert(0,'scripts');from benchmark_catalog_case import check_inventory;print(check_inventory())"],
                     cwd=ROOT, env=env, text=True)
            catalog_size = int(check.strip())

    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "hardware": hardware,
              "architecture": platform.machine(), "python": platform.python_version(),
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       capture_output=True).stdout.strip() or None,
              "mode": "functional" if args.functional_only else "laptop_benchmark" if args.laptop else "pi_benchmark",
              "registered_tools": catalog_size,
              "options": {"catalog": args.catalog, "cases": selected, "repeats": repeats, "laptop": args.laptop,
                          "functional_only": args.functional_only, "output": str(args.output)},
              "model_overrides": {k: os.environ.get(k) for k in ("EMBER_MODEL_PATH", "EMBER_LLAMA_SERVER")},
              "tracked_changes": subprocess.check_output(["git", "status", "--porcelain", "-uno"], cwd=ROOT, text=True).splitlines(),
              "sample_interval_ms": None if args.functional_only else SAMPLE_INTERVAL * 1000,
              "repeats": repeats, "runs": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    case_dir = Path(mkdtemp(prefix=args.output.stem + "-cases-", dir=args.output.parent))
    report["case_directory"] = case_dir.name
    with TemporaryDirectory(prefix="ember-routing-results-") as temp:
        for number in range(1, repeats + 1):
            for name in selected:
                case_file = Path(temp) / f"{number}-{name}.json"
                command = [sys.executable, "-B", "scripts/benchmark_parallel_agent_case.py",
                           "--case", name, "--output", str(case_file)]
                if args.catalog:
                    command.append("--catalog")
                pid_file = case_file.with_suffix(".pid")
                command.extend(["--pid-file", str(pid_file)])
                # Keep an interrupted trial's original state beside its report.
                journal = case_dir / f"{number}-volume-recovery.json"
                if name == "volume_change":
                    command.extend(["--volume-journal", str(journal)])
                recovery = None
                started = time.monotonic()
                resources = None
                code = None
                try:
                    if args.functional_only:
                        code = subprocess.run(command, cwd=ROOT).returncode
                    else:
                        resources = sample_job(command, ROOT)
                        code = resources["exit_code"]
                    case = json.loads(case_file.read_text())
                    passed = (code == 0 and case["passed"] and
                              not (resources or {}).get("observed_children_still_running"))
                except (OSError, ValueError, RuntimeError) as exc:
                    case = (dict(case=name, outcome="error", passed=False, reason=str(exc)) if args.catalog else
                            empty_case(name, "error", str(exc)))
                    passed = False
                finally:
                    cleaned = clean_worker_group(pid_file)
                    if journal.exists():
                        try:
                            recovery = {"restored": True, "snapshot": recover_volume(journal)}
                        except Exception as exc:
                            recovery = {"restored": False, "error": str(exc), "journal": str(journal)}
                elapsed = resources["elapsed_seconds"] if resources else time.monotonic() - started
                leaked = cleaned or bool((resources or {}).get("observed_children_still_running"))
                skipped = case["outcome"] == "unsupported" and code == 2 and not leaked and recovery is None
                boundary = case["outcome"] == "boundary_only" and code == 3 and not leaked
                passed = passed and not leaked and recovery is None
                reason = "Child processes survived the case" if leaked else case.get("reason")
                if recovery is not None:
                    reason = "Worker did not verify restoration; see parent_volume_recovery"
                row = {"run": number, "parent_volume_recovery": recovery, "elapsed_seconds": round(elapsed, 3),
                       "outcome": "passed" if passed else "unsupported" if skipped else "boundary_only" if boundary else "failed",
                       "reason": reason, "functional": case, "resources": resources,
                       "orphan_group_cleaned": cleaned,
                       "functional_check_passed": bool(case["passed"]), "passed": passed}
                save(case_dir / case_file.name, row)
                report["runs"].append(row)
                report["summary"] = summarize(report["runs"])
                print(f"{number} {name}: {row['outcome']} ({case['outcome']}) {reason or ''}", flush=True)
                save(args.output, report)
                restoration = recovery if recovery is not None else case.get("volume_trial")
                if restoration and restoration["restored"] is False:
                    print("Stopped: restoration of the original volume was not verified.", file=sys.stderr)
                    return 1
    if report["summary"]["failed_runs"]:
        return 1
    return 2 if report["summary"]["unsupported_runs"] or report["summary"]["boundary_only_runs"] else 0


if __name__ == "__main__":
    sys.exit(main())
