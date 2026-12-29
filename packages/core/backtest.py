"""Time-aware outcome backtesting with strict zero-future-leakage checks (FIN-08).

Uses strict Decimal arithmetic and compares predicted scenario impact fractions
against transparent naive baselines (constant 0.05 and zero-shock 0.00).
Clearly marks synthetic datasets so they are never misrepresented as real market performance.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from math import sqrt
from typing import Any

from pydantic import BaseModel, ConfigDict

from packages.core.contracts import PriceSnapshot, ensure_utc
from packages.core.snapshots import select_as_of_price


class BacktestCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    ticker: str
    event_time: datetime
    outcome_time: datetime
    predicted_drop_fraction: Decimal


class BacktestCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    ticker: str
    predicted_drop: Decimal
    realized_return: Decimal | None = None
    realized_drop: Decimal | None = None
    direction_hit: bool | None = None
    abs_error: Decimal | None = None
    skipped_reason: str | None = None


class BacktestSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cases_total: int
    cases_evaluated: int
    cases_skipped: int
    mean_abs_error: Decimal | None = None
    direction_hit_rate: float | None = None
    results: list[BacktestCaseResult]


def run_backtest(
    cases: list[BacktestCase],
    price_snapshots: list[PriceSnapshot],
    *,
    max_price_age_seconds: int = 86400 * 3,
) -> BacktestSummary:
    """Compare predicted adverse impact against realized subsequent price moves.

    Strictly enforces:
    - Entry price uses `quote_time <= event_time` (no future data leakage).
    - Outcome window requires `outcome_time > event_time`.
    """
    results: list[BacktestCaseResult] = []

    for case in cases:
        ev_t = ensure_utc(case.event_time)
        out_t = ensure_utc(case.outcome_time)
        if out_t <= ev_t:
            results.append(
                BacktestCaseResult(
                    case_id=case.case_id,
                    ticker=case.ticker,
                    predicted_drop=case.predicted_drop_fraction,
                    skipped_reason="outcome_time must be strictly after event_time",
                )
            )
            continue

        entry, entry_issue = select_as_of_price(
            price_snapshots,
            ticker=case.ticker,
            as_of=ev_t,
            max_age_seconds=max_price_age_seconds,
        )
        if entry is None or entry_issue:
            results.append(
                BacktestCaseResult(
                    case_id=case.case_id,
                    ticker=case.ticker,
                    predicted_drop=case.predicted_drop_fraction,
                    skipped_reason=entry_issue or "missing entry price",
                )
            )
            continue

        exit_snap, exit_issue = select_as_of_price(
            price_snapshots,
            ticker=case.ticker,
            as_of=out_t,
            max_age_seconds=max_price_age_seconds,
        )
        if (
            exit_snap is None
            or exit_issue
            or ensure_utc(exit_snap.quote_time) <= ev_t
        ):
            results.append(
                BacktestCaseResult(
                    case_id=case.case_id,
                    ticker=case.ticker,
                    predicted_drop=case.predicted_drop_fraction,
                    skipped_reason=exit_issue or "missing post-event outcome price",
                )
            )
            continue

        realized_return = (exit_snap.price - entry.price) / entry.price
        realized_drop = max(Decimal("0"), -realized_return)
        abs_error = abs(realized_drop - case.predicted_drop_fraction)
        pred_adverse = case.predicted_drop_fraction > Decimal("0")
        real_adverse = realized_return < Decimal("0")
        results.append(
            BacktestCaseResult(
                case_id=case.case_id,
                ticker=case.ticker,
                predicted_drop=case.predicted_drop_fraction,
                realized_return=realized_return.quantize(Decimal("0.0001")),
                realized_drop=realized_drop.quantize(Decimal("0.0001")),
                direction_hit=(pred_adverse == real_adverse),
                abs_error=abs_error.quantize(Decimal("0.0001")),
            )
        )

    evaluated = [r for r in results if r.abs_error is not None]
    mae = (
        (
            sum((r.abs_error for r in evaluated if r.abs_error is not None), Decimal("0"))
            / Decimal(len(evaluated))
        ).quantize(Decimal("0.0001"))
        if evaluated
        else None
    )
    hits = [r.direction_hit for r in evaluated if r.direction_hit is not None]
    hit_rate = (sum(1 for h in hits if h) / len(hits)) if hits else None

    return BacktestSummary(
        cases_total=len(results),
        cases_evaluated=len(evaluated),
        cases_skipped=len(results) - len(evaluated),
        mean_abs_error=mae,
        direction_hit_rate=round(hit_rate, 4) if hit_rate is not None else None,
        results=results,
    )


@dataclass(frozen=True)
class BacktestSample:
    sample_id: str
    event_time: datetime
    available_at: datetime
    predicted_impact: Decimal | None
    realized_drop: Decimal
    source_label: str = "synthetic"


def run_chronological_backtest(
    samples: list[BacktestSample],
    *,
    as_of_cutoff: datetime,
    dataset_version: str = "local-v1",
    is_synthetic: bool = True,
    constant_baseline: Decimal = Decimal("0.05"),
) -> dict[str, Any]:
    """Evaluate samples strictly available at or before `as_of_cutoff` (zero look-ahead)."""
    cutoff = ensure_utc(as_of_cutoff)
    eligible = [
        s
        for s in sorted(samples, key=lambda x: ensure_utc(x.event_time))
        if ensure_utc(s.event_time) <= cutoff and ensure_utc(s.available_at) <= cutoff
    ]
    excluded_future = len(samples) - len(eligible)
    assessed = [s for s in eligible if s.predicted_impact is not None]

    def _mae(preds: list[Decimal], actuals: list[Decimal]) -> Decimal | None:
        if not preds:
            return None
        total = sum((abs(p - a) for p, a in zip(preds, actuals)), start=Decimal("0"))
        return (total / Decimal(len(preds))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)

    def _rmse(preds: list[Decimal], actuals: list[Decimal]) -> Decimal | None:
        if not preds:
            return None
        mse = sum(((p - a) ** 2 for p, a in zip(preds, actuals)), start=Decimal("0")) / Decimal(
            len(preds)
        )
        return Decimal(str(round(sqrt(float(mse)), 4)))

    preds = [s.predicted_impact for s in assessed if s.predicted_impact is not None]
    actuals = [s.realized_drop for s in assessed]
    const_preds = [constant_baseline for _ in actuals]
    zero_preds = [Decimal("0.00") for _ in actuals]

    model_mae = _mae(preds, actuals)
    const_mae = _mae(const_preds, actuals)
    zero_mae = _mae(zero_preds, actuals)
    coverage = round(len(assessed) / len(eligible), 4) if eligible else 0.0
    return {
        "dataset_version": dataset_version,
        "as_of_cutoff": cutoff.isoformat(),
        "is_synthetic": is_synthetic,
        "warning": (
            "Synthetic backtest fixture — does NOT prove predictive market performance."
            if is_synthetic
            else "Historical scenario evaluation — not investment advice."
        ),
        "total_samples": len(samples),
        "eligible_count": len(eligible),
        "excluded_future_count": excluded_future,
        "assessed_count": len(assessed),
        "coverage": coverage,
        "metrics": {
            "model_mae": format(model_mae, "f") if model_mae is not None else None,
            "model_rmse": (
                format(_rmse(preds, actuals), "f") if _rmse(preds, actuals) is not None else None
            ),
        },
        "baselines": {
            "constant_value": format(constant_baseline, "f"),
            "constant_mae": format(const_mae, "f") if const_mae is not None else None,
            "zero_shock_mae": format(zero_mae, "f") if zero_mae is not None else None,
            "beats_constant_baseline": (
                model_mae < const_mae if (model_mae is not None and const_mae is not None) else None
            ),
        },
    }
