# TCP price-action pattern strategy

**Current spec:** [tcp-v2.2-strategy-integrity.md](tcp-v2.2-strategy-integrity.md). Below summarizes module layout (tcp-v2.1 era naming).

JackSparrow TCP identifies setups from **chart patterns first**, confirms with **candlesticks**, and enters on **closed-candle breakouts**. EMA/ADX/RSI/MACD are not entry gates.

## Signal hierarchy

1. Structural context (4h/1h bias, CHoCH invalidation, S/R zones)
2. Primary **15m** chart pattern (1h fallback)
3. **5m** candlestick confirmation when `TCP_REQUIRE_CANDLE_CONFIRM=true`
4. Closed **5m** breakout beyond pattern boundaries
5. Risk brackets from consolidation range

## Modules

| Path | Role |
|------|------|
| `agent/strategy/tcp/chart_pattern_detector.py` | Structured `PatternHit` on 15m |
| `agent/strategy/tcp/candlestick_detector.py` | 5m confirmation candles |
| `agent/strategy/tcp/pattern_validator.py` | Hierarchy checks |
| `agent/strategy/tcp/swing_detector.py` | Confirmed pivots |
| `agent/strategy/tcp/tcp_detector.py` | Permitted direction + primary pattern |
| `agent/strategy/tcp/engine.py` | FSM including `CANDLE_CONFIRMED` |

## PatternHit fields

`name`, `direction`, `timeframe`, `start_time`, `end_time`, `boundary_high`, `boundary_low`, `neckline`, `quality`, `invalidation_price`, `breakout_status`, `metadata`.

## Research

`python research/swinging/tcp_backtest.py --data-root data/swinging` reports funnel counts including `candle_confirmations` and `candle_gate_enabled`.