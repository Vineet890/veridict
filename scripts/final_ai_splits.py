"""Frozen split membership for this cycle; the original labels stay untouched."""

import json

from packages.core.config import DATA_DIR

CALIBRATION_IDS = frozenset(f"tune-{n:02d}" for n in range(2, 25, 2))


def cases_for(split: str) -> list[dict]:
    data = json.loads((DATA_DIR / "eval_splits.json").read_text(encoding="utf-8"))
    if split == "held_out":
        return data["held_out"]
    if split == "calibration":
        return [case for case in data["tune"] if case["id"] in CALIBRATION_IDS]
    if split == "development":
        return [case for case in data["tune"] if case["id"] not in CALIBRATION_IDS]
    raise ValueError(f"Unknown split: {split}")
