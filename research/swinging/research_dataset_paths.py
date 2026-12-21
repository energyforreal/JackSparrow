"""Canonical paths for the committed TCP research dataset (Colab + local)."""

from __future__ import annotations

from pathlib import Path

from agent.strategy.contract import RESOLUTIONS, SYMBOL

DATA_ROOT = Path("data/swinging")
SPLIT_MANIFEST_V2 = DATA_ROOT / "reports/v2_sim_corrected/tcp_split_manifest.json"


def ohlcv_parquet_paths(data_root: Path | None = None) -> dict[str, Path]:
    root = data_root or DATA_ROOT
    return {res: root / SYMBOL / res / "ohlcv.parquet" for res in RESOLUTIONS}


def funding_parquet_path(data_root: Path | None = None) -> Path:
    root = data_root or DATA_ROOT
    return root / SYMBOL / "funding" / "funding.parquet"


def legacy_funding_parquet_path(data_root: Path | None = None) -> Path:
    root = data_root or DATA_ROOT
    return root / SYMBOL / "5m" / "funding.parquet"


def split_manifest_path(data_root: Path | None = None) -> Path:
    root = data_root or DATA_ROOT
    return root / "reports/v2_sim_corrected/tcp_split_manifest.json"


def required_research_paths(data_root: Path | None = None) -> list[Path]:
    """Parquets + v2 split manifest required for ``DATA_SOURCE=repo``."""
    root = data_root or DATA_ROOT
    return [
        *list(ohlcv_parquet_paths(root).values()),
        split_manifest_path(root),
    ]