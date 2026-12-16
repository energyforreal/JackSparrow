"""Top-K train shortlist and validation-based candidate selection."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping, Sequence

import optuna
from optuna.trial import TrialState

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import (
    tcp_params_from_settings,
    tcp_params_hash,
    tcp_params_merge,
)
from research.swinging.tcp_metrics import optimization_score


def params_from_trial(
    trial: optuna.trial.FrozenTrial,
    *,
    base: TcpParams | None = None,
    frozen: Mapping[str, Any] | None = None,
) -> TcpParams:
    """Rebuild full TcpParams from Optuna trial + frozen prior stages."""
    root = base or tcp_params_from_settings()
    merged = tcp_params_merge(root, frozen or {})
    merged = tcp_params_merge(merged, trial.params)
    return tcp_params_merge(
        merged,
        {
            "require_candle_confirm": True,
            "require_primary_pattern": True,
        },
    )


def top_train_trials(
    study: optuna.Study,
    *,
    k: int,
    min_trades: int,
) -> list[optuna.trial.FrozenTrial]:
    """Return up to ``k`` completed trials ranked by train objective."""
    completed = [
        trial
        for trial in study.trials
        if trial.state == TrialState.COMPLETE and trial.value is not None
    ]
    eligible: list[optuna.trial.FrozenTrial] = []
    for trial in sorted(completed, key=lambda item: float(item.value), reverse=True):
        summary = trial.user_attrs.get("summary") or {}
        if int(summary.get("trades") or 0) < min_trades:
            continue
        eligible.append(trial)
        if len(eligible) >= k:
            break
    return eligible


def rank_on_validation(
    val_reports: Sequence[Mapping[str, Any]],
    *,
    min_trades: int,
    dd_penalty: float,
) -> list[dict[str, Any]]:
    """Sort validation replays by objective score (higher is better)."""
    ranked: list[dict[str, Any]] = []
    for item in val_reports:
        summary = item.get("summary") or {}
        score = optimization_score(
            summary,
            min_trades=min_trades,
            dd_penalty=dd_penalty,
        )
        ranked.append(
            {
                "trial": item.get("trial"),
                "params": item.get("params"),
                "train_summary": item.get("train_summary"),
                "validation_summary": summary,
                "validation_score": score,
                "validation_funnel": item.get("funnel"),
            }
        )
    ranked.sort(
        key=lambda row: float(row.get("validation_score") or 0.0),
        reverse=True,
    )
    return ranked


def frozen_config_payload(
    winner: Mapping[str, Any],
    *,
    stage: str,
    frozen_prior: Mapping[str, Any],
) -> dict[str, Any]:
    params = winner.get("params")
    if isinstance(params, TcpParams):
        params_dict = asdict(params)
    else:
        params_dict = dict(params or {})
    merged = tcp_params_merge(tcp_params_from_settings(), params_dict)
    return {
        "stage": stage,
        "frozen_prior": dict(frozen_prior),
        "selected_trial": winner.get("trial"),
        "params": params_dict,
        "parameter_hash": tcp_params_hash(merged),
        "train_summary": winner.get("train_summary"),
        "validation_summary": winner.get("validation_summary"),
        "validation_score": winner.get("validation_score"),
    }