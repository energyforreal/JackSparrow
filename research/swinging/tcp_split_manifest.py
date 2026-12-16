"""Load train / val / OOS windows from split manifest JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_split_windows(manifest: Path) -> dict[str, dict[str, str]]:
    data: dict[str, Any] = json.loads(manifest.read_text(encoding="utf-8"))
    definition = data.get("split_definition") or {}
    out: dict[str, dict[str, str]] = {}
    for key in ("train", "validation", "oos"):
        block = definition.get(key) or definition.get(
            "val" if key == "validation" else key
        )
        if not isinstance(block, dict):
            continue
        out[key] = {
            "start": str(block["start"]),
            "end": str(block["end"]),
        }
    if "train" not in out or "validation" not in out:
        raise ValueError(f"manifest missing train/validation windows: {manifest}")
    return out