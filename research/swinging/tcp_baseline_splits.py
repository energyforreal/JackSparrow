"""Generate train / validation / OOS baseline reports from local historical data."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from research.swinging.tcp_backtest import replay_tcp
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_frozen_config import tcp_params_for_replay
from research.swinging.tcp_outcomes import aggregate_outcomes
from research.swinging.tcp_splits import split_window_iso, splits_from_five_frame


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
        default=Path("data/tcp_outcomes/setup_outcomes.jsonl"),
    )
    parser.add_argument(
        "--frozen-config",
        type=Path,
        default=None,
        help="Optional frozen_config.json; merges params over tcp_params_from_settings()",
    )
    args = parser.parse_args()
    params = tcp_params_for_replay(args.frozen_config)
    full_ds = ReplayDataset.load(args.data_root)
    splits = splits_from_five_frame(
        full_ds.frames["5m"],
        train_frac=args.train_frac,
        val_frac=args.val_frac,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "split_definition": {
            name: split_window_iso(spec) for name, spec in splits.items()
        },
        "data_fingerprint": full_ds.fingerprint,
        "sim_revision": "v2_warmup_single_position_event_funding",
    }
    (args.out_dir / "tcp_split_manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    reports: dict[str, dict] = {}
    for name, spec in splits.items():
        dataset = ReplayDataset.load(
            args.data_root,
            start=spec.start.isoformat(),
            end=spec.end.isoformat(),
        )
        report = asyncio.run(
            replay_tcp(
                data_root=args.data_root,
                dataset=dataset,
                label=name,
                params=params,
            )
        )
        out_path = args.out_dir / f"tcp_baseline_{name}.json"
        out_path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        reports[name] = report["summary"]
        print(f"wrote {out_path} trades={report['summary']['trades']}")
    if args.outcomes.is_file():
        agg = aggregate_outcomes(path=args.outcomes)
        (args.out_dir / "tcp_outcomes_aggregate.json").write_text(
            json.dumps(agg, indent=2),
            encoding="utf-8",
        )
        print(f"wrote {args.out_dir / 'tcp_outcomes_aggregate.json'}")
    else:
        print(f"skip outcomes aggregate (missing {args.outcomes})")
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()