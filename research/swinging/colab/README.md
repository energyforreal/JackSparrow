# TCP on Google Colab

TCP replay is **CPU-bound** (pandas + `TcpStateEngine`). Use a **CPU** runtime with high RAM. GPU does not speed trials.

## Standalone backtest (fixed data in git)

Notebook: [`tcp_standalone_backtest.ipynb`](tcp_standalone_backtest.ipynb)

1. **Commit and push** the fixed dataset: `data/swinging/BTCUSD/**/*.parquet`, manifests, and `reports/v2_sim_corrected/tcp_split_manifest.json` (see [`data/swinging/README.md`](../../data/swinging/README.md)). ~1.5 MB total.
2. Open the notebook in Colab; set **`GIT_REF`** to the branch that contains that commit.
3. Keep **`DATA_SOURCE`: `"repo"`** (default) — runs `ensure_research_dataset`, no zip upload and no Delta fetch.
4. Optional **`DATA_SOURCE`: `"delta"`** only when you intentionally want a rolling window via `bootstrap_swinging_data.py`.
5. Leave **`RUN_OPTUNA`: `False`** for a baseline-only replay.
6. Download `/content/tcp_colab_backtest.zip` when finished.

### Stage-1 Optuna on the same notebook

After the baseline matches `v2_sim_corrected`, set **`RUN_OPTUNA`: `True`** (keep `OPTUNA_STAGE`: `"breakout"`, `OPTUNA_TRIALS`: `30`). The notebook clones git, loads repo parquets, runs `tcp_optimize` on the v2 split manifest, and **does not** pass `--run-oos`. Expect hours on CPU. Review `optimization/stage_review.json` in the zip before Stage 2.

For later stages, set `OPTUNA_STAGE`, `OPTUNA_OUT_DIR`, and `OPTUNA_FROZEN_PARAMS` to the previous stage `frozen_config.json`. Do not apply the winner to live trading until sealed OOS.

Verify locally before push:

```bash
python -m research.swinging.colab.ensure_research_dataset
```

**Integrity checks:** Bootstrap refreshes `ohlcv_manifest.json` from downloaded parquets (stale manifests from git are ignored when row counts disagree). The notebook fails if fetch returns far fewer than `TARGET_BARS_5M` (~525 bars usually means Delta India pagination stopped early — update to the latest bootstrap + `perpetual_data_fetcher`; all OHLCV is fetched from **`https://api.india.delta.exchange/v2/history/candles`** with no API key). Baseline splits are computed on the full 5m parquet; the manifest records `rows_5m_full`, `git_sha`, and `parameter_hash`. Do **not** pass `--outcomes` to `tcp_baseline_splits` in Colab unless you generated `setup_outcomes.jsonl` during replay (the repo’s `data/tcp_outcomes/` file is unrelated historical data).

CLI equivalents (after clone + bootstrap):

```bash
python -m research.swinging.tcp_baseline_splits --data-root data/swinging --out-dir data/swinging/reports/colab_standalone
python -m research.swinging.tcp_backtest --data-root data/swinging --start ... --end ... --out report.json
# optional: --frozen-config path/to/frozen_config.json
```

## Optuna Stage-1 (zip upload workflow)

**Fastest path (Windows):** use [Google Colab CLI](https://github.com/googlecolab/google-colab-cli) via **WSL**.

**Notebook via CLI** (same as [`tcp_v2_stage1_breakout.ipynb`](tcp_v2_stage1_breakout.ipynb)):

```bash
wsl bash "/mnt/d/ATTRAL/Projects/Trading Agent 2/research/swinging/colab/run_colab_notebook.sh"
```

This repacks `jacksparrow_src.zip` / `jacksparrow_colab_data.zip` (POSIX paths for Linux), uploads to session `tcp-v2-stage1`, and runs:

`colab exec -s tcp-v2-stage1 -f .../tcp_v2_stage1_breakout.ipynb`

**Python runner** (better for multi-hour Optuna; no notebook save quirks):

```bash
wsl bash ".../run_colab_exec_only.sh"
```

If Colab says too many active VMs: `colab stop -s tcp-v2-stage1` or `COLAB_FORCE_NEW=1 .../run_colab_notebook.sh`.

**Exec timeout:** `colab exec` defaults to **30 seconds**. Stage‑1 needs hours — scripts pass `--timeout 86400` (override with `COLAB_EXEC_TIMEOUT=...`). If the CLI disconnects while Optuna is still running, the VM kernel may stay busy; wait and use `run_colab_status.sh` / `run_colab_download.sh` rather than starting a second exec immediately.

Or open the notebook in the Colab UI (Drive/git workflow in older cells).

On your PC, pack data once:

```powershell
cd research\swinging\colab
.\pack_colab_data.ps1
```

Upload `jacksparrow_colab_data.zip` to Colab `/content/` or copy `BTCUSD` + manifest to Google Drive.

## 1. Prepare data locally

Upload to Drive or the Colab session:

- `data/swinging/BTCUSD/{5m,15m,1h,4h}/ohlcv.parquet`
- `data/swinging/BTCUSD/funding/funding.parquet` (optional)
- `data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json` (after re-baseline)

## 2. Colab setup cell

```python
!git clone https://github.com/energyforreal/JackSparrow.git
%cd JackSparrow
!git checkout swinging-algo-only
!pip install -q -r agent/requirements.txt
```

Mount Drive and symlink data (adjust path):

```python
from google.colab import drive
drive.mount("/content/drive")
!mkdir -p data/swinging
!cp -r "/content/drive/MyDrive/jacksparrow/data/swinging/BTCUSD" data/swinging/
!cp "/content/drive/MyDrive/jacksparrow/reports/tcp_split_manifest.json" \
    data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json
```

## 3. Stage-1 breakout (no OOS peek)

```bash
python -m research.swinging.tcp_optimize \
  --stage breakout \
  --trials 80 \
  --top-k 8 \
  --split-manifest data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json \
  --out-dir data/swinging/optimization/v2_stage_breakout \
  --min-trades-train 8 \
  --min-trades-val 2
```

OOS is **skipped by default**. Review `stage_review.json` before Stage 2.

## 4. Full staged pipeline

```bash
python -m research.swinging.tcp_stage_pipeline \
  --split-manifest data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json \
  --base-out data/swinging/optimization/staged \
  --trials 80 \
  --top-k 8
```

Chain uses each stage’s `frozen_config.json`; do not restart from defaults.

## 5. Download artifacts

Zip and copy to local machine:

```python
!zip -r optimization.zip data/swinging/optimization
# then download optimization.zip from Colab file browser
```

## 6. Sealed OOS (once, locally or Colab)

After the final stage is frozen:

```bash
python -m research.swinging.tcp_evaluate_oos \
  --frozen-config data/swinging/optimization/staged/trend_zone/frozen_config.json \
  --baseline-report data/swinging/reports/v2_sim_corrected/tcp_baseline_oos.json \
  --split-manifest data/swinging/reports/v2_sim_corrected/tcp_split_manifest.json \
  --out data/swinging/reports/tcp_oos_evaluation.json
```

See [`staged_optuna_runbook.md`](staged_optuna_runbook.md) for review gates between stages.