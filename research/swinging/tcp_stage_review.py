"""Human-readable stage review: default TCP vs validation winner (not trial-only)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

from research.swinging.tcp_compare import compare_reports


def _metric_row(summary: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "trades": int(summary.get("trades") or 0),
        "expectancy_r": float(summary.get("expectancy_r") or 0.0),
        "profit_factor": float(summary.get("profit_factor") or 0.0),
        "max_drawdown_r": float(summary.get("max_drawdown_r") or 0.0),
        "win_rate": float(summary.get("win_rate") or 0.0),
        "long_expectancy_r": float((summary.get("long") or {}).get("expectancy_r") or 0.0),
        "short_expectancy_r": float((summary.get("short") or {}).get("expectancy_r") or 0.0),
    }


def _param_delta(
    default_params: Mapping[str, Any],
    winner_params: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    keys = sorted(set(default_params) | set(winner_params))
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        base = default_params.get(key)
        win = winner_params.get(key)
        if base != win:
            out[key] = {"default": base, "winner": win}
    return out


def assess_frequency_safeguards(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    label: str,
) -> list[dict[str, Any]]:
    """Heuristics for trade-count vs quality (chronological splits)."""
    base = _metric_row(baseline)
    cand = _metric_row(candidate)
    flags: list[dict[str, Any]] = []

    def _add(flag: str, severity: str, detail: str) -> None:
        flags.append({"window": label, "flag": flag, "severity": severity, "detail": detail})

    if cand["trades"] > base["trades"] and cand["expectancy_r"] < base["expectancy_r"]:
        _add(
            "more_trades_lower_expectancy",
            "reject",
            f"trades {base['trades']}→{cand['trades']}, "
            f"expectancy {base['expectancy_r']:.3f}→{cand['expectancy_r']:.3f}",
        )
    if cand["expectancy_r"] > base["expectancy_r"] and cand["max_drawdown_r"] > base[
        "max_drawdown_r"
    ] * 1.35 + 0.25:
        _add(
            "higher_expectancy_much_higher_drawdown",
            "investigate",
            f"expectancy +{cand['expectancy_r'] - base['expectancy_r']:.3f}R but "
            f"DD {base['max_drawdown_r']:.2f}→{cand['max_drawdown_r']:.2f}R",
        )
    if (
        cand["trades"] <= base["trades"]
        and cand["expectancy_r"] >= base["expectancy_r"]
        and cand["max_drawdown_r"] <= base["max_drawdown_r"] + 0.5
    ):
        _add(
            "fewer_or_equal_trades_quality_up",
            "promising",
            f"trades {base['trades']}→{cand['trades']}, "
            f"expectancy {base['expectancy_r']:.3f}→{cand['expectancy_r']:.3f}",
        )
    if cand["trades"] < 3:
        _add(
            "very_low_trade_count",
            "caution",
            f"only {cand['trades']} trades on {label}; expectancy not stable",
        )
    return flags


def assess_overfit(
    train_baseline: Mapping[str, Any],
    train_winner: Mapping[str, Any],
    val_baseline: Mapping[str, Any],
    val_winner: Mapping[str, Any],
) -> list[dict[str, Any]]:
    flags: list[dict[str, Any]] = []
    train_delta = _metric_row(train_winner)["expectancy_r"] - _metric_row(train_baseline)[
        "expectancy_r"
    ]
    val_delta = _metric_row(val_winner)["expectancy_r"] - _metric_row(val_baseline)[
        "expectancy_r"
    ]
    if train_delta > 0.05 and val_delta < -0.02:
        flags.append(
            {
                "flag": "train_up_validation_down",
                "severity": "reject",
                "detail": f"train expectancy Δ{train_delta:+.3f}R, val Δ{val_delta:+.3f}R",
            }
        )
    return flags


def build_stage_review(
    *,
    stage: str,
    baseline_train: Mapping[str, Any],
    baseline_validation: Mapping[str, Any],
    winner_train: Mapping[str, Any],
    winner_validation: Mapping[str, Any],
    validation_shortlist: Mapping[str, Any] | None = None,
    selected_trial: Any = None,
    validation_score: float | None = None,
) -> dict[str, Any]:
    """Compare default parameters to the validation-selected winner."""
    default_params = baseline_train.get("params") or {}
    winner_params = winner_train.get("params") or winner_validation.get("params") or {}

    train_cmp = compare_reports(baseline_train, winner_train)
    val_cmp = compare_reports(baseline_validation, winner_validation)

    safeguards = assess_frequency_safeguards(
        baseline_train.get("summary") or {},
        winner_train.get("summary") or {},
        label="train",
    )
    safeguards.extend(
        assess_frequency_safeguards(
            baseline_validation.get("summary") or {},
            winner_validation.get("summary") or {},
            label="validation",
        )
    )
    safeguards.extend(
        assess_overfit(
            baseline_train.get("summary") or {},
            winner_train.get("summary") or {},
            baseline_validation.get("summary") or {},
            winner_validation.get("summary") or {},
        )
    )

    shortlist_table: list[dict[str, Any]] = []
    if validation_shortlist:
        for row in validation_shortlist.get("candidates") or []:
            vs = row.get("validation_summary") or {}
            shortlist_table.append(
                {
                    "trial": row.get("trial"),
                    "validation_score": row.get("validation_score"),
                    **_metric_row(vs),
                }
            )

    return {
        "stage": stage,
        "selection": {
            "selected_trial": selected_trial,
            "validation_objective_score": validation_score,
            "note": (
                "Winner ranked by validation optimization_score among top-K train "
                "trials. Review expectancy, PF, DD, sides, and funnel before freezing."
            ),
        },
        "metrics": {
            "default_train": _metric_row(baseline_train.get("summary") or {}),
            "winner_train": _metric_row(winner_train.get("summary") or {}),
            "default_validation": _metric_row(baseline_validation.get("summary") or {}),
            "winner_validation": _metric_row(winner_validation.get("summary") or {}),
        },
        "param_changes_vs_default": _param_delta(default_params, winner_params),
        "comparison_train_default_vs_winner": train_cmp,
        "comparison_validation_default_vs_winner": val_cmp,
        "validation_shortlist_metrics": shortlist_table,
        "safeguards": safeguards,
    }


def load_stage_review_inputs(stage_dir: Path) -> dict[str, Any]:
    baseline_train = json.loads((stage_dir / "baseline.json").read_text(encoding="utf-8"))
    baseline_val_path = stage_dir / "baseline_validation.json"
    if not baseline_val_path.is_file():
        raise FileNotFoundError(
            f"missing {baseline_val_path}; re-run optimize or pass --baseline-validation"
        )
    baseline_validation = json.loads(baseline_val_path.read_text(encoding="utf-8"))
    frozen = json.loads((stage_dir / "frozen_config.json").read_text(encoding="utf-8"))
    shortlist_path = stage_dir / "validation_shortlist.json"
    shortlist = (
        json.loads(shortlist_path.read_text(encoding="utf-8"))
        if shortlist_path.is_file()
        else None
    )

    winner_train = {
        "params": frozen.get("params"),
        "summary": (frozen.get("train_replay") or {}).get("summary"),
        "funnel": (frozen.get("train_replay") or {}).get("funnel"),
        "window": baseline_train.get("window"),
    }
    winner_validation = {
        "params": frozen.get("params"),
        "summary": (frozen.get("validation_replay") or {}).get("summary"),
        "funnel": (frozen.get("validation_replay") or {}).get("funnel"),
        "window": baseline_validation.get("window"),
    }
    return {
        "stage": str(frozen.get("stage") or "unknown"),
        "baseline_train": baseline_train,
        "baseline_validation": baseline_validation,
        "winner_train": winner_train,
        "winner_validation": winner_validation,
        "validation_shortlist": shortlist,
        "selected_trial": frozen.get("selected_trial"),
        "validation_score": frozen.get("validation_score"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build stage review vs default TCP")
    parser.add_argument(
        "--stage-dir",
        type=Path,
        required=True,
        help="Optimization output directory (frozen_config + baselines)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Default: <stage-dir>/stage_review.json",
    )
    args = parser.parse_args()
    inputs = load_stage_review_inputs(args.stage_dir)
    review = build_stage_review(**inputs)
    out = args.out or (args.stage_dir / "stage_review.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(review, indent=2, default=str), encoding="utf-8")
    print(f"wrote {out}")
    reject = [f for f in review["safeguards"] if f.get("severity") == "reject"]
    if reject:
        print(f"safeguards: {len(reject)} reject flag(s) — inspect before freezing next stage")


if __name__ == "__main__":
    main()