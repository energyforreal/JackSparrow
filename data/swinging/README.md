# Swinging research data

## Fixed dataset in git (`v2_sim_corrected`)

OHLCV parquets under `BTCUSD/{5m,15m,1h,4h}/` and the chronological split manifest are **committed to the repository** so Google Colab can `git clone` without uploading zips.

| Artifact | Path |
|----------|------|
| OHLCV | `BTCUSD/*/ohlcv.parquet` + `ohlcv_manifest.json` |
| Funding (optional sim) | `BTCUSD/funding/funding.parquet` |
| Split manifest | `reports/v2_sim_corrected/tcp_split_manifest.json` |
| Baseline reports | `reports/v2_sim_corrected/tcp_baseline_*.json` |

After updating parquets locally, refresh manifests and split definition:

```bash
python -m research.swinging.tcp_baseline_splits --data-root data/swinging --out-dir data/swinging/reports/v2_sim_corrected
python -m research.swinging.colab.ensure_research_dataset
```

Then `git add data/swinging/BTCUSD ...` and push. Colab notebooks with `DATA_SOURCE=repo` verify paths via `ensure_research_dataset`.

## Legacy zip upload

`research/swinging/colab/pack_colab_data.ps1` remains for offline copies; prefer **repo clone** when parquets are pushed.