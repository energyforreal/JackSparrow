"""Read-only snapshot of why the live TC-BR path stays in ``NO_SETUP``.

The report names the failed 4h flag and the 1h structure check. It does not
change thresholds and it does not place an order.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from research.swinging.contract import BAR_MINUTES, RESOLUTIONS, SYMBOL
from research.swinging.trend_consolidation_backtest import _closed_row, _prepare, run_replay
from research.swinging.trend_consolidation_live import evaluate_trend_consolidation
from research.swinging.trend_consolidation_params import TrendConsolidationParams, resolve_params
from research.swinging.trend_detector import TREND_DOWN, TREND_UP, explain_trend


def load_frames_from_dir(path: Path) -> dict[str, pd.DataFrame]:
    """Load the four OHLCV frames from ``{resolution}.parquet`` or ``.csv``.

    Args:
        path: Directory containing one file per resolution.

    Returns:
        Frames keyed by ``5m``, ``15m``, ``1h``, and ``4h``.

    Raises:
        FileNotFoundError: If a resolution is missing.
    """
    frames: dict[str, pd.DataFrame] = {}
    for name in RESOLUTIONS:
        parquet = path / f"{name}.parquet"
        csv_path = path / f"{name}.csv"
        if parquet.is_file():
            frames[name] = pd.read_parquet(parquet)
        elif csv_path.is_file():
            frames[name] = pd.read_csv(csv_path)
        else:
            raise FileNotFoundError(f"Missing {name}.parquet or {name}.csv in {path}")
    return frames


def _stamp(value: datetime | pd.Timestamp | None) -> str | None:
    if value is None:
        return None
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    return stamp.isoformat()


def trend_frequency(
    frames: Mapping[str, pd.DataFrame],
    *,
    as_of: datetime | pd.Timestamp,
    params: TrendConsolidationParams | None = None,
) -> dict[str, Any]:
    """Count 4h completeness and 1h agreement across closed 5m bars.

    Args:
        frames: OHLCV keyed by resolution.
        as_of: Ignore bars that close after this time.
        params: Thresholds. Defaults are not modified.

    Returns:
        Frequency counts plus the replay state histogram.
    """
    resolved = params if params is not None else resolve_params()
    prepared = _prepare(frames)
    five = prepared.get("5m", pd.DataFrame())
    limit = pd.Timestamp(as_of)
    if limit.tzinfo is None:
        limit = limit.tz_localize("UTC")
    else:
        limit = limit.tz_convert("UTC")
    bars = 0
    h4_complete = 0
    h4_four = 0
    h1_if_aligned = 0
    last_trend_time: pd.Timestamp | None = None
    last_trend_state: str | None = None
    if not five.empty and "time" in five.columns:
        for index in range(len(five)):
            opened = pd.Timestamp(five["time"].iloc[index])
            if opened.tzinfo is None:
                opened = opened.tz_localize("UTC")
            decision_time = opened + pd.Timedelta(minutes=BAR_MINUTES["5m"])
            if decision_time > limit:
                break
            h4 = _closed_row(prepared["4h"], "4h", decision_time)
            h1 = _closed_row(prepared["1h"], "1h", decision_time)
            if not h4 or not h1:
                continue
            bars += 1
            diag = explain_trend(h4, h1, resolved)
            misses = list(diag.get("h4_misses") or [])
            if not misses:
                h4_complete += 1
            elif len(misses) == 1:
                h4_four += 1
            if not list(diag.get("h1_misses_if_4h") or []):
                h1_if_aligned += 1
            if diag.get("trend_state") in (TREND_UP, TREND_DOWN):
                last_trend_time = decision_time
                last_trend_state = str(diag.get("trend_state"))
    replay = run_replay(frames, params=resolved, as_of=limit)
    return {
        "bars_scored": bars,
        "h4_complete": h4_complete,
        "h4_four_of_five": h4_four,
        "h1_would_align_if_4h_complete": h1_if_aligned,
        "last_trend_state": last_trend_state,
        "last_trend_time": _stamp(last_trend_time),
        "state_counts": dict(replay.state_counts),
        "replay_data_issues": list(replay.data_issues),
    }


def diagnose_frames(
    frames: Mapping[str, pd.DataFrame],
    *,
    as_of: datetime | pd.Timestamp,
    symbol: str = SYMBOL,
    params: TrendConsolidationParams | None = None,
) -> dict[str, Any]:
    """Score one clock and summarize how often the trend gate passed.

    Args:
        frames: OHLCV keyed by resolution.
        as_of: Decision clock.
        symbol: Instrument label.
        params: Optional parameter override. Defaults stay unchanged.

    Returns:
        Live diagnostic plus the recent-bar frequency report.
    """
    resolved = params if params is not None else resolve_params()
    live = evaluate_trend_consolidation(
        frames,
        as_of=as_of,
        symbol=symbol,
        params=resolved,
    )
    decision = live.trading_decision
    return {
        "symbol": symbol,
        "as_of": _stamp(as_of),
        "watch_state": live.watch_state,
        "signal": decision.get("signal"),
        "score": decision.get("score"),
        "valid": decision.get("valid"),
        "score_breakdown": decision.get("score_breakdown") or {},
        "data_issues": list(live.data_issues),
        "tcbr_diag": dict(live.tcbr_diag),
        "frequency": trend_frequency(frames, as_of=as_of, params=resolved),
    }


async def _load_live(symbol: str) -> dict[str, pd.DataFrame]:
    from agent.core.algorithmic_decision import load_algorithmic_frames

    return await load_algorithmic_frames(symbol)


def main(argv: list[str] | None = None) -> int:
    """Print the current TC-BR diagnostic as JSON.

    Args:
        argv: Optional argument vector. Defaults to ``sys.argv``.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description="Print why TC-BR is in NO_SETUP.")
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument(
        "--frames-dir",
        default="",
        help="Directory of 5m/15m/1h/4h parquet or csv files. Live Delta fetch when omitted.",
    )
    args = parser.parse_args(argv)
    if args.frames_dir:
        frames = load_frames_from_dir(Path(args.frames_dir))
    else:
        frames = asyncio.run(_load_live(args.symbol))
    report = diagnose_frames(
        frames,
        as_of=datetime.now(timezone.utc),
        symbol=args.symbol,
    )
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
