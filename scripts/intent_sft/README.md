# EmberOS intent planner: run2

Run2 trains SmolLM2 to interpret a user's request and return a plan made of worker names, natural-language requests, and dependencies. The model does **not** choose tool names or tool arguments; Needle resolves each worker request to a registered EmberOS tool. These scripts never execute the tools.

## Corpus layout

The corpus is split by semantic family. Every family has exactly two differently worded utterances, and a family never crosses splits.

| Split | Families | Plan | Clarify | No action | Unsupported | Rows |
|---|---:|---:|---:|---:|---:|---:|
| Train | 163 | 102 | 30 | 25 | 6 | 326 |
| Validation | 50 | 30 | 8 | 8 | 4 | 100 |
| Closed test | 76 | 48 | 12 | 12 | 4 | 152 |

Each plan split covers six subcategories: `single_step`, `dependent`, `parallel`, `restriction`, `context`, and `correction`. There are 17 families per category in train, five in validation, and eight in test. Clarification families vary missing values, file names, destinations, targets, and time ranges. No action families cover mid-sentence cancellation, explicit prohibitions, and questions that say the user is only asking. The corpus also has unsupported requests because that is a distinct planner decision in the contract.

The source is synthetic and locally authored. Run2 includes no Amazon MASSIVE examples and no newly downloaded public data; its public-data share is 0%, below the agreed 20% maximum. It does not contain real user conversations. The 152 test utterances are newly authored here; the separate 30–50 utterances you planned to write have not been added yet.

### Tool catalog coverage

The builder checks each expected tool and worker against `ToolRegistry` and the read/write worker allowlists. The examples cover system status, device controls, files, documents, notes, and tasks. Multi-step families contain only read-only tools and record the dependency from step 2 to step 1 where appropriate.

There is no registered email/send tool or recipient parameter. Send examples appear only as no-action questions, with no expected tool call. File destinations are covered with registered tools such as `move_file` and `copy_file`. `extract_video_clip` exists in the tool registry but is not assigned to a planner worker, so it is not labeled as a routed action.

## Files

- `experiments/intent/run2_trainval.jsonl` contains train and validation only. This is the only data file accepted by the trainer.
- `experiments/intent/run2_test.jsonl` contains the closed test split and is physically separate.
- `experiments/intent/run2.stats.json` records family counts, subcategories, catalog coverage, and a family manifest.
- `experiments/intent/orchestrator_632.jsonl` is the earlier pilot and is left unchanged; it is not the run2 default.

Rebuild the two data files and audit report offline:

```bash
.venv/bin/python scripts/intent_sft/build_dataset_run2.py
```

The builder validates family counts, the plan contract, unique utterances, family separation, clarification fields, real tool names, worker mappings, and the read-only rule for multi-step plans. It does not call any tool or load a language model.

## Check tokenizer data before training

This check reads only train and validation and validates the chat template, assistant targets, loss masking, and 512-token context limit. It does not update model weights. It may need the SmolLM2 tokenizer to be available in the local Hugging Face cache.

```bash
HF_HUB_OFFLINE=1 .venv/bin/python scripts/intent_sft/train.py --check
```

The trainer rejects any input containing a `test` row, even if `--data` is overridden. Do not merge `run2_test.jsonl` into the training file.

## Run the rank comparison yourself

Each command trains a separate LoRA configuration. Both use the same base checkpoint, train rows, validation rows, seed, and settings, so rank is the intended comparison. LoRA alpha scales as twice the rank. These commands are for you to run; no training run has been started by Codex.

```bash
.venv/bin/python scripts/intent_sft/train.py \
  --data experiments/intent/run2_trainval.jsonl \
  --size 135M --rank 8 --output experiments/intent/run2-135m-r8

.venv/bin/python scripts/intent_sft/train.py \
  --data experiments/intent/run2_trainval.jsonl \
  --size 135M --rank 16 --output experiments/intent/run2-135m-r16
```

At each epoch, validation uses macro-averaged decision accuracy for `plan`, `clarify`, `no_action`, and `unsupported`. The unit is the family: both paraphrases must receive the right decision for that family to count as correct. The best macro-accuracy checkpoint is kept; validation loss breaks ties. `training_log.json` records the correct/total family counts for each decision class. No test rows are read for checkpoint selection.

## Final holdout evaluation

Keep the test split closed while training and choosing the rank/checkpoint. After selecting a candidate, convert and quantize its merged model, then evaluate it against the separate test file once:

```bash
python experiments/intent/llama.cpp/convert_hf_to_gguf.py \
  experiments/intent/run2-135m-r8/merged \
  --outfile experiments/intent/run2-135m-r8/f16.gguf --outtype f16
experiments/intent/llama-build/bin/llama-quantize \
  experiments/intent/run2-135m-r8/f16.gguf \
  experiments/intent/run2-135m-r8/Q4_K_M.gguf Q4_K_M
.venv/bin/python scripts/intent_sft/evaluate_plan.py \
  experiments/intent/run2-135m-r8/Q4_K_M.gguf \
  --split test --output experiments/intent/run2-test-results.json
```

Replace the output directory with the selected rank. The evaluator reports decision accuracy by category and subcategory in families, along with results for every `family_id`. It does not execute tools. Do not use the test result to choose epochs or ranks; if you make further changes after seeing it, collect a new holdout set.

`evaluate_abc.py` remains the separate end-to-end router fixture evaluator. It does not substitute for the run2 family-level planner evaluation.
