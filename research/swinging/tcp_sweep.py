"""Staged TCP parameter experiments (CLI wrapper)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_from_settings
from research.swinging.tcp_backtest import replay_tcp


async def run_baseline(
    data_root: Path,
    max_bars: int | None,
    *,
    params: TcpParams | None = None,
) -> dict:
    return await replay_tcp(
        data_root=data_root,
        max_bars=max_bars,
        params=params or tcp_params_from_settings(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP parameter sweep placeholder")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument("--max-bars", type=int, default=5000)
    parser.add_argument("--out", type=Path, default=Path("data/swinging/reports/tcp_baseline.json"))
    args = parser.parse_args()
    _ = TcpParams()
    report = asyncio.run(run_baseline(args.data_root, args.max_bars))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()