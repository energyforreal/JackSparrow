"""Staged Optuna TCP optimization with top-K validation selection and sealed OOS."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping

import optuna

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_from_settings, tcp_params_merge
from research.swinging.tcp_backtest import replay_tcp
from research.swinging.tcp_compare import compare_reports
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_metrics import optimization_score
from research.swinging.tcp_search_space import stage_names, suggest_tcp_params
from research.swinging.tcp_split_manifest import load_split_windows
from research.swinging.tcp_stage_review import build_stage_review
from research.swinging.tcp_study_selection import (
    frozen_config_payload,
    params_from_trial,
    rank_on_validation,
    top_train_trials,
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def _load_frozen(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data.get("params"), dict):
        return dict(data["params"])
    return {k: v for k, v in data.items() if not isinstance(v, dict)}


async def _replay(
    *,
    data_root: Path,
    params: TcpParams,
    dataset: ReplayDataset | None,
) -> dict[str, Any]:
    return await replay_tcp(
        data_root=data_root,
        params=params,
        dataset=dataset,
        config_source="optuna_trial",
    )


def run_study(
    *,
    data_root: Path,
    out_dir: Path,
    stage: str,
    n_trials: int,
    train_start: str,
    train_end: str,
    val_start: str,
    val_end: str,
    oos_start: str | None,
    oos_end: str | None,
    max_bars: int | None,
    min_trades_train: int,
    min_trades_val: int,
    dd_penalty: float,
    top_k: int,
    frozen_params_path: Path | None,
    skip_oos: bool = True,
) -> dict[str, Any]:
    """Train-only Optuna, top-K validation pick; OOS only when ``skip_oos`` is False."""
    base = tcp_params_from_settings()
    frozen = _load_frozen(frozen_params_path)
    reports_dir = out_dir / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)

    train_dataset = ReplayDataset.load(
        data_root, start=train_start, end=train_end, max_bars=max_bars
    )
    val_dataset = ReplayDataset.load(data_root, start=val_start, end=val_end)
    oos_dataset = None
    if not skip_oos and oos_start and oos_end:
        oos_dataset = ReplayDataset.load(
            data_root, start=oos_start, end=oos_end
        )

    seed_params = tcp_params_merge(base, frozen)
    baseline = asyncio.run(
        _replay(data_root=data_root, params=seed_params, dataset=train_dataset)
    )
    baseline["label"] = "baseline_train"
    _write_json(out_dir / "baseline.json", baseline)
    baseline_validation = asyncio.run(
        _replay(data_root=data_root, params=seed_params, dataset=val_dataset)
    )
    baseline_validation["label"] = "baseline_validation_default"
    _write_json(out_dir / "baseline_validation.json", baseline_validation)

    storage = f"sqlite:///{(out_dir / 'study.db').as_posix()}"
    study_name = f"tcp_{stage}"

    def objective(trial: optuna.Trial) -> float:
        params = suggest_tcp_params(trial, base, stage=stage, frozen=frozen)
        report = asyncio.run(
            _replay(data_root=data_root, params=params, dataset=train_dataset)
        )
        summary = report["summary"]
        score = optimization_score(
            summary,
            min_trades=min_trades_train,
            dd_penalty=dd_penalty,
        )
        artifact = {
            "stage": stage,
            "trial": trial.number,
            "params": report["params"],
            "window": report["window"],
            "funnel": report["funnel"],
            "summary": summary,
            "objective_score": score,
        }
        _write_json(reports_dir / f"trial_{trial.number:04d}.json", artifact)
        trial.set_user_attr("summary", summary)
        trial.set_user_attr("funnel", report["funnel"])
        return score

    study = optuna.create_study(
        direction="maximize",
        study_name=study_name,
        storage=storage,
        load_if_exists=True,
    )
    study.optimize(objective, n_trials=n_trials, show_progress_bar=True)
    study.trials_dataframe().to_csv(out_dir / "trials.csv", index=False)

    shortlist = top_train_trials(
        study, k=top_k, min_trades=min_trades_train
    )
    val_reports: list[dict[str, Any]] = []
    for trial in shortlist:
        params = params_from_trial(trial, base=base, frozen=frozen)
        val_report = asyncio.run(
            _replay(data_root=data_root, params=params, dataset=val_dataset)
        )
        val_reports.append(
            {
                "trial": trial.number,
                "train_summary": trial.user_attrs.get("summary"),
                "train_objective": trial.value,
                "params": asdict(params),
                "summary": val_report["summary"],
                "funnel": val_report["funnel"],
                "window": val_report["window"],
            }
        )

    ranked = rank_on_validation(
        val_reports,
        min_trades=min_trades_val,
        dd_penalty=dd_penalty,
    )
    _write_json(out_dir / "validation_shortlist.json", {"candidates": ranked})

    winner = ranked[0] if ranked else None
    if winner is None:
        return {
            "error": "no_validation_candidate",
            "out_dir": str(out_dir),
            "trials": len(study.trials),
        }

    winner_params = tcp_params_merge(base, frozen)
    winner_params = tcp_params_merge(winner_params, winner["params"])

    train_best = asyncio.run(
        _replay(data_root=data_root, params=winner_params, dataset=train_dataset)
    )
    val_best = asyncio.run(
        _replay(data_root=data_root, params=winner_params, dataset=val_dataset)
    )

    frozen_out = frozen_config_payload(
        {**winner, "params": winner_params},
        stage=stage,
        frozen_prior=frozen,
    )
    frozen_out["train_replay"] = {
        "summary": train_best["summary"],
        "funnel": train_best["funnel"],
    }
    frozen_out["validation_replay"] = {
        "summary": val_best["summary"],
        "funnel": val_best["funnel"],
    }
    _write_json(out_dir / "frozen_config.json", frozen_out)

    stage_review = build_stage_review(
        stage=stage,
        baseline_train=baseline,
        baseline_validation=baseline_validation,
        winner_train=train_best,
        winner_validation=val_best,
        validation_shortlist={"candidates": ranked},
        selected_trial=winner.get("trial"),
        validation_score=winner.get("validation_score"),
    )
    _write_json(out_dir / "stage_review.json", stage_review)

    oos_block: dict[str, Any] | None = None
    if oos_dataset is not None:
        oos_report = asyncio.run(
            _replay(data_root=data_root, params=winner_params, dataset=oos_dataset)
        )
        oos_report["label"] = "sealed_oos"
        _write_json(out_dir / "oos_report.json", oos_report)
        baseline_oos = asyncio.run(
            _replay(data_root=data_root, params=seed_params, dataset=oos_dataset)
        )
        comparison = compare_reports(baseline_oos, oos_report)
        comparison["label"] = "baseline_vs_optimized_oos"
        _write_json(out_dir / "oos_comparison.json", comparison)
        oos_block = {
            "summary": oos_report["summary"],
            "objective_score": optimization_score(
                oos_report["summary"],
                min_trades=max(2, min_trades_val // 2),
                dd_penalty=dd_penalty,
            ),
        }

    return {
        "stage": stage,
        "selected_trial": winner.get("trial"),
        "validation_score": winner.get("validation_score"),
        "out_dir": str(out_dir),
        "oos": oos_block,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Staged TCP Optuna optimization")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/swinging/optimization"))
    parser.add_argument(
        "--stage",
        type=str,
        default="breakout",
        choices=stage_names(),
    )
    parser.add_argument("--trials", type=int, default=80)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--train-start", type=str, default=None)
    parser.add_argument("--train-end", type=str, default=None)
    parser.add_argument("--val-start", type=str, default=None)
    parser.add_argument("--val-end", type=str, default=None)
    parser.add_argument("--oos-start", type=str, default=None)
    parser.add_argument("--oos-end", type=str, default=None)
    parser.add_argument(
        "--split-manifest",
        type=Path,
        default=None,
        help="Use tcp_split_manifest.json for train/val/oos dates",
    )
    parser.add_argument(
        "--frozen-params",
        type=Path,
        default=None,
        help="Prior stage frozen_config.json (params merged into search seed)",
    )
    parser.add_argument("--max-bars", type=int, default=None)
    parser.add_argument("--min-trades-train", type=int, default=8)
    parser.add_argument("--min-trades-val", type=int, default=3)
    parser.add_argument("--dd-penalty", type=float, default=0.25)
    parser.add_argument(
        "--run-oos",
        action="store_true",
        help="Run OOS replay during optimize (default: skip; use tcp_evaluate_oos once)",
    )
    args = parser.parse_args()

    train_start = args.train_start
    train_end = args.train_end
    val_start = args.val_start
    val_end = args.val_end
    oos_start = args.oos_start
    oos_end = args.oos_end
    if args.split_manifest is not None:
        windows = load_split_windows(args.split_manifest)
        train_start = windows["train"]["start"]
        train_end = windows["train"]["end"]
        val_start = windows["validation"]["start"]
        val_end = windows["validation"]["end"]
        if "oos" in windows:
            oos_start = windows["oos"]["start"]
            oos_end = windows["oos"]["end"]

    if not all([train_start, train_end, val_start, val_end]):
        raise SystemExit(
            "Provide --split-manifest or explicit --train-* and --val-* window bounds."
        )

    result = run_study(
        data_root=args.data_root,
        out_dir=args.out_dir,
        stage=args.stage,
        n_trials=args.trials,
        train_start=str(train_start),
        train_end=str(train_end),
        val_start=str(val_start),
        val_end=str(val_end),
        oos_start=str(oos_start) if oos_start else None,
        oos_end=str(oos_end) if oos_end else None,
        max_bars=args.max_bars,
        min_trades_train=args.min_trades_train,
        min_trades_val=args.min_trades_val,
        dd_penalty=args.dd_penalty,
        top_k=args.top_k,
        frozen_params_path=args.frozen_params,
        skip_oos=not args.run_oos,
    )
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()