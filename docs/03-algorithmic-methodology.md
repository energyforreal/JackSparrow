# Algorithmic trading methodology

JackSparrow runs **algorithmic-only** live decisions. There is no ML model registry, ONNX stack, training pipeline, or `agent/model_storage/` in this repository.

**Canonical product spec:** [tcp-v2.1-strategy-integrity.md](../reference/tcp-v2.1-strategy-integrity.md) and [tcp-pattern-strategy.md](../reference/tcp-pattern-strategy.md).

See also: [Logic and reasoning](05-logic-reasoning.md), [File structure](08-file-structure.md), [Deployment](10-deployment.md).

---

## Decision path

| Item | Detail |
|------|--------|
| Env | `DECISION_PATH=algorithmic` (Docker Compose default). Legacy `TRANSFORMER_DECISION_PATH` is read only when it equals `algorithmic`; other values are ignored. |
| Orchestrator | [`agent/core/mcp_orchestrator.py`](../agent/core/mcp_orchestrator.py) always calls [`evaluate_algorithmic_prediction`](../agent/core/algorithmic_decision.py). |
| Event source | `DecisionReadyEvent` with `source=algorithmic_decision`. |
| Orders | [`ALGORITHMIC_ORDERS_ENABLED`](../.env.example); eligibility via [`algorithmic_entry_policy.py`](../agent/core/algorithmic_entry_policy.py) and [`trading_handler.py`](../agent/events/handlers/trading_handler.py) (`algo_signal_validated`). |
| TCP gate | Optional `TCP_ENABLED` / `TCP_ENTRIES_REQUIRED` / `TCP_SIGNAL_AUTHORITY` ([`agent/strategy/tcp/`](../agent/strategy/tcp/)); breakout-only entry at `BREAKOUT_CONFIRMED` (or `RETEST_CONFIRMED` when retest enabled). MTF score is diagnostic when TCP is authoritative. See [Logic and reasoning](05-logic-reasoning.md) and [tcp-v2.1 spec](../reference/tcp-v2.1-strategy-integrity.md). |

---

## Multi-timeframe score

Closed **4h, 1h, 15m, and 5m** candles are fetched from Delta (see [`algorithmic_decision.py`](../agent/core/algorithmic_decision.py)). The scorer lives in [`agent/strategy/mtf_score.py`](../agent/strategy/mtf_score.py).

### Weight components (design values; sum 100)

| Component key | Points | Timeframe focus |
|---------------|--------|-----------------|
| `trend_4h` | 20 | 4h EMA trend and slope |
| `structure_1h` | 20 | 1h structure, BOS / CHoCH |
| `pattern_15m` | 15 | Chart pattern on 15m |
| `zone_rejection` | 15 | Support / resistance rejection |
| `confirm_5m` | 15 | 5m candle confirmation |
| `volume` | 10 | Volume expansion |
| `momentum` | 5 | RSI / MACD-style momentum |

Constants: [`agent/strategy/contract.py`](../agent/strategy/contract.py) (`ALGO_WEIGHTS`, `ALGO_QUALIFIED_SCORE=65`, `ALGO_HIGH_QUALITY_SCORE=80`).

- **65–79:** qualified setup (`BUY` / `SELL`)
- **80+:** high quality (`STRONG_BUY` / `STRONG_SELL`)
- **Below 65:** `HOLD`

Stops and targets use **1.5× ATR** stop and **2.5× ATR** target (`STOP_ATR_MULT`, `TAKE_PROFIT_ATR_MULT` in contract). Confidence on the wire is score ÷ 100. Position size on the decision object stays **0**; the trading handler sizes from portfolio rules.

---

## Data gates

Before scoring, [`decision_data_issues`](../agent/strategy/quality.py) rejects missing, invalid, stale, or still-forming bars (notably the latest **5m** bar must be closed for live scoring). Historical replays may omit the live clock.

---

## Features (indicators, not ML)

Pattern, structure, and indicator math:

- [`feature_store/pattern_features/`](../feature_store/pattern_features/)
- [`feature_store/market_structure.py`](../feature_store/market_structure.py)
- [`feature_store/unified_feature_engine.py`](../feature_store/unified_feature_engine.py)

The MCP feature server can still compute registry features for diagnostics; the **algorithmic path does not warm up** features via `FeatureRequestEvent` (see [MCP layer](02-mcp-layer.md)).

---

## Chart overlays

Support, resistance, and pattern markers for the market UI are built in [`agent/strategy/chart_display.py`](../agent/strategy/chart_display.py), attached via [`agent/core/chart_overlays.py`](../agent/core/chart_overlays.py).

---

## Tests

```bash
pytest tests/unit/test_algo_mtf_score.py \
  tests/unit/test_algorithmic_decision.py \
  tests/unit/test_algorithmic_entry_policy.py
```

CI also runs these in the functionality job (see [Build guide](11-build-guide.md)).

---

## Removed (do not document as active)

`research/`, `export/`, `scripts/colab/`, `agent/models/`, `agent/model_storage/`, ONNX/XGBoost dependencies, `backend/services/model_service.py`, and `/api/v1/models/status`.