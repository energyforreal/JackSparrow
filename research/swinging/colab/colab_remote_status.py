"""Quick Colab VM status for Stage-1 breakout optimize."""
from __future__ import annotations

from pathlib import Path

ROOT = Path("/content/JackSparrow")
OUT = ROOT / "data/swinging/optimization/v2_stage_breakout"
REPORTS = OUT / "reports"


def main() -> None:
    print("ROOT exists", ROOT.is_dir())
    if REPORTS.is_dir():
        trials = sorted(REPORTS.glob("trial_*.json"))
        print("trial_reports", len(trials))
        if trials:
            print("latest", trials[-1].name)
    for name in ("frozen_config.json", "stage_review.json", "validation_shortlist.json"):
        p = OUT / name
        print(name, "OK" if p.is_file() else "missing")
    log = Path("/content/stage1_optuna.log")
    if log.is_file():
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        print("log_tail:")
        for line in lines[-8:]:
            print(line)
    done = Path("/content/v2_stage_breakout.zip")
    print("artifact_zip", done.is_file(), done.stat().st_size if done.is_file() else 0)


if __name__ == "__main__":
    main()