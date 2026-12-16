"""Local dataset fingerprints for research reports (no network I/O)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent.strategy.contract import RESOLUTIONS, SYMBOL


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
    return out