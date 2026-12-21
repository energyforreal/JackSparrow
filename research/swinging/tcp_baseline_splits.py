"""Generate train / validation / OOS baseline reports from local historical data."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import pandas as pd

from agent.strategy.contract import SYMBOL
from agent.strategy.quality import normalize_ohlcv
from agent.strategy.tcp.params import tcp_params_hash
from research.swinging.tcp_backtest import replay_tcp
from research.swinging.tcp_data_fingerprint import fingerprint_from_parquet
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_frozen_config import tcp_params_for_replay
from research.swinging.tcp_outcomes import aggregate_outcomes
from research.swinging.tcp_splits import (
    assert_splits_cover_frame,
    split_window_iso,
    splits_from_five_frame,
)


def _git_sha() -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _load_normalized_five(data_root: Path) -> pd.DataFrame:
    path = data_root / SYMBOL / "5m" / "ohlcv.parquet"
    if not path.is_file():
        raise FileNotFoundError(path)
    return normalize_ohlcv(pd.read_parquet(path))


def run_chronological_baselines(
    *,
    data_root: Path,
    out_dir: Path,
    params: Any,
    train_frac: float = 0.6,
    val_frac: float = 0.2,
    min_trades_per_split: int | None = None,
) -> dict[str, Any]:
    """Run train/val/oos replays and write manifest + JSON reports."""
    five = _load_normalized_five(data_root)
    splits = splits_from_five_frame(
        five,
        train_frac=train_frac,
        val_frac=val_frac,
    )
    assert_splits_cover_frame(five, splits)
    fingerprint = fingerprint_from_parquet(data_root)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, Any] = {
        "split_definition": {
            name: split_window_iso(spec) for name, spec in splits.items()
        },
        "data_fingerprint": fingerprint,
        "rows_5m_full": len(five),
        "git_sha": _git_sha(),
        "parameter_hash": tcp_params_hash(params),
        "sim_revision": "v2_warmup_single_position_event_funding",
        "split_eval_bars": {},
    }

    reports: dict[str, dict[str, Any]] = {}
    for name, spec in splits.items():
        dataset = ReplayDataset.load(
            data_root,
            start=spec.start.isoformat(),
            end=spec.end.isoformat(),
        )
        eval_bars = dataset.eval_bar_end - dataset.eval_bar_start + 1
        if dataset.window.get("bars_5m") != str(eval_bars):
            raise ValueError(
                f"{name}: eval window bars mismatch "
                f"{dataset.window.get('bars_5m')} vs {eval_bars}"
            )
        report = asyncio.run(
            replay_tcp(
                data_root=data_root,
                dataset=dataset,
                label=name,
                params=params,
            )
        )
        manifest["split_eval_bars"][name] = {
            "bars_5m": report.get("window", {}).get("bars_5m"),
            "start": report.get("window", {}).get("start"),
            "end": report.get("window", {}).get("end"),
            "trades_executed": (report.get("funnel") or {}).get("trades_executed"),
        }
        out_path = out_dir / f"tcp_baseline_{name}.json"
        out_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        reports[name] = report["summary"]
        trades = int(report["summary"].get("trades") or 0)
        print(f"wrote {out_path} trades={trades} eval_bars={eval_bars}")
        if min_trades_per_split is not None and trades < min_trades_per_split:
            raise SystemExit(
                f"{name} has {trades} trades (need>={min_trades_per_split}); "
                "fix data window or params before optimization"
            )

    (out_dir / "tcp_split_manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str),
        encoding="utf-8",
    )
    return {"manifest": manifest, "summaries": reports}


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP chronological split baselines")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/swinging/reports"),
    )
    parser.add_argument("--train-frac", type=float, default=0.6)
    parser.add_argument("--val-frac", type=float, default=0.2)
    parser.add_argument(
        "--outcomes",
        type=Path,
        default=None,
        help="Optional setup_outcomes.jsonl from replay logging (not repo defaults)",
    )
    parser.add_argument(
        "--frozen-config",
        type=Path,
        default=None,
        help="Optional frozen_config.json; merges params over tcp_params_from_settings()",
    )
    parser.add_argument(
        "--min-trades-per-split",
        type=int,
        default=None,
        help="Fail if any split has fewer executed trades (research gate)",
    )
    args = parser.parse_args()
    params = tcp_params_for_replay(args.frozen_config)
    result = run_chronological_baselines(
        data_root=args.data_root,
        out_dir=args.out_dir,
        params=params,
        train_frac=args.train_frac,
        val_frac=args.val_frac,
        min_trades_per_split=args.min_trades_per_split,
    )
    if args.outcomes is not None and args.outcomes.is_file():
        agg = aggregate_outcomes(path=args.outcomes)
        (args.out_dir / "tcp_outcomes_aggregate.json").write_text(
            json.dumps(agg, indent=2),
            encoding="utf-8",
        )
        print(f"wrote {args.out_dir / 'tcp_outcomes_aggregate.json'}")
    elif args.outcomes is not None:
        print(f"skip outcomes aggregate (missing {args.outcomes})")
    print(json.dumps(result["summaries"], indent=2))


if __name__ == "__main__":
    main()