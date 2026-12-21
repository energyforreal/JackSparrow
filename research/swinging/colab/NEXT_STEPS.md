# After Phase 1 implementation

1. Wait for `tcp_baseline_splits --out-dir data/swinging/reports/v2_sim_corrected` to finish.
2. Compare summaries in `v2_sim_corrected` vs legacy `data/swinging/reports/tcp_baseline_*.json`.
3. On Google Colab (CPU), run [`tcp_standalone_backtest.ipynb`](tcp_standalone_backtest.ipynb) with `DATA_SOURCE=repo` and `RUN_OPTUNA=True` (Stage-1 `breakout`) → review `stage_review.json` → staged pipeline.
4. Do **not** use legacy `stage_breakout` from the pre-v2 local run for Stage 2.
5. Single sealed OOS: `tcp_evaluate_oos` with final `frozen_config.json` only.