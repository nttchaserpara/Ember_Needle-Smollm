"""Evaluate routing on any host; measure the same cases sequentially on a Pi."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import platform
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp

from benchmark_history_recall import ROOT, SAMPLE_INTERVAL, sample_job
from benchmark_parallel_agent_case import CASES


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, help="Pi default 3; functional default 1")
    parser.add_argument("--functional-only", action="store_true", help="Skip Pi resource measurements")
    parser.add_argument("--case", choices=CASES, action="append", help="Limit run to named case(s)")
    args = parser.parse_args()
    repeats = args.repeats if args.repeats is not None else (1 if args.functional_only else 3)
    if not 1 <= repeats <= 10:
        parser.error("--repeats must be from 1 to 10")
    model = Path("/proc/device-tree/model")
    hardware = model.read_text().strip("\0\n") if model.exists() else platform.machine()
    if not args.functional_only and "raspberry pi" not in hardware.casefold():
        parser.error("Resource benchmarks require a Raspberry Pi. Use --functional-only on this host.")
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "hardware": hardware,
              "architecture": platform.machine(), "python": platform.python_version(),
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       capture_output=True).stdout.strip() or None,
              "mode": "functional" if args.functional_only else "pi_benchmark",
              "sample_interval_ms": None if args.functional_only else SAMPLE_INTERVAL * 1000,
              "repeats": repeats, "runs": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    case_dir = Path(mkdtemp(prefix=args.output.stem + "-cases-", dir=args.output.parent))
    report["case_directory"] = case_dir.name
    with TemporaryDirectory(prefix="ember-routing-results-") as temp:
        for number in range(1, repeats + 1):
            for name in dict.fromkeys(args.case or CASES):
                case_file = Path(temp) / f"{number}-{name}.json"
                command = [sys.executable, "-B", "scripts/benchmark_parallel_agent_case.py",
                           "--case", name, "--output", str(case_file)]
                pid_file = case_file.with_suffix(".pid")
                command.extend(["--pid-file", str(pid_file)])
                resources = None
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
                    case = {"case": name, "input": CASES[name].query, "expected": CASES[name].expected(),
                            "passed": False, "outcome": "error", "reason": str(exc)}
                    passed = False
                finally:
                    cleaned = clean_worker_group(pid_file)
                row = {"run": number, "functional": case, "resources": resources,
                       "orphan_group_cleaned": cleaned,
                       "functional_check_passed": bool(case["passed"]), "passed": passed and not cleaned}
                save(case_dir / case_file.name, row)
                report["runs"].append(row)
                print(f"{number} {name}: {case['outcome']} {case.get('reason') or ''}", flush=True)
                save(args.output, report)
    return 0 if all(row["passed"] for row in report["runs"]) else 1


if __name__ == "__main__":
    sys.exit(main())
