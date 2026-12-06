# Backend Documentation

## Overview

The **FastAPI backend** is the presentation-tier API: REST, WebSocket fanout to the Next.js dashboard, and a command bridge to the agent over WebSocket.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

Algorithmic-only note: **`model_service` and `/models/status` are removed.** Signals are exposed via **`/signal/*`** routes; health treats model serving as **not applicable** when `DECISION_PATH=algorithmic`.

---

## Table of Contents

- [Architecture](#architecture)
- [API routes](#api-routes)
- [WebSocket](#websocket)
- [Agent bridge](#agent-bridge)
- [Health and readiness](#health-and-readiness)
- [Services layer](#services-layer)
- [Security](#security)
- [Related documentation](#related-documentation)

---

## Architecture

```
frontend ──REST/WS──► backend/api/main.py
                           ├── routes (health, trading, portfolio, market, signal, admin)
                           ├── websocket/unified_manager.py
                           └── services (agent_service, health_poller, …)
                                    │
                                    └── WS ──► agent:8003
```

---

## API routes

| Prefix | Module | Purpose |
|--------|--------|---------|
| `/api/v1/health` | `health.py` | Composite health + trading_ready score |
| `/api/v1/trading` | `trading.py` | Commands and trade queries |
| `/api/v1/portfolio` | `portfolio.py` | Balances, positions, PnL |
| `/api/v1/market` | `market.py` | Candles, overlays |
| `/api/v1/signal` | `signal.py` | Latest algorithmic signal, edge history |
| `/api/v1/admin` | `admin.py` | Control, emergency stop |
| `/api/v1/system` | `system.py` | Time sync |

OpenAPI: `/docs` when running locally.

---

## WebSocket

`unified_manager.py` multiplexes:

- **Client connections** (browser dashboard)  
- **Agent connection** (inbound events: decisions, health, fills)

Decision payloads include `market_context.decision_path: algorithmic` and algo score fields for UI components (`AlgorithmicVerdict`, etc.).

---

## Agent bridge

- `AGENT_WS_URL` — e.g. `ws://agent:8003` in Docker, `ws://localhost:8003` locally  
- `agent_service.py` — send commands (status, predict, mode changes)  
- `agent_event_subscriber.py` — ingest events, update Redis caches, broadcast to clients  

`USE_AGENT_WEBSOCKET` should remain true for normal operation.

---

## Health and readiness

[`health.py`](../backend/api/routes/health.py):

- Loads agent status from Redis / last heartbeat  
- **`models_scored: false`** when decision path is not model-based (algorithmic default)  
- `model_serving` component → `status: not_applicable`  
- Overall **`trading_ready`** score omits model weight for algorithmic deployments  
- Still checks DB, Redis, agent WS, Delta reachability where configured  

Frontend health cards should not treat missing `model_nodes` as a failure in algo-only mode.

---

## Services layer

| Service | Role |
|---------|------|
| `health_poller.py` | Background refresh of health cache |
| `portfolio_service.py` | Aggregations for API |
| `market_service.py` | Market data proxy |
| `trade_persistence_service.py` | DB writes for trades |
| `time_service.py` | Normalized timestamps |
| `feature_service.py` | Optional MCP feature client (not on algo hot path) |

**Removed**: `model_service.py`, ML signal proxy routes.

---

## Security

- JWT + API key middleware on sensitive routes  
- CORS: browser origins in `CORS_ORIGINS`; Docker internal origin merge  
- Rate limiting on REST; stricter admin limits  
- Secrets only in gitignored `.env` (see [Deployment](10-deployment.md))

---

## Related documentation

- [Architecture](01-architecture.md)  
- [Features](04-features.md)  
- [Frontend](07-frontend.md)  
- [Deployment](10-deployment.md)  