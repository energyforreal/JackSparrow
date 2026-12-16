"""One-shot sealed OOS replay for a frozen TCP configuration."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from agent.strategy.tcp.params import tcp_params_from_settings, tcp_params_merge
from research.swinging.tcp_backtest import replay_tcp
from research.swinging.tcp_compare import compare_reports
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_split_manifest import load_split_windows


def _load_params(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data.get("params"), dict):
        return dict(data["params"])
    raise ValueError(f"no params block in {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sealed OOS evaluation")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument("--frozen-config", type=Path, required=True)
    parser.add_argument("--baseline-report", type=Path, required=True)
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/swinging/reports/tcp_oos_evaluation.json"),
    )
    args = parser.parse_args()
    windows = load_split_windows(args.split_manifest)
    oos = windows.get("oos")
    if oos is None:
        raise SystemExit("split manifest has no oos window")
    dataset = ReplayDataset.load(
        args.data_root, start=oos["start"], end=oos["end"]
    )
    params = tcp_params_merge(
        tcp_params_from_settings(),
        _load_params(args.frozen_config),
    )
    optimized = asyncio.run(
        replay_tcp(
            data_root=args.data_root,
            params=params,
            dataset=dataset,
            label="sealed_oos_optimized",
        )
    )
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    comparison = compare_reports(baseline, optimized)
    payload = {
        "optimized": optimized,
        "comparison_to_baseline_report": comparison,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()