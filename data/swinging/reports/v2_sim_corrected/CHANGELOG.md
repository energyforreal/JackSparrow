# Simulator revision v2

Baseline reports in this folder use the corrected research replay:

- **Warm-up:** 800 × 5m bars before each split eval window; indicators prepared on extended load.
- **Attribution:** Funnel and trades counted inside eval window only.
- **Portfolio:** One open simulated position per symbol (`entries_blocked_open_position` funnel).
- **Funding:** Event timestamps between entry and exit (not per-bar constant rate).
- **Fills:** `stop_first` default; `mid` → `ambiguous_intrabar`; gap-through-stop on open.

Compare to pre-v2 reports under `data/swinging/reports/tcp_baseline_*.json`.