# TCP-v2.2 strategy integrity

Specification for the JackSparrow TCP breakout engine (`TCP_SPEC_VERSION=tcp-v2.2`).

Extends [tcp-v2.1-strategy-integrity.md](tcp-v2.1-strategy-integrity.md). Doctrine: [price-action-pattern-intelligence.md](price-action-pattern-intelligence.md).

## Signal flow

1. Closed OHLCV on 4h / 1h / 15m / 5m.
2. Layer 1: 4h trend, impulse and pullback on 15m, CHoCH invalidation.
3. Layer 2: clustered 1h/4h zones; \(Rel_z\) then \(Q_z\) selection; zone integrity on 1h closes.
4. Layer 3: multi-candidate 15m patterns; 5m candle geometry confirmation.
5. Layer 4: tiered consolidation (SHORT / NORMAL / EXTENDED) after impulse + pullback.
6. Layer 5: closed 5m breakout; optional retest; `ENTRY_APPROVED`.

`setup_kind` defaults to `TREND_CONTINUATION`. Every setup carries `setup_id` and append-only `decision_events`.

## Key env vars

Inherits v2.1 vars. Additional behaviour:

| Variable | Role |
|----------|------|
| `TCP_ZONE_CLUSTER_ALPHA` | ATR multiplier for pivot clustering (default from params) |
| `TCP_CONSOLIDATION_TIER_SHORT` | Short-tier bar window (default 4–6) |
| `TCP_CANDLE_GEOMETRY_GATE` | Prefer geometry checks over score-only gate (default true when v2.2) |

## Funnel metrics (backtest)

`trend_opportunities`, `pullbacks`, `zone_approaches`, `zone_selection_rejects`, `consolidations` (by tier), `pattern_confirmed`, `candle_confirmations`, `breakouts`, `rejected_breakouts`, `entries_approved`, `trades_executed`, `missed_continuations` (defined in backtest module).

## Regression tests

```bash
pytest tests/unit/test_tcp_contract.py \
  tests/unit/test_tcp_continuation_market.py \
  tests/unit/test_tcp_zone_selection.py \
  tests/unit/test_tcp_pattern_geometry.py \
  tests/unit/test_tcp_pattern_trend.py \
  tests/unit/test_tcp_pattern_detectors.py \
  tests/unit/test_tcp_zone_lifecycle.py \
  tests/unit/test_tcp_setup_ledger.py \
  tests/unit/test_tcp_retest.py \
  tests/unit/test_algorithmic_entry_policy_tcp.py
```

## Acceptance checklist

- [ ] Impulse and pullback required before tiered consolidation qualifies.
- [ ] SHORT-tier consolidation can qualify without NORMAL bar count.
- [ ] Zone selection logs rejected candidates; relevance beats raw reaction count.
- [ ] Symmetrical triangle does not auto-assign direction pre-breakout.
- [ ] Multi-candidate patterns: confluence selection, not priority list break.
- [ ] 5m wick does not mark 1h zone BROKEN; 1h close does.
- [ ] `decision_events` reconstructable from payload / outcome store.
- [ ] Backtest funnel v2.2 vs v2.1 baseline documented.
- [ ] OOS expectancy report after costs.

## Release gate

All three: functional tests, opportunity funnel (not trade count alone), economic OOS validation.