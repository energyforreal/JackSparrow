"""Compare TCP backtest / optimization reports."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

from research.swinging.tcp_funnel_report import diff_funnels


def _load_report(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _summary_diff(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    keys = sorted(set(baseline.keys()) | set(candidate.keys()))
    out: dict[str, Any] = {}
    for key in keys:
        if key in {"long", "short"} and isinstance(baseline.get(key), dict):
            out[key] = _summary_diff(
                baseline.get(key) or {},
                candidate.get(key) or {},
            )
            continue
        base_val = baseline.get(key)
        cand_val = candidate.get(key)
        if isinstance(base_val, (int, float)) and isinstance(cand_val, (int, float)):
            out[key] = {
                "baseline": base_val,
                "candidate": cand_val,
                "delta": cand_val - base_val,
            }
        else:
            out[key] = {"baseline": base_val, "candidate": cand_val}
    return out


def compare_reports(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict:
    """Build comparison artifact for two full replay/optimization JSON reports."""
    base_summary = baseline.get("summary") or {}
    cand_summary = candidate.get("summary") or {}
    return {
        "baseline_window": baseline.get("window"),
        "candidate_window": candidate.get("window"),
        "params_baseline": baseline.get("params"),
        "params_candidate": candidate.get("params"),
        "summary": _summary_diff(base_summary, cand_summary),
        "funnel": diff_funnels(
            load_funnel_json_from_report(baseline),
            load_funnel_json_from_report(candidate),
        ),
    }


def load_funnel_json_from_report(report: Mapping[str, Any]) -> dict[str, int]:
    funnel = report.get("funnel")
    if isinstance(funnel, dict):
        return {k: int(v) for k, v in funnel.items()}
    return {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare TCP experiment reports")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/swinging/reports/tcp_comparison.json"),
    )
    args = parser.parse_args()
    comparison = compare_reports(_load_report(args.baseline), _load_report(args.candidate))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(comparison, indent=2, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()