"""Local dataset fingerprints for research reports (no network I/O)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from agent.strategy.contract import RESOLUTIONS, SYMBOL
from agent.strategy.quality import frame_sha256, gap_report, normalize_ohlcv


def fingerprint_from_parquet(data_root: Path) -> dict[str, Any]:
    """Fingerprint OHLCV parquets on disk (authoritative for Colab bootstrap)."""
    out: dict[str, Any] = {"symbol": SYMBOL, "data_root": str(data_root), "resolutions": {}}
    for res in RESOLUTIONS:
        path = data_root / SYMBOL / res / "ohlcv.parquet"
        if not path.is_file():
            out["resolutions"][res] = {"error": "missing_parquet"}
            continue
        frame = normalize_ohlcv(pd.read_parquet(path))
        report = gap_report(frame, res)
        out["resolutions"][res] = {
            "rows": report["rows"],
            "earliest": report["earliest"],
            "latest": report["latest"],
            "sha256": frame_sha256(frame),
            "completeness": report.get("completeness"),
        }
    five = out["resolutions"].get("5m") or {}
    out["primary_sha256"] = five.get("sha256")
    out["earliest"] = five.get("earliest")
    out["latest"] = five.get("latest")
    out["source"] = "parquet"
    return out


def load_data_fingerprint(data_root: Path) -> dict[str, Any]:
    """Load OHLCV manifest metadata from ``data/swinging`` cache only."""
    out: dict[str, Any] = {"symbol": SYMBOL, "data_root": str(data_root), "resolutions": {}}
    for res in RESOLUTIONS:
        manifest = data_root / SYMBOL / res / "ohlcv_manifest.json"
        if not manifest.is_file():
            out["resolutions"][res] = {"error": "missing_manifest"}
            continue
        meta = json.loads(manifest.read_text(encoding="utf-8"))
        out["resolutions"][res] = {
            "rows": meta.get("rows"),
            "earliest": meta.get("earliest"),
            "latest": meta.get("latest"),
            "sha256": meta.get("sha256"),
            "completeness": meta.get("completeness"),
        }
    five = out["resolutions"].get("5m") or {}
    out["primary_sha256"] = five.get("sha256")
    out["earliest"] = five.get("earliest")
    out["latest"] = five.get("latest")
    out["source"] = "manifest"
    parquet_fp = fingerprint_from_parquet(data_root)
    five_pq = (parquet_fp.get("resolutions") or {}).get("5m") or {}
    five_manifest_rows = (out["resolutions"].get("5m") or {}).get("rows")
    five_parquet_rows = five_pq.get("rows")
    if (
        five_manifest_rows is not None
        and five_parquet_rows is not None
        and int(five_manifest_rows) != int(five_parquet_rows)
    ):
        return parquet_fp
    return out