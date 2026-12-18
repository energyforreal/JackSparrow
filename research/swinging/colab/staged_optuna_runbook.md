# Staged Optuna runbook

## Between every stage

1. Open `stage_review.json` — compare **default vs winner** on train and validation.
2. Open `validation_shortlist.json` — inspect top-K, not only trial 0.
3. Check safeguards: reject more-trades-lower-expectancy and train-up-validation-down flags.
4. Do **not** use OOS during tuning (`tcp_optimize` skips OOS unless `--run-oos`).

## Immutable artifacts

Keep each `frozen_config.json` read-only; Stage N+1 must pass `--frozen-params` from Stage N.

## Stage order

1. `breakout`
2. `risk` — `--frozen-params .../stage_breakout/frozen_config.json`
3. `candle`
4. `consolidation`
5. `trend_zone`

## Final seal

One run of `tcp_evaluate_oos` on the last stage’s `frozen_config.json` only.