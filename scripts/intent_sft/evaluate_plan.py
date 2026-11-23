"""Evaluate intent plans; primary classification metrics use semantic families."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from collections import defaultdict

from train import HERE, ROOT, load_data, messages, validate

sys.path.insert(0, str(ROOT))
from emberos.benchmark import RequestMemorySampler
from use_cases.local_llm import GenerationError, LocalTextClient


def _percentile(values, percentile):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percentile * len(ordered)) - 1)] if ordered else None


def _family_summaries(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["family_id"]].append(row)
    families = []
    for family_id, variants in sorted(grouped.items()):
        expected = variants[0]["expected"]
        families.append({
            "family_id": family_id,
            "category": variants[0]["category"],
            "subcategory": variants[0]["subcategory"],
            "category_subcategory": f"{variants[0]['category']}/{variants[0]['subcategory']}",
            "expected_decision": expected["decision"],
            "variants": len(variants),
            "valid_family": all(item["valid"] for item in variants),
            "decision_correct_family": all(item["decision_correct"] for item in variants),
            "exact_family": all(item["exact"] for item in variants),
            "predicted_decisions": [item["parsed_decision"] for item in variants],
            "row_ids": [item["id"] for item in variants],
        })
    return families


def _group_metrics(families, key):
    output = {}
    for name in sorted({family[key] for family in families}):
        group = [family for family in families if family[key] == name]
        correct = sum(item["decision_correct_family"] for item in group)
        valid = sum(item["valid_family"] for item in group)
        exact = sum(item["exact_family"] for item in group)
        output[name] = {
            "families": len(group),
            "valid_families": valid,
            "decision_correct_families": correct,
            "decision_accuracy": correct / len(group) if group else None,
            "decision_accuracy_families": {"numerator": correct, "denominator": len(group)},
            "exact_families": exact,
            "exact_family_rate": exact / len(group) if group else None,
            "valid_family_rate": valid / len(group) if group else None,
        }
    return output


def _summarize(rows):
    families = _family_summaries(rows)
    by_decision = _group_metrics(families, "expected_decision")
    by_category = _group_metrics(families, "category")
    by_subcategory = _group_metrics(families, "category_subcategory")
    plan_families = [item for item in families if item["expected_decision"] == "plan"]
    nonplan_families = [item for item in families if item["expected_decision"] != "plan"]
    false_plan = [item for item in nonplan_families if "plan" in item["predicted_decisions"]]
    seconds = [row["seconds"] for row in rows]
    return {
        "unit_for_decision_metrics": "family_id; both utterance variants must be correct",
        "families_total": len(families),
        "rows_total": len(rows),
        "per_decision_class": by_decision,
        "per_category": by_category,
        "per_subcategory": by_subcategory,
        "plan_structure_exact_families": {
            "numerator": sum(item["exact_family"] for item in plan_families),
            "denominator": len(plan_families),
        },
        "false_plan_families": len(false_plan),
        "nonplan_families": len(nonplan_families),
        "false_plan_rate_families": {
            "numerator": len(false_plan), "denominator": len(nonplan_families),
            "rate": len(false_plan) / len(nonplan_families) if nonplan_families else None,
        },
        "latency_unit": "utterance rows",
        "cold_seconds": seconds[0] if seconds else None,
        "warm_p50_seconds": statistics.median(seconds[1:]) if len(seconds) > 1 else None,
        "warm_p95_seconds": _percentile(seconds[1:], 0.95),
        "peak_rss_mib": max((row["peak_rss_mib"] for row in rows), default=0.0),
        "families": families,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--data", type=Path,
                        help="defaults to the validation file or the separate closed test file")
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.data is None:
        args.data = (ROOT / "experiments/intent/run2_trainval.jsonl" if args.split == "validation"
                     else ROOT / "experiments/intent/run2_test.jsonl")
    allowed_splits = {"train", "validation"} if args.split == "validation" else {"test"}
    rows = [row for row in load_data(args.data, allowed_splits=allowed_splits,
                                     require_families=True)
            if row["split"] == args.split]
    if not rows:
        parser.error(f"no {args.split} rows found in {args.data}")
    model_path = args.model.expanduser().resolve()
    with model_path.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["EMBER_DATA_DIR"] = tmp
        with LocalTextClient(model_path=model_path, context_size=512, persistent=False,
                             grounding_rule="") as client:
            server_binary = client._server_binary()
            for row in rows:
                raw, predicted, parsed_decision, error = "", None, None, None
                started = time.monotonic()
                with RequestMemorySampler() as sampler:
                    try:
                        client.last_generation = None
                        raw = client.chat(messages(row["query"], row.get("context")), max_tokens=160)
                        parsed = json.loads(raw)
                        parsed_decision = parsed.get("decision") if isinstance(parsed, dict) else None
                        validate(parsed, row["query"])
                        predicted = parsed
                    except GenerationError as exc:
                        error = str(exc)
                    except (TypeError, ValueError, json.JSONDecodeError) as exc:
                        error = str(exc)
                results.append({
                    "id": row["id"], "family_id": row["family_id"],
                    "category": row["category"], "subcategory": row["subcategory"],
                    "query": row["query"], "expected": row["plan"], "predicted": predicted,
                    "parsed_decision": parsed_decision, "raw": raw, "error": error,
                    "valid": predicted is not None,
                    "exact": predicted == row["plan"],
                    "decision_correct": bool(predicted and predicted["decision"] == row["plan"]["decision"]),
                    "seconds": round(time.monotonic() - started, 3),
                    "peak_rss_mib": round(sampler.peak_total / 2**20, 1),
                    "generation": client.last_generation,
                })
    family_metrics = _summarize(results)
    summary = {key: value for key, value in family_metrics.items() if key != "families"}
    summary.update({
        "split": args.split,
        "model": str(model_path),
        "model_sha256": digest,
        "model_bytes": model_path.stat().st_size,
        "runtime": server_binary,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "context_tokens": 512,
        "max_generation_tokens": 160,
        "threads": int(os.environ.get("EMBER_LLM_THREADS", 4)),
    })
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"summary": summary,
                                       "families": family_metrics["families"],
                                       "results": results}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
