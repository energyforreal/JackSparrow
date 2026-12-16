"""One-parameter-at-a-time sensitivity on the training window."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_from_settings
from research.swinging.tcp_backtest import replay_tcp
from research.swinging.tcp_compare import compare_reports
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_splits import splits_from_five_frame


DEFAULT_PROBES: list[tuple[str, Any, Any]] = [
    ("breakout_min_strength_atr", 0.02, 0.20),
    ("breakout_buffer_atr", 0.05, 0.15),
    ("candle_confirm_min_score", 0.55, 0.70),
    ("adx_floor", 20.0, 30.0),
    ("setup_ttl_hours", 48.0, 24.0),
]


async def _run_probe(
    *,
    data_root: Path,
    dataset: ReplayDataset,
    baseline: TcpParams,
    field: str,
    value: Any,
    label: str,
) -> dict[str, Any]:
    if not hasattr(baseline, field):
        raise ValueError(f"unknown TcpParams field: {field}")
    params = TcpParams(**{**asdict(baseline), field: value})
    return await replay_tcp(
        data_root=data_root,
        dataset=dataset,
        params=params,
        label=label,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP parameter sensitivity (train only)")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument("--out", type=Path, default=Path("data/swinging/reports/tcp_sensitivity.json"))
    parser.add_argument("--train-frac", type=float, default=0.6)
    parser.add_argument("--val-frac", type=float, default=0.2)
    args = parser.parse_args()
    full = ReplayDataset.load(args.data_root)
    train_spec = splits_from_five_frame(
        full.frames["5m"],
        train_frac=args.train_frac,
        val_frac=args.val_frac,
    )["train"]
    train_ds = ReplayDataset.load(
        args.data_root,
        start=train_spec.start.isoformat(),
        end=train_spec.end.isoformat(),
    )
    base_params = tcp_params_from_settings()
    baseline_report = asyncio.run(
        replay_tcp(data_root=args.data_root, dataset=train_ds, params=base_params, label="baseline_train")
    )
    results: list[dict[str, Any]] = []
    for field, low, high in DEFAULT_PROBES:
        for tag, value in (("low", low), ("high", high)):
            report = asyncio.run(
                _run_probe(
                    data_root=args.data_root,
                    dataset=train_ds,
                    baseline=base_params,
                    field=field,
                    value=value,
                    label=f"{field}_{tag}",
                )
            )
            results.append(
                {
                    "field": field,
                    "variant": tag,
                    "value": value,
                    "summary": report["summary"],
                    "funnel": report["funnel"],
                    "comparison_to_baseline": compare_reports(baseline_report, report),
                }
            )
    payload = {
        "train_window": train_ds.window,
        "baseline_summary": baseline_report["summary"],
        "probes": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()