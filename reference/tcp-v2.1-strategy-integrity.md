# TCP-v2.1 strategy integrity

Specification for the JackSparrow TCP breakout engine (`TCP_SPEC_VERSION=tcp-v2.1`).

## Signal flow

1. Closed OHLCV on 4h / 1h / 15m / 5m.
2. 4h structure classifies trend; 4h/1h conflict invalidates setup.
3. Primary 15m chart pattern (`pattern_geometry.py` boundaries).
4. Zone approach and strict consolidation: \(Q = Z \land P \land C \land V_{optional}\).
5. Contextual 5m candle confirmation (score ≥ `TCP_CANDLE_CONFIRM_MIN_SCORE`).
6. Closed 5m breakout; optional retest when `TCP_RETEST_ENTRY_ENABLED=true`.
7. `ENTRY_APPROVED` — direction authoritative when `TCP_SIGNAL_AUTHORITY` / `TCP_ENTRIES_REQUIRED`.

## Key env vars

| Variable | Default | Role |
|----------|---------|------|
| `TCP_SIGNAL_AUTHORITY` | true | MTF diagnostic; TCP sets direction |
| `TCP_REQUIRE_PRIMARY_PATTERN` | true | Pattern required for consolidation |
| `TCP_CONSOLIDATION_VOLUME_REQUIRED` | false | Optional volume contraction |
| `TCP_CANDLE_CONFIRM_MIN_SCORE` | 0.55 | Candle context gate |
| `TCP_RETEST_ENTRY_ENABLED` | false | Retest FSM branch |
| `SIM_INTRABAR_ASSUMPTION` | stop_first | Backtest same-bar SL/TP |

## Execution idempotency

One initial entry per `symbol:setup_id` via `setup_execution_ledger.py` (live + backtest registry).

## Backtest

`research/swinging/tcp_backtest.py` uses `tcp_execution_sim.py`: next-bar open fill, slippage, event-based funding when parquet present, `MAX_HOLD_BARS["5m"]`, one open position per symbol, duplicate setup skips, eval-window funnel attribution with OHLCV warm-up (`TCP_REPLAY_WARMUP_BARS_5M`).

### Optimization and sealed OOS

Staged Optuna (`tcp_optimize`, `tcp_stage_pipeline`) uses train and validation only by default. Do not peek at the OOS split during tuning. After all stages are frozen, run once: `python -m research.swinging.tcp_evaluate_oos`. Use `tcp_optimize --run-oos` only for ad-hoc debugging.

## Regression tests

```bash
pytest tests/unit/test_tcp_pattern_geometry.py \
  tests/unit/test_tcp_pattern_trend.py \
  tests/unit/test_tcp_setup_ledger.py \
  tests/unit/test_tcp_retest.py \
  tests/unit/test_algorithmic_entry_policy_tcp.py \
  tests/unit/test_algorithmic_decision.py
```

## Acceptance checklist

- [ ] Pattern boundaries differ from generic 20-bar window on flag fixtures.
- [ ] Wide-range pattern alone does not qualify consolidation.
- [ ] 4h/1h bias conflict returns `tcp_structure_conflict`.
- [ ] Duplicate `setup_id` rejected at trading handler.
- [ ] Backtest funnel reports `duplicate_setup_skips` when setup stays approved.