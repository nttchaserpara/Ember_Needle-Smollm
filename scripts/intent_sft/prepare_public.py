"""Append manually mapped MASSIVE en-US train items to the EmberOS pilot."""

import argparse
import hashlib
import json
from pathlib import Path
import tarfile

from train import HERE, ROOT, load_data

SHA256 = "7df623fd2d300a4d235d6ee5bd396c9a28258d3a0ccb29abdb054506eba153f8"
# These mappings use the complete utterance, including absolute vs relative levels.
MAPPING = {
    "152": ("audio_volume_other", None),
    "750": ("audio_volume_down", "Set volume to 10%"),
    "801": ("audio_volume_mute", "Mute audio"),
    "1366": ("audio_volume_up", "Raise volume a little"),
    "1708": ("audio_volume_up", "Set volume to 65%"),
    "2020": ("audio_volume_up", "Raise volume by 2 steps"),
    "2078": ("audio_volume_down", "Lower volume a little"),
    "3736": ("audio_volume_down", "Lower speaker volume"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "experiments/intent/pilot.jsonl")
    args = parser.parse_args()
    with args.archive.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != SHA256:
            parser.error("expected the official MASSIVE v1.0 archive")
    rows = load_data(HERE / "seed.jsonl")
    found = set()
    with tarfile.open(args.archive) as archive:
        for line in archive.extractfile("1.0/data/en-US.jsonl"):
            r = json.loads(line)
            key = r["id"]
            if key not in MAPPING:
                continue
            intent, request = MAPPING[key]
            if key in found or (r["partition"], r["locale"], r["intent"]) != ("train", "en-US", intent):
                raise ValueError(f"unexpected source for {key}")
            found.add(key)
            if request:
                plan = dict(decision="plan", steps=[["device", request, []]], limits=[])
            else:
                plan = dict(decision="clarify", missing="desired volume", steps=[], limits=[])
            rows.append(dict(id=f"massive-en-US-{key}", split="train", query=r["utt"], plan=plan,
                             source="Amazon MASSIVE v1.0, en-US train, CC BY 4.0",
                             original_intent=intent))
    if found != set(MAPPING):
        raise ValueError("missing public examples")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    load_data(args.output)
    print(f"{len(rows)} rows including {len(found)} reviewed MASSIVE items -> {args.output}")


if __name__ == "__main__":
    main()
