"""Walk-forward TCP evaluation on calendar train/validation folds."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_from_settings, tcp_params_merge
from research.swinging.tcp_backtest import _load_parquet, replay_tcp
from research.swinging.tcp_metrics import optimization_score
from research.swinging.tcp_windows import iter_monthly_walk_forward


def _load_params(path: Path | None) -> TcpParams:
    if path is None or not path.is_file():
        return tcp_params_from_settings()
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get("params") if isinstance(data.get("params"), dict) else data
    if not isinstance(raw, dict):
        return tcp_params_from_settings()
    return tcp_params_merge(tcp_params_from_settings(), raw)


async def _run_fold(
    data_root: Path,
    *,
    params: TcpParams,
    fold,
    min_trades: int,
    dd_penalty: float,
) -> dict[str, Any]:
    train = await replay_tcp(
        data_root=data_root,
        params=params,
        start=fold.train_start.isoformat(),
        end=fold.train_end.isoformat(),
    )
    val = await replay_tcp(
        data_root=data_root,
        params=params,
        start=fold.val_start.isoformat(),
        end=fold.val_end.isoformat(),
    )
    return {
        "label": fold.label,
        "train_window": {
            "start": fold.train_start.isoformat(),
            "end": fold.train_end.isoformat(),
        },
        "val_window": {
            "start": fold.val_start.isoformat(),
            "end": fold.val_end.isoformat(),
        },
        "train_summary": train["summary"],
        "val_summary": val["summary"],
        "train_score": optimization_score(
            train["summary"],
            min_trades=min_trades,
            dd_penalty=dd_penalty,
        ),
        "val_score": optimization_score(
            val["summary"],
            min_trades=min_trades,
            dd_penalty=dd_penalty,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-forward TCP folds")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument("--params-json", type=Path, default=None)
    parser.add_argument("--train-months", type=int, default=6)
    parser.add_argument("--val-months", type=int, default=1)
    parser.add_argument("--min-trades", type=int, default=30)
    parser.add_argument("--dd-penalty", type=float, default=0.25)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/swinging/reports/tcp_walk_forward.json"),
    )
    args = parser.parse_args()
    params = _load_params(args.params_json)
    five = _load_parquet(args.data_root, "5m")
    folds = list(
        iter_monthly_walk_forward(
            five,
            train_months=args.train_months,
            val_months=args.val_months,
        )
    )
    results = [
        asyncio.run(
            _run_fold(
                args.data_root,
                params=params,
                fold=fold,
                min_trades=args.min_trades,
                dd_penalty=args.dd_penalty,
            )
        )
        for fold in folds
    ]
    payload = {
        "params": asdict(params),
        "folds": results,
        "aggregate_val_score": (
            sum(item["val_score"] for item in results) / len(results) if results else 0.0
        ),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"wrote {args.out} ({len(results)} folds)")


if __name__ == "__main__":
    main()