"""Tests for committed research dataset verification."""

from __future__ import annotations

from pathlib import Path

import pytest

from research.swinging.colab.ensure_research_dataset import verify_research_dataset


@pytest.mark.skipif(
    not Path("data/swinging/BTCUSD/5m/ohlcv.parquet").is_file(),
    reason="committed dataset not present in workspace",
)
def test_verify_research_dataset_local() -> None:
    info = verify_research_dataset(Path("data/swinging"))
    assert int(info.get("bars_5m") or 0) > 10_000