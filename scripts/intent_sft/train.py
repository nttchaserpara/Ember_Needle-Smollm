"""Fine-tune the EmberOS intent planner; this script never executes tools."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emberos.intent_planner import PROMPT, messages, validate_plan

REVISIONS = {"135M": "12fd25f77366fa6b3b4b768ec3050bf629380bac"}


def validate(plan, query):
    return validate_plan(plan, query)


def load_data(path, *, allowed_splits=None, require_families=False):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    seen, ids = set(), set()
    for row in rows:
        if not isinstance(row.get("query"), str) or not isinstance(row.get("plan"), dict):
            raise ValueError(f"invalid row schema: {row.get('id')}")
        context = row.get("context")
        if context is not None and not isinstance(context, dict):
            raise ValueError(f"context must be an object: {row['id']}")
        key = (" ".join(row["query"].casefold().split()),
               json.dumps(context or {}, sort_keys=True, ensure_ascii=False))
        if not key[0] or key in seen or not row.get("id") or row["id"] in ids:
            raise ValueError(f"empty or duplicate input: {row.get('id')}")
        validate(row["plan"], row["query"])
        seen.add(key)
        ids.add(row["id"])
    found_splits = {row.get("split") for row in rows}
    if allowed_splits is not None and not found_splits <= set(allowed_splits):
        raise ValueError(f"dataset contains forbidden split(s): {sorted(found_splits - set(allowed_splits))}")
    if require_families:
        families = defaultdict(list)
        for row in rows:
            if not all(row.get(key) for key in ("family_id", "category", "subcategory")):
                raise ValueError(f"missing family/category labels: {row['id']}")
            families[row["family_id"]].append(row)
        if not families:
            raise ValueError("dataset has no family records")
        for family_id, members in families.items():
            if len(members) != 2:
                raise ValueError(f"family {family_id} must have exactly two rows")
            for key in ("split", "category", "subcategory", "plan"):
                if len({json.dumps(row[key], sort_keys=True) for row in members}) != 1:
                    raise ValueError(f"family {family_id} has inconsistent {key}")
    return rows


def chat_ids(tokenizer, turns, generation_prompt):
    encoded = tokenizer.apply_chat_template(
        turns, tokenize=True, add_generation_prompt=generation_prompt)
    return encoded["input_ids"] if hasattr(encoded, "keys") else encoded


def encode(tokenizer, row):
    turns = messages(row["query"], row.get("context"))
    prefix = chat_ids(tokenizer, turns, True)
    answer = json.dumps(row["plan"], ensure_ascii=False, separators=(",", ":"))
    turns.append({"role": "assistant", "content": answer})
    ids = chat_ids(tokenizer, turns, False)
    if ids[:len(prefix)] != prefix:
        raise ValueError("incompatible tokenizer chat template")
    try:
        end = ids.index(tokenizer.eos_token_id, len(prefix)) + 1
    except ValueError as exc:
        raise ValueError(f"assistant target has no EOS token: {row['id']}") from exc
    if end > 512:
        raise ValueError(f"over 512-token context limit: {row['id']}")
    target = ids[len(prefix):end]
    if tokenizer.decode(target[:-1], clean_up_tokenization_spaces=False) != answer:
        raise ValueError(f"assistant target does not reproduce plan: {row['id']}")
    return ids[:end], [-100] * len(prefix) + target


def validation_loss(model, examples, torch):
    model.eval()
    total_loss, tokens = 0.0, 0
    with torch.inference_mode():
        for ids, labels in examples:
            count = sum(label != -100 for label in labels)
            loss = model(input_ids=torch.tensor([ids]), labels=torch.tensor([labels]),
                         use_cache=False).loss
            total_loss += count * loss.item()
            tokens += count
    return total_loss / tokens


def validation_decision_metrics(model, tokenizer, rows, torch):
    """Score decisions by family; both paraphrases must be classified correctly."""
    model.eval()
    by_family = defaultdict(list)
    device = next(model.parameters()).device
    with torch.inference_mode():
        for row in rows:
            prompt_ids = chat_ids(tokenizer, messages(row["query"], row.get("context")), True)
            input_ids = torch.tensor([prompt_ids], dtype=torch.long, device=device)
            generated = model.generate(
                input_ids=input_ids, max_new_tokens=160, do_sample=False, use_cache=False,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id)
            raw = tokenizer.decode(generated[0, input_ids.shape[1]:], skip_special_tokens=True).strip()
            predicted = None
            try:
                candidate = json.loads(raw)
                validate(candidate, row["query"])
                predicted = candidate
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
            by_family[row["family_id"]].append({
                "expected": row["plan"]["decision"],
                "predicted": predicted.get("decision") if predicted else None,
                "valid": predicted is not None,
            })
    family_results = []
    for family_id, variants in by_family.items():
        expected = variants[0]["expected"]
        family_results.append({
            "family_id": family_id,
            "decision": expected,
            "correct": all(item["predicted"] == expected for item in variants),
            "valid": all(item["valid"] for item in variants),
        })
    per_class = {}
    for decision in sorted({item["decision"] for item in family_results}):
        group = [item for item in family_results if item["decision"] == decision]
        correct = sum(item["correct"] for item in group)
        per_class[decision] = {
            "correct_families": correct,
            "total_families": len(group),
            "accuracy": correct / len(group) if group else None,
            "valid_families": sum(item["valid"] for item in group),
        }
    macro = (sum(item["accuracy"] for item in per_class.values()) / len(per_class)
             if per_class else 0.0)
    return {
        "unit": "family; both paraphrases must be correct",
        "per_decision_class": per_class,
        "macro_decision_accuracy": macro,
        "correct_families": sum(item["correct"] for item in family_results),
        "total_families": len(family_results),
        "family_decisions": family_results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "experiments/intent/run2_trainval.jsonl")
    parser.add_argument("--check", action="store_true", help="validate data and tokenizer targets; do not train")
    parser.add_argument("--size", choices=["135M", "360M"], default="135M")
    parser.add_argument("--rank", type=int, choices=[8, 16], default=8)
    parser.add_argument("--revision", help="base checkpoint commit")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    rows = load_data(args.data, allowed_splits={"train", "validation"}, require_families=True)
    split_counts = Counter(row["split"] for row in rows)
    if set(split_counts) != {"train", "validation"}:
        parser.error("training input must contain train and validation only; test is never accepted")
    family_counts = Counter((row["split"], row["family_id"]) for row in rows)
    print(json.dumps({"rows_by_split": dict(split_counts),
                      "families_by_split": dict(Counter(split for split, _ in family_counts)),
                      "test_file_loaded": False}, ensure_ascii=False), flush=True)
    if args.epochs < 1 or args.threads < 1:
        parser.error("epochs and threads must be positive")

    from transformers import AutoTokenizer
    name = f"HuggingFaceTB/SmolLM2-{args.size}-Instruct"
    revision = args.revision or REVISIONS.get(args.size, "main")
    tokenizer = AutoTokenizer.from_pretrained(name, revision=revision)
    encoded = {row["id"]: encode(tokenizer, row) for row in rows}
    print(f"Verified assistant targets and masks for {len(rows)} train/validation rows.", flush=True)
    if args.check:
        return

    output = args.output or ROOT / "experiments" / "intent" / f"run2-{args.size.lower()}-r{args.rank}"
    if output.exists() and any(output.iterdir()):
        parser.error("output directory is in use; choose a new --output")
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModelForCausalLM, __version__

    torch.set_num_threads(args.threads)
    seed = 731
    torch.manual_seed(seed)
    rng = random.Random(seed)
    revision = tokenizer.init_kwargs.get("_commit_hash") or revision
    dtype_key = "dtype" if int(__version__.split(".")[0]) >= 5 else "torch_dtype"
    base = AutoModelForCausalLM.from_pretrained(name, revision=revision, **{dtype_key: torch.float32})
    commit = getattr(base.config, "_commit_hash", None) or revision
    config = LoraConfig(r=args.rank, lora_alpha=args.rank * 2, lora_dropout=0.05,
                        target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM")
    model = get_peft_model(base, config)
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=1e-4)
    examples = [encoded[row["id"]] for row in rows if row["split"] == "train"]
    validation_rows = [row for row in rows if row["split"] == "validation"]
    validation = [encoded[row["id"]] for row in validation_rows]
    output.mkdir(parents=True, exist_ok=True)
    history, losses = [], []
    best_loss, best_decision_accuracy = math.inf, -math.inf
    for epoch in range(args.epochs):
        model.train()
        rng.shuffle(examples)
        total = 0.0
        for ids, labels in examples:
            loss = model(input_ids=torch.tensor([ids]), labels=torch.tensor([labels]),
                         use_cache=False).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0, error_if_nonfinite=True)
            optimizer.step()
            optimizer.zero_grad()
            total += loss.item()
        losses.append(total / len(examples))
        eval_loss = validation_loss(model, validation, torch)
        if not math.isfinite(eval_loss):
            raise ValueError(f"non-finite validation loss at epoch {epoch + 1}")
        decision_metrics = validation_decision_metrics(model, tokenizer, validation_rows, torch)
        score = decision_metrics["macro_decision_accuracy"]
        selected = score > best_decision_accuracy or (score == best_decision_accuracy and eval_loss < best_loss)
        if selected:
            best_decision_accuracy, best_loss = score, eval_loss
            best_epoch = epoch + 1
            model.save_pretrained(output / "adapter")
        history.append({"epoch": epoch + 1, "train_loss": losses[-1], "validation_loss": eval_loss,
                        "validation_decisions": decision_metrics, "checkpoint_selected": selected})
        (output / "training_log.json").write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"epoch": epoch + 1, "train_loss": losses[-1],
                          "validation_loss": eval_loss, "macro_decision_accuracy": score,
                          "per_decision_class": decision_metrics["per_decision_class"],
                          "checkpoint_selected": selected}, ensure_ascii=False), flush=True)

    del optimizer, loss, model, base
    base = AutoModelForCausalLM.from_pretrained(name, revision=commit, **{dtype_key: torch.float32})
    model = PeftModel.from_pretrained(base, output / "adapter")
    model.merge_and_unload().save_pretrained(output / "merged")
    tokenizer.save_pretrained(output / "merged")
    metadata = {
        "model": name, "revision": commit, "seed": seed, "train_examples": len(examples),
        "rank": args.rank, "lora_alpha": args.rank * 2, "loss": losses,
        "best_epoch": best_epoch, "best_eval_loss": best_loss,
        "best_macro_decision_accuracy": best_decision_accuracy,
        "epochs": args.epochs, "threads": args.threads, "device": "cpu",
        "data_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "prompt": PROMPT, "test_split_loaded": False,
        "checkpoint_selection": "macro family-level decision accuracy; tie-break by validation loss",
    }
    (output / "run.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
