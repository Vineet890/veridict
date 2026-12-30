"""Deterministic severity baselines & shrinkage calibration (finalai.md §7).

Compares simple deterministic baselines against LLM-generated impact estimates
on identical cases (no selective-coverage gaming). Zero look-ahead: parameters
are fitted strictly on development/tune cases and evaluated on held_out cases.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from decimal import ROUND_HALF_EVEN, Decimal
from math import sqrt
from typing import Any

CALIBRATION_VERSION = "severity-cal-v1.0"

# Conservative hypothetical scenario bands when category is missing from tune data.
DEFAULT_CATEGORY_SCENARIO_FRACTION: dict[str, Decimal] = {
    "SUPPLY_CHAIN": Decimal("0.04"),
    "CYBER_INCIDENT": Decimal("0.04"),
    "LITIGATION": Decimal("0.03"),
    "REGULATORY": Decimal("0.03"),
    "MACRO_RATES": Decimal("0.02"),
    "CURRENCY_FX": Decimal("0.02"),
    "LIQUIDITY": Decimal("0.05"),
    "OPERATIONAL": Decimal("0.03"),
    "UNKNOWN": Decimal("0.03"),
}


def fit_category_medians(tune_rows: list[dict[str, Any]]) -> tuple[Decimal, dict[str, Decimal]]:
    """Fit global median and per-category medians strictly on tune-split labels."""
    all_targets: list[Decimal] = []
    by_cat: dict[str, list[Decimal]] = defaultdict(list)
    for row in tune_rows:
        target = row.get("target_mid")
        if target is None:
            continue
        val = Decimal(str(target))
        all_targets.append(val)
        by_cat[str(row.get("category") or "UNKNOWN").upper()].append(val)

    global_med = (
        Decimal(str(statistics.median(float(x) for x in all_targets))).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_EVEN
        )
        if all_targets
        else Decimal("0.0300")
    )
    cat_meds = {
        cat: Decimal(str(statistics.median(float(x) for x in vals))).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_EVEN
        )
        for cat, vals in by_cat.items()
    }
    return global_med, cat_meds


def hybrid_shrinkage_estimate(
    *,
    llm_fraction: Decimal | float | None,
    category: str,
    global_median: Decimal,
    category_medians: dict[str, Decimal],
    llm_weight: Decimal = Decimal("0.35"),
) -> Decimal:
    """Blend category-prior deterministic scenario fraction with bounded LLM signal."""
    prior = category_medians.get(
        category.upper(),
        DEFAULT_CATEGORY_SCENARIO_FRACTION.get(category.upper(), global_median),
    )
    if llm_fraction is None:
        return prior
    llm_dec = Decimal(str(llm_fraction))
    blended = (llm_weight * llm_dec) + ((Decimal("1") - llm_weight) * prior)
    return max(Decimal("0"), min(Decimal("1"), blended)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_EVEN
    )


def score_predictions(preds: list[Decimal], actuals: list[Decimal]) -> dict[str, Any]:
    if not preds or len(preds) != len(actuals):
        return {"n": 0, "mae": None, "rmse": None, "median_ae": None}
    errors = [abs(p - a) for p, a in zip(preds, actuals)]
    mae = (sum(errors, Decimal("0")) / Decimal(len(errors))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_EVEN
    )
    mse = sum((e * e for e in errors), Decimal("0")) / Decimal(len(errors))
    rmse = Decimal(str(sqrt(float(mse)))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
    med_ae = Decimal(str(statistics.median(float(e) for e in errors))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_EVEN
    )
    return {
        "n": len(errors),
        "mae": format(mae, "f"),
        "rmse": format(rmse, "f"),
        "median_ae": format(med_ae, "f"),
    }
