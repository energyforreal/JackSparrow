"""Train and sealed gates before a viability profile may go live."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class PromotionCriteria:
    """Minimum backtest quality required for ``--apply-best``.

    Attributes:
        min_train_trades: Simulated fills on the train split.
        min_train_expectancy: Strictly positive average R on train.
        min_train_profit_factor: Gross wins over gross losses on train.
        min_sealed_trades: When the sealed tail has at least this many fills,
            ``sealed_expectancy`` must not be negative.
    """

    min_train_trades: int = 30
    min_train_expectancy: float = 0.0
    min_train_profit_factor: float = 1.15
    min_sealed_trades: int = 5

    def _profit_factor_ok(self, value: float | int | None) -> bool:
        if value is None:
            return False
        try:
            pf = float(value)
        except (TypeError, ValueError):
            return False
        if math.isinf(pf) and pf > 0:
            return True
        return pf > self.min_train_profit_factor

    def evaluate(self, metrics: Mapping[str, Any]) -> tuple[bool, list[str]]:
        """Return whether ``metrics`` may be promoted and human-readable reasons.

        Args:
            metrics: Row from ``compact_metrics`` / viability replay.

        Returns:
            A pass flag and a list of failed checks. An empty failure list with
            ``False`` means no data to promote.
        """
        failures: list[str] = []
        train_trades = int(metrics.get("train_trades") or 0)
        train_exp = float(metrics.get("train_expectancy") or 0.0)
        train_pf = metrics.get("train_profit_factor")

        if train_trades < self.min_train_trades:
            failures.append(
                f"train_trades {train_trades} < {self.min_train_trades}",
            )
        if train_exp <= self.min_train_expectancy:
            failures.append(
                f"train_expectancy {train_exp:.4f} <= {self.min_train_expectancy}",
            )
        if not self._profit_factor_ok(train_pf):
            failures.append(
                f"train_profit_factor {train_pf!r} <= {self.min_train_profit_factor}",
            )

        sealed_trades = int(metrics.get("sealed_trades") or 0)
        sealed_exp = float(metrics.get("sealed_expectancy") or 0.0)
        if sealed_trades >= self.min_sealed_trades and sealed_exp < 0.0:
            failures.append(
                f"sealed_expectancy {sealed_exp:.4f} < 0 with {sealed_trades} trades",
            )

        return (not failures, failures)


DEFAULT_PROMOTION = PromotionCriteria()


def annotate_promotion(
    row: dict[str, Any],
    *,
    criteria: PromotionCriteria | None = None,
) -> dict[str, Any]:
    """Add ``promotion_eligible`` and ``promotion_failures`` to a viability row."""
    crit = criteria or DEFAULT_PROMOTION
    eligible, failures = crit.evaluate(row)
    row["promotion_eligible"] = eligible
    row["promotion_failures"] = failures
    return row


def pick_promotable_profile(
    rows: list[dict[str, Any]],
    *,
    criteria: PromotionCriteria | None = None,
) -> dict[str, Any] | None:
    """Choose the best profile that passes promotion gates.

    Args:
        rows: Ranked viability output.
        criteria: Override thresholds.

    Returns:
        The highest-ranked eligible row, or ``None`` when no row qualifies.
    """
    if not rows:
        return None
    crit = criteria or DEFAULT_PROMOTION
    eligible = [row for row in rows if crit.evaluate(row)[0]]
    if not eligible:
        return None
    eligible.sort(
        key=lambda row: (
            float(row.get("train_expectancy") or 0.0),
            float(row.get("train_profit_factor") or 0.0),
            int(row.get("train_trades") or 0),
        ),
        reverse=True,
    )
    return eligible[0]