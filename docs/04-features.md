# Features Documentation

## Overview

JackSparrow is an AI-assisted **algorithmic** trading agent for **Delta Exchange India testnet**. Live signals come from multi-timeframe structure scoring—not from ML model ensembles.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

---

## Table of Contents

- [Algorithmic signal features](#algorithmic-signal-features)
- [Market data and triggers](#market-data-and-triggers)
- [Feature store (structure and patterns)](#feature-store-structure-and-patterns)
- [Chart and UI overlays](#chart-and-ui-overlays)
- [Trading and risk features](#trading-and-risk-features)
- [Dashboard and operations](#dashboard-and-operations)
- [Related documentation](#related-documentation)

---

## Algorithmic signal features

**Multi-timeframe score** ([`agent/strategy/mtf_score.py`](../agent/strategy/mtf_score.py)) on closed 4h, 1h, 15m, 5m bars:

| Component | Role |
|-----------|------|
| 4h trend | Higher-timeframe bias |
| 1h structure | BOS / swing context |
| 15m patterns | Candlestick + chart pattern contribution |
| Zone rejection | Support/resistance reaction |
| 5m confirm | Entry alignment on lowest TF |
| Volume / momentum | Confirmatory weight |

**Outputs**: numeric score, `qualified` / `high` quality, long/short/hold **action**, ATR-based stop and target, invalidation codes.

**Gates**: [`decision_data_issues`](../agent/strategy/quality.py) blocks stale or missing frames.

Details: [Algorithmic methodology](03-algorithmic-methodology.md), [Logic and reasoning](05-logic-reasoning.md).

---

## Market data and triggers

- **Delta REST + WebSocket** for tickers and candles (`agent/data/market_data_service.py`)  
- **Candle close** and **price fluctuation** (`PRICE_FLUCTUATION_THRESHOLD_PCT`) schedule new predictions  
- Circuit breakers and stale-ticker REST fallback  
- India testnet hosts only (enforced in config)

---

## Feature store (structure and patterns)

Used by the scorer and optionally exposed via MCP feature HTTP:

| Module | Purpose |
|--------|---------|
| `market_structure.py` | Swings, zones, trend flags |
| `structure_constants.py` | Shared thresholds |
| `pattern_features/candlestick_patterns.py` | Rule-based candle labels |
| `pattern_features/chart_patterns.py` | Classical pattern detectors |
| `perpetual_features.py` | Funding/OI helpers when data exists |
| `feature_pipeline.py` / `feature_cache.py` | Batch + cache utilities |

**Removed**: `transformer_btcusd/`, drift estimators tied to ML training, recognition_15m training tensors.

---

## Chart and UI overlays

[`agent/core/chart_overlays.py`](../agent/core/chart_overlays.py) and [`agent/strategy/chart_display.py`](../agent/strategy/chart_display.py) supply support/resistance and pattern hints for the Market Analysis view.

REST: backend market routes; signal history via [`backend/api/routes/signal.py`](../backend/api/routes/signal.py).

---

## Trading and risk features

- **Paper/testnet execution** on Delta with isolated margin defaults  
- **Entry policy** — qualified score, invalidation, bracket validation ([`algorithmic_entry_policy.py`](../agent/core/algorithmic_entry_policy.py)); when `TCP_ENTRIES_REQUIRED=true`, valid TCP `ENTRY_APPROVED` metadata is mandatory (fail-closed)  
- **Trading Intelligence (TCP v0.4.7)** — `trading_decision.tcp.dashboard` exposes pipeline stages (`PASSED` / `WAITING` / `NOT_STARTED` / `INVALIDATED`), measured vs required values (zone distance in ATR, consolidation range, etc.), `next_expected_event`, and `decision_explanation` (replacing raw debug strings on the overview card). Setup **score** is lifecycle progress (20→100); **signal confidence** stays separate until MTF/TCP entry qualification.  
- **Order flag** — `ALGORITHMIC_ORDERS_ENABLED` must be true for live placement  
- Portfolio fraction lot sizing, emergency stop, admin rate limits  
- Trade persistence and position reconcile on startup  

---

## Dashboard and operations

- Real-time WebSocket: decisions, health, portfolio  
- Health monitor: agent heartbeat, Delta connectivity; **no** model node penalty when path is algorithmic  
- Structured logging, audit trails, optional log forwarding  
- Docker Compose stack: postgres, redis, agent, backend, frontend (+ optional Qdrant profile)

---

## Related documentation

- [Architecture](01-architecture.md)  
- [MCP layer](02-mcp-layer.md)  
- [Backend](06-backend.md)  
- [Frontend](07-frontend.md)  
- [Deployment](10-deployment.md)  