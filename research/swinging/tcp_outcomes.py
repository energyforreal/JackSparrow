"""Aggregate TCP setup outcome logs."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence


def load_outcomes(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def aggregate_outcomes(
    rows: Sequence[Mapping[str, Any]] | None = None,
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    """Summarize rejection reasons and terminal states."""
    if rows is None:
        if path is None:
            raise ValueError("path or rows required")
        rows = load_outcomes(path)
    by_reason: Counter[str] = Counter()
    by_state: Counter[str] = Counter()
    by_direction_reason: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        reason = str(row.get("rejection_reason") or row.get("state") or "unknown")
        state = str(row.get("state") or "unknown")
        direction = str(row.get("direction") or "unknown")
        by_reason[reason] += 1
        by_state[state] += 1
        by_direction_reason[direction][reason] += 1
    return {
        "rows": len(rows),
        "by_rejection_reason": dict(by_reason.most_common()),
        "by_terminal_state": dict(by_state.most_common()),
        "by_direction_and_reason": {
            direction: dict(counter.most_common())
            for direction, counter in sorted(by_direction_reason.items())
        },
    }