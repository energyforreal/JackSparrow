# Logic & Reasoning Documentation

## Overview

JackSparrow’s live decision path is **algorithmic only**. Multi-timeframe market structure on **closed** 4h, 1h, 15m, and 5m bars is scored in [`agent/strategy/mtf_score.py`](../agent/strategy/mtf_score.py). The MCP orchestrator wraps that score in a reasoning chain and emits `DecisionReadyEvent` with `source=algorithmic_decision`.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

Environment: `DECISION_PATH=algorithmic` (see [Algorithmic methodology](03-algorithmic-methodology.md)). Legacy transformer / ONNX / fusion paths are **removed**.

---

## Table of Contents

- [End-to-end flow](#end-to-end-flow)
- [Data gates](#data-gates)
- [Scoring and signals](#scoring-and-signals)
- [Policy verdict and reasoning](#policy-verdict-and-reasoning)
- [Entry policy](#entry-policy)
- [Risk and execution gates](#risk-and-execution-gates)
- [Triggers](#triggers)
- [Position management](#position-management)
- [Related documentation](#related-documentation)

---

## End-to-end flow

```mermaid
sequenceDiagram
  participant MDS as MarketDataService
  participant ORCH as MCPOrchestrator
  participant ALGO as algorithmic_decision
  participant SCORE as mtf_score
  participant TH as TradingEventHandler
  participant RISK as RiskManager
  participant EX as Execution

  MDS->>ORCH: ModelPredictionRequestEvent
  ORCH->>ALGO: evaluate_algorithmic_prediction
  ALGO->>SCORE: score_frames (4 TF OHLCV)
  SCORE-->>ALGO: action, score, brackets, quality
  ALGO-->>ORCH: policy_verdict + market_context
  ORCH->>TH: DecisionReadyEvent
  TH->>TH: algorithmic_entry_reject (optional)
  TH->>RISK: trade intent
  RISK->>EX: RISK_APPROVED + ALGORITHMIC_ORDERS_ENABLED
```

1. **Trigger** — `CandleClosedEvent` or price fluctuation above threshold schedules a prediction request.  
2. **Load frames** — [`load_algorithmic_frames`](../agent/core/algorithmic_decision.py) fetches closed candles from Delta (or uses test `algo_frames`).  
3. **Score** — `score_frames` applies weighted components (see [Algorithmic methodology](03-algorithmic-methodology.md)).  
4. **Build decision** — [`build_algorithmic_decision`](../agent/strategy/decision_contract.py) maps score → `BUY` / `SELL` / `HOLD`, ATR stop/target, position sizing hints.  
5. **Orchestrator** — Adds reasoning steps, sets `market_context.decision_path=algorithmic`, `algo_signal_validated` when action is long/short.  
6. **Trading handler** — Entry policy, portfolio checks, risk approval, then execution if orders are enabled.

---

## Data gates

Before scoring, [`decision_data_issues`](../agent/strategy/quality.py) validates all four resolutions:

| Issue pattern | Meaning |
|---------------|---------|
| `missing_{tf}` | No OHLCV for timeframe |
| `invalid_{tf}` | Bad schema or non-positive OHLCV |
| `stale_{tf}` | Last **closed** bar older than `max_stale_bars` bar lengths |
| `forming_{tf}` | Ignored when an earlier closed bar exists |

Any issue forces **HOLD** with diagnostic reason codes on the decision payload.

---

## Scoring and signals

**Weights** (design constants in [`contract.py`](../agent/strategy/contract.py)):

| Component | Weight |
|-----------|--------|
| 4h trend | 20 |
| 1h structure | 20 |
| 15m pattern | 15 |
| Zone rejection | 15 |
| 5m confirm | 15 |
| Volume | 10 |
| Momentum | 5 |

**Quality bands**

- `qualified` — score ≥ `ALGO_QUALIFIED_SCORE` (65)  
- `high` — score ≥ `ALGO_HIGH_QUALITY_SCORE` (80)  
- Below qualified → effectively hold-side behavior in mapping  

**Signals** — `long` / `short` actions become `BUY`/`SELL` (and STRONG variants when quality is high). Structural **invalidation** strings block entries at the policy layer.

Features used inside the scorer pull from [`feature_store/market_structure.py`](../feature_store/market_structure.py) and `pattern_features/`; this is separate from the optional MCP feature HTTP server.

---

## Policy verdict and reasoning

The orchestrator attaches a lightweight **reasoning chain**:

- Step describing algorithmic score and components  
- Conclusion aligned with `PolicyVerdict` (`signal`, `confidence`, sizing)  
- `market_context` includes `algo_score`, `quality`, `invalidation`, chart-oriented hints for UI  

`DecisionReadyEvent` does **not** place orders. It records intent for downstream gates.

---

## Entry policy

[`algorithmic_entry_reject`](../agent/core/algorithmic_entry_policy.py) runs in the trading handler before portfolio/risk:

| Reject reason | Cause |
|---------------|--------|
| `invalid_decision_path` | Not `algorithmic` |
| `invalid_signal` | Not a directional entry signal |
| `below_algorithmic_threshold` | Score under qualified floor |
| `structural_invalidation` | Non-empty invalidation |
| `algorithmic_signal_not_validated` | `algo_signal_validated` is false |
| `algorithmic_invalid_brackets` | Stop/target missing or wrong side of entry |
| `tcp_*` | When `TCP_ENTRIES_REQUIRED=true`, missing or invalid TCP metadata (fail-closed) |

This module intentionally does **not** read `ALGORITHMIC_ORDERS_ENABLED`; that flag is enforced in execution after risk approval.

### TCP (Trend-Continuation Pullback) gate

When `TCP_ENABLED=true`, [`evaluate_algorithmic_prediction`](../agent/core/algorithmic_decision.py) advances the TCP price-action engine on each closed candle (`TCP_SPEC_VERSION`, typically **tcp-v2.2**). Setup hierarchy: **trend + impulse/pullback → relevant 1h zone (\(Rel_z\)) → tiered 15m consolidation → multi-candidate chart pattern → contextual 5m candlestick → closed 5m breakout** (`BREAKOUT_CONFIRMED`, optional retest). Canonical doctrine: [price-action-pattern-intelligence.md](../reference/price-action-pattern-intelligence.md), integrity: [tcp-v2.2-strategy-integrity.md](../reference/tcp-v2.2-strategy-integrity.md). With `TCP_SIGNAL_AUTHORITY` / `TCP_ENTRIES_REQUIRED`, MTF score is **diagnostic only** and does not gate direction at `ENTRY_APPROVED`.

| Env | Purpose |
|-----|---------|
| `TCP_SIGNAL_AUTHORITY` | Direction and eligibility from TCP when approved (default true) |
| `TCP_REQUIRE_PRIMARY_PATTERN` | Consolidation requires aligned primary chart pattern |
| `TCP_REQUIRE_CANDLE_CONFIRM` | Mandatory 5m candlestick before breakout (default true) |
| `TCP_CANDLE_CONFIRM_MIN_SCORE` | Contextual candle score floor (default 0.55) |
| `TCP_RETEST_ENTRY_ENABLED` | Optional `RETEST_WAIT` → `RETEST_CONFIRMED` after breakout |
| `TCP_INCLUDE_MTF_SCORE` | Compute algo MTF score for UI without gating TCP |
| `TCP_CONTINUATION_EMA_TAG` | EMA stack alignment metadata on payload (`continuation_ema_aligned`) |

Structlog funnel events include `tcp_pattern_detected`, `tcp_candle_confirmed`, `tcp_candle_waiting`, plus existing `tcp_trend_identified` … `tcp_breakout_confirmed` … `tcp_entry_approved`.

Consolidation-based stop/target populate `execution_plan` with `sl_tp_source=tcp`. Exits use stop loss and take profit only (no dedicated trend-reversal exit).

**Paper TCP-only deployment**

1. `TCP_ENABLED=true`, `TCP_ENTRIES_REQUIRED=true`, `ALGORITHMIC_ORDERS_ENABLED=true` on testnet/paper.
2. Confirm structlog events `tcp_trend_identified` … `tcp_breakout_confirmed` … `tcp_entry_approved` in `logs/agent.log`.
3. After each session: `python tools/commands/reconcile_risk_approvals.py <agent.log>` — every approval should have fill, rejection, or execution failure.
4. Historical replay: `python research/swinging/tcp_backtest.py --data-root data/swinging`.

Do not enable `TCP_ENTRIES_REQUIRED` on live until paper reconciliation and sealed OOS backtest pass.

---

## Risk and execution gates

Order placement requires **all** of:

1. `RISK_APPROVED` from risk manager  
2. `ALGORITHMIC_ORDERS_ENABLED=true`  
3. Valid brackets and Delta testnet connectivity  
4. Risk payload includes `algo_signal_validated` when the path is algorithmic  

Paper vs live semantics follow project config; production docs assume **Delta India testnet**.

---

## Triggers

| Event | Typical use |
|-------|-------------|
| `CandleClosedEvent` | Re-score after bar close (especially 5m/15m) |
| `PriceFluctuationEvent` | Re-score when price moves beyond `PRICE_FLUCTUATION_THRESHOLD_PCT` |

The scorer uses the **last closed bar** per timeframe; a forming 5m candle does not zero the score.

---

## Position management

- **Stops / targets** — Derived from ATR multiples in the decision contract (`STOP_ATR_MULT`, `TAKE_PROFIT_ATR_MULT`).  
- **Max hold** — Bar limits per resolution in contract constants.  
- **Legacy ML reversal exit** — `trading_handler._try_ml_reversal_exit_while_policy_hold` remains for backward-compatible env flags (`position_exit_on_ml_reversal_enabled`); it consults deprecated `ml_validation` fields in `market_context` and is a **no-op** when algorithmic context has no ML payload. Prefer bracket and policy HOLD exits for algo-only deployments.

Optional **vector memory** / self-awareness hooks (if enabled) may annotate reasoning but do not replace the algorithmic score as decision authority.

---

## Related documentation

- [Architecture](01-architecture.md)  
- [Algorithmic methodology](03-algorithmic-methodology.md)  
- [Features](04-features.md)  
- [MCP layer](02-mcp-layer.md)  
- [Deployment](10-deployment.md)  