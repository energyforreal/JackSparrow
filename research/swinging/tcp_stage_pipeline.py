"""Run staged Optuna passes (breakout → … → trend_zone) chaining frozen configs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

DEFAULT_STAGES = ("breakout", "risk", "candle", "consolidation", "trend_zone")


def main() -> None:
    parser = argparse.ArgumentParser(description="Chain TCP optimization stages")
    parser.add_argument("--data-root", type=Path, default=Path("data/swinging"))
    parser.add_argument(
        "--split-manifest",
        type=Path,
        default=Path("data/swinging/reports/tcp_split_manifest.json"),
    )
    parser.add_argument(
        "--base-out",
        type=Path,
        default=Path("data/swinging/optimization/staged"),
    )
    parser.add_argument("--trials", type=int, default=80)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument(
        "--stages",
        type=str,
        nargs="*",
        default=list(DEFAULT_STAGES),
    )
    args = parser.parse_args()
    frozen: Path | None = None
    for stage in args.stages:
        out_dir = args.base_out / stage
        cmd = [
            sys.executable,
            "-m",
            "research.swinging.tcp_optimize",
            "--data-root",
            str(args.data_root),
            "--out-dir",
            str(out_dir),
            "--stage",
            stage,
            "--trials",
            str(args.trials),
            "--top-k",
            str(args.top_k),
            "--split-manifest",
            str(args.split_manifest),
        ]
        if frozen is not None:
            cmd.extend(["--frozen-params", str(frozen)])
        print(" ".join(cmd), flush=True)
        subprocess.run(cmd, check=True)
        frozen = out_dir / "frozen_config.json"
        if not frozen.is_file():
            raise SystemExit(f"stage {stage} produced no frozen_config.json")
    print(json.dumps({"final_frozen_config": str(frozen)}, indent=2))


if __name__ == "__main__":
    main()