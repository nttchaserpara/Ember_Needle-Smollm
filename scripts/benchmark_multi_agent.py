"""Measure process-tree resources for one real parallel Needle-agent request."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys

from benchmark_history_recall import ROOT, SAMPLE_INTERVAL, sample_job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10:
        parser.error("--repeats must be from 1 to 10")

    model_file = Path("/proc/device-tree/model")
    hardware = model_file.read_text().strip("\0\n") if model_file.exists() else platform.machine()
    command = [sys.executable, "-B", "scripts/benchmark_parallel_agent_case.py"]
    runs = []
    for number in range(1, args.repeats + 1):
        resources = sample_job(command, ROOT)
        run = {"run": number, "functional_check_passed": resources["exit_code"] == 0,
               **resources}
        runs.append(run)
        print(f"run {number}: exit={resources['exit_code']}, "
              f"RSS {resources['peak_tree_rss_mib']} MiB, "
              f"available min {resources['min_system_available_mib']} MiB, "
              f"swap delta {resources['system_swap_delta_mib']:+g} MiB, "
              f"{resources['elapsed_seconds']} s, "
              f"children remaining {resources['observed_children_still_running']}")

    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "hardware": hardware,
        "os": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "workload": ("One combined history-search and RAM-read request; two concurrent Needle agent "
                     "subprocesses; temporary history database; actual read-only RAM check; no user data changed"),
        "comparison": "Current parallel implementation only; compare against an earlier report only if the same request and environment were used.",
        "needle_agent_processes": 2,
        "agent_execution": "parallel fan-out, then parallel read-only tool execution",
        "sample_interval_ms": SAMPLE_INTERVAL * 1000,
        "runs": runs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Report: {args.output}")
    failed_runs = [run["run"] for run in runs if not run["functional_check_passed"]]
    if failed_runs:
        print(f"Functional check failed on run(s): {failed_runs}; resource samples were saved.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
