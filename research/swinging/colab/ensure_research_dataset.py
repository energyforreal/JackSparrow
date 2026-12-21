"""Verify and normalize the committed TCP research dataset (no network)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from research.swinging.research_dataset_paths import (
    DATA_ROOT,
    funding_parquet_path,
    legacy_funding_parquet_path,
    ohlcv_parquet_paths,
    split_manifest_path,
)
from research.swinging.tcp_data_fingerprint import fingerprint_from_parquet


def normalize_funding_layout(data_root: Path) -> None:
    """Copy legacy ``5m/funding.parquet`` to ``funding/funding.parquet`` when needed."""
    dest = funding_parquet_path(data_root)
    if dest.is_file():
        return
    legacy = legacy_funding_parquet_path(data_root)
    if legacy.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, dest)


def verify_research_dataset(data_root: Path) -> dict[str, object]:
    """Raise ``FileNotFoundError`` if the fixed dataset is incomplete."""
    missing: list[str] = []
    for res, path in ohlcv_parquet_paths(data_root).items():
        if not path.is_file():
            missing.append(f"{res}: {path}")
    manifest = split_manifest_path(data_root)
    if not manifest.is_file():
        missing.append(str(manifest))
    if missing:
        raise FileNotFoundError(
            "Research dataset missing in repo (push parquets + manifest):\n"
            + "\n".join(missing)
        )
    normalize_funding_layout(data_root)
    fingerprint = fingerprint_from_parquet(data_root)
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    five_rows = int((fingerprint.get("resolutions") or {}).get("5m", {}).get("rows") or 0)
    manifest_rows = int(
        (manifest_data.get("data_fingerprint") or {})
        .get("resolutions", {})
        .get("5m", {})
        .get("rows")
        or 0
    )
    if manifest_rows and five_rows != manifest_rows:
        print(
            f"[WARN] manifest 5m rows ({manifest_rows}) != parquet ({five_rows}); "
            "re-run tcp_baseline_splits or refresh manifest",
            file=sys.stderr,
        )
    return {
        "data_root": str(data_root),
        "split_manifest": str(manifest),
        "bars_5m": five_rows,
        "fingerprint": fingerprint,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify committed TCP research OHLCV")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    info = verify_research_dataset(args.data_root)
    print(json.dumps(info, indent=2, default=str))


if __name__ == "__main__":
    main()