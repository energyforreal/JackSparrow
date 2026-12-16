# Architecture Documentation

## System Architecture Overview

**JackSparrow** uses a **three-tier architecture**:

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

1. **Data layer** — Delta Exchange market data, optional MCP feature server, TimescaleDB/Redis  
2. **Intelligence layer** — Agent core: algorithmic MTF scoring, risk, execution  
3. **Presentation layer** — FastAPI backend + Next.js dashboard  

---

## Table of Contents

- [Three-Tier Architecture](#three-tier-architecture)
- [Algorithmic signal path](#algorithmic-signal-path)
- [MCP integration (algo-only)](#mcp-integration-algo-only)
- [Component definitions](#component-definitions)
- [Communication protocols](#communication-protocols)
- [Data flow](#data-flow)
- [Error handling](#error-handling)
- [Related documentation](#related-documentation)

---

## Three-Tier Architecture

### Layer 1: Data Layer

**Market Data Service** (`agent/data/market_data_service.py`)

- Polls or streams BTCUSD prices from Delta India testnet  
- Emits `PriceFluctuationEvent`, `CandleClosedEvent`, and related market events  
- Circuit breakers on REST/WebSocket failures  

**MCP Feature Server** (optional diagnostics)

- Computes registry features from OHLCV via `feature_store/`  
- **Not** on the hot path for algorithmic scoring (scorer builds its own frames)  

**Persistence**

- PostgreSQL/TimescaleDB for trades, audit, agent state  
- Redis for caches, last-signal snapshots, health heartbeats  

### Layer 2: Intelligence Layer

**Signal generation (algorithmic only)**

- [`agent/core/algorithmic_decision.py`](../agent/core/algorithmic_decision.py) loads closed 4h, 1h, 15m, 5m candles  
- Optional **TCP gate** ([`agent/strategy/tcp/`](../agent/strategy/tcp/)): trend → zone → consolidation → closed 5m breakout must qualify before MTF scoring emits a directional signal (see [Logic — TCP](05-logic-reasoning.md#tcp-trend-continuation-pullback-gate))  
- [`agent/strategy/mtf_score.py`](../agent/strategy/mtf_score.py) produces score, signal, ATR brackets (secondary filter after TCP breakout when `TCP_ENABLED`)  
- [`agent/core/mcp_orchestrator.py`](../agent/core/mcp_orchestrator.py) wraps the result in reasoning + `PolicyVerdict` and emits `DecisionReadyEvent` (`source=algorithmic_decision`)  

**Risk and execution**

- `TradingEventHandler` validates algo eligibility, brackets, portfolio margin  
- Risk manager approves or rejects before `RISK_APPROVED` and Delta testnet execution  

**Decision authority**

`DECISION_READY` expresses trade *intent* only. Orders require risk approval, `ALGORITHMIC_ORDERS_ENABLED`, and execution gates.

### Layer 3: Presentation Layer

- **Backend** (`backend/`) — REST, WebSocket to UI, agent command bridge  
- **Frontend** (`frontend/`) — Dashboard, signal panels, health monitor  

---

## Algorithmic signal path

```mermaid
flowchart LR
  candles[ClosedCandles] --> tcp[TcpStateEngine]
  tcp -->|no breakout| hold[HOLD diagnostics]
  tcp -->|breakout| mtf[mtf_score]
  mtf --> dre[DecisionReady]
  dre --> handler[trading_handler]
```

```
Delta OHLCV → market_data_handler (trigger)
            → ModelPredictionRequestEvent
            → mcp_orchestrator.process_prediction_request
            → evaluate_algorithmic_prediction (+ TcpStateEngine when TCP_ENABLED)
            → score_frames (agent/strategy) after qualified breakout only
            → DecisionReadyEvent → backend WS → frontend
```

Environment: `DECISION_PATH=algorithmic` (see [Algorithmic methodology](03-algorithmic-methodology.md)). TCP is configured via `TCP_ENABLED` / `TCP_ENTRIES_REQUIRED` (see [Deployment](10-deployment.md)).

---

## MCP integration (algo-only)

| Component | Role today |
|-----------|------------|
| MCP Orchestrator | Starts feature server + vector store; runs algo predictions |
| MCP Feature Protocol | Optional feature HTTP (`:8002`); warm-up skipped for algo path |
| MCP Model Protocol | **Removed** — no `agent/models/`, no registry |
| MCP Reasoning | Lightweight chain on orchestrator result (score step, conclusion) |

See [MCP layer](02-mcp-layer.md).

---

## Component definitions

| Component | Location |
|-----------|----------|
| Intelligent agent | `agent/core/intelligent_agent.py` |
| MCP orchestrator | `agent/core/mcp_orchestrator.py` |
| Strategy / score | `agent/strategy/` |
| Trading handler | `agent/events/handlers/trading_handler.py` |
| Execution | `agent/core/execution.py` |
| Backend API | `backend/api/main.py` |
| Agent bridge | `backend/services/agent_service.py`, WebSocket manager |

---

## Communication protocols

- **Agent ↔ Backend**: WebSocket command channel (predictions, health, control)  
- **Backend ↔ Frontend**: WebSocket unified manager; REST for portfolio/chart  
- **Agent ↔ Delta**: REST + optional WebSocket (`WEBSOCKET_URL`)  

---

## Data flow

1. Price move or candle close triggers decision pipeline  
2. Orchestrator scores MTF structure (closed bars only)  
3. `DecisionReadyEvent` includes `trading_decision` + `market_context.decision_path=algorithmic`  
4. Trading handler applies entry policy and risk  
5. Fills and positions sync back through backend to UI  

Chart overlays: [`agent/core/chart_overlays.py`](../agent/core/chart_overlays.py) → support/resistance/patterns for Market Analysis.

---

## Error handling

- Scoring failures return `HOLD` with `error_code` (e.g. stale/missing timeframe)  
- Delta circuit breakers degrade health; agent may continue in monitoring mode  
- Structured logging via `structlog` (see [Logging](12-logging.md))  

---

## Related documentation

- [Algorithmic methodology](03-algorithmic-methodology.md)  
- [Logic and reasoning](05-logic-reasoning.md)  
- [MCP layer](02-mcp-layer.md)  
- [File structure](08-file-structure.md)  
- [Deployment](10-deployment.md)  