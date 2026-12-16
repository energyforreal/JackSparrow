# Price action pattern intelligence — JackSparrow TCP

Canonical trading doctrine for the Trend Continuation Pullback engine. Detection code must follow geometry and lifecycle rules here; thresholds are tunable via config and backtests, not buried as magic numbers in the decision path.

## Core principle

Chart patterns describe what price is forming. Candlestick patterns describe immediate buyer/seller behaviour. Support and resistance identify where interest previously concentrated. A **closed-candle breakout** triggers entry. Risk management decides execution.

Indicators (EMA, ADX, RSI, MACD) are diagnostic metadata only; they do not gate entries.

## Five intelligence layers (one hierarchy)

1. **Market and trend** — trend, impulse, pullback, structural invalidation.
2. **Support and resistance** — zone quality \(Q_z\), relevance \(Rel_z\), integrity (independent).
3. **Pattern** — multi-candidate chart geometry; contextual candlesticks.
4. **Consolidation** — short / normal / extended pause after valid impulse and pullback.
5. **Entry** — closed 5m breakout, optional retest, structural SL/TP, risk validation.

\(Q_z\), \(Rel_z\), and integrity never bypass pattern → candle (if required) → breakout.

## Chart pattern intelligence

Continuation: bull/bear flag, ascending/descending triangle, symmetrical triangle (neutral until breakout), rectangle (when implemented).

Reversal: double top/bottom, head and shoulders / inverse H&S.

Rules:

- Validate actual geometry; do not trust feature flags alone.
- Evaluate all valid candidates; do not stop at fixed priority order.
- Distinguish forming vs confirmed; only closed candles confirm.
- Symmetrical triangles remain neutral until breakout.

## Candlestick intelligence

Context required: location at zone, alignment with chart-pattern hypothesis. Not a standalone entry signal.

## Support and resistance (SR-01–SR-12)

| Rule | Behaviour |
|------|-----------|
| SR-01 | Zones, not exact prices |
| SR-02 | Confirmed swing pivots only |
| SR-03 | Cluster nearby pivots |
| SR-04 | Higher timeframe structural weight |
| SR-05 | Reaction count, strength, recency, integrity |
| SR-06 | Role reversal after confirmed break |
| SR-07 | Wick penetration ≠ structural break (1h close for zone break) |
| SR-08 | Detect weakening zones |
| SR-09 | Rank by confluence with setup pattern |
| SR-10 | Never enter on touch alone |
| SR-11 | Use next opposing zone for trade space |
| SR-12 | Record zone interactions and outcomes |

\(Q_z = f(R,S,T,F,C,D)\) measures historical quality. \(Rel_z\) measures usefulness for the current setup. Select by relevance first, then quality.

## Trend continuation through pullback and consolidation

**Setup kind:** `TREND_CONTINUATION` (default TCP).

Mandatory sequence: trend → pullback → relevant zone → tiered consolidation → validated pattern → candle context → closed breakout → risk.

Consolidation does not trigger orders. Retest entry is optional; breakout entry is primary.

Fundamental rule: trade the pause in the trend at a meaningful structural location; execute when continuation is confirmed by close.

## Pattern lifecycle

`FORMING` → `DETECTED` → `VALIDATED` → `BREAKOUT_CONFIRMED` → `ENTRY_ELIGIBLE` → terminal (`FAILED`, `INVALIDATED`, `EXPIRED`, …).

Mapped to existing `TcpState` values in code; metadata carries impulse, pullback, and tier.

## Release principles

1. Functional correctness (tests).
2. Opportunity recovery without arbitrary bar-count or wrong-zone selection.
3. Economic validation (OOS expectancy after costs). Higher trade count alone is not success.