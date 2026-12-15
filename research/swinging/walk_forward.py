"""Walk-forward TCP replay over train/validation/OOS windows."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from research.swinging.tcp_backtest import replay_tcp


async def _run_fold(data_root: Path, *, max_bars: int | None, label: str) -> dict:
    report = await replay_tcp(data_root=data_root, max_bars=max_bars)
    return {"label": label, "funnel": report["funnel"], "summary": report["summary"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-forward TCP folds")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument(
        "--fold-bars",
        type=int,
        default=5000,
        help="5m bars per fold when slicing from the end",
    )
    parser.add_argument("--folds", type=int, default=3)
    args = parser.parse_args()
    results = []
    for i in range(args.folds):
        max_bars = args.fold_bars * (i + 1)
        results.append(
            asyncio.run(
                _run_fold(args.data_root, max_bars=max_bars, label=f"fold_{i + 1}")
            )
        )
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()