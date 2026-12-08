# Deployment Documentation

## Overview

Deploy JackSparrow with **Docker Compose** (recommended) or bare-metal processes. The default stack runs **`DECISION_PATH=algorithmic`** with **no model bundle volumes**.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Environment variables](#environment-variables)
- [Docker Compose](#docker-compose)
- [Services](#services)
- [Health and trading_ready](#health-and-trading_ready)
- [Logs and data volumes](#logs-and-data-volumes)
- [Optional Qdrant profile](#optional-qdrant-profile)
- [Production checklist](#production-checklist)
- [Related documentation](#related-documentation)

---

## Prerequisites

- Docker Engine + Compose v2  
- Delta India **testnet** API key/secret  
- Strong passwords for Postgres and Redis in `.env`  
- Copy `.env.example` → `.env` and override secrets  

---

## Environment variables

| Variable | Default (compose) | Purpose |
|----------|-------------------|---------|
| `DECISION_PATH` | `algorithmic` | Only supported live decision path |
| `ALGORITHMIC_ORDERS_ENABLED` | from `.env.example` | Allow Delta order placement after risk |
| `DELTA_EXCHANGE_*` | testnet URLs | REST + auth |
| `WEBSOCKET_URL` | India testnet socket | Market stream |
| `DATABASE_URL` / `REDIS_URL` | service hostnames in compose | Persistence |
| `AGENT_WS_URL` | `ws://agent:8003` (backend) | Agent command channel |
| `FEATURE_SERVER_URL` | `http://agent:8002` (backend) | Optional feature HTTP |
| `TRADING_MODE` | `testnet` | Execution mode |
| `AGENT_START_MODE` | `MONITORING` | Agent initial mode |
| `TCP_ENABLED` | `false` in `.env.example` | Run TCP state engine on candle closes |
| `TCP_ENTRIES_REQUIRED` | `false` | Fail-closed: no order without TCP `ENTRY_APPROVED` |
| `TCP_PERSISTENCE_ENABLED` | `true` | Persist setups via Redis + `data/tcp_setup_*.json` |
| `TCP_SETUP_TTL_HOURS` | `48` | Setup expiry |
| `TCP_ENTRY_MODE` | `breakout` in `.env.example` optional | `consolidation` = in-range 15m entry; `breakout` = 5m breakout |
| `TCP_ADX_FLOOR` / `TCP_TAKE_PROFIT_R` | see `.env.example` | Trend and bracket tuning |

**Do not set** (removed): `MODEL_DIR`, `TRANSFORMER_*`, `REQUIRE_MODELS_ON_STARTUP`, fusion/forecast path toggles.

Full template: [`.env.example`](../.env.example) — keep in sync with this table when editing either file.

---

## Docker Compose

From repository root:

```bash
docker compose up -d postgres redis
docker compose up -d agent backend frontend
```

Or full stack:

```bash
docker compose up -d
```

Build images on change:

```bash
docker compose build agent backend frontend
```

Redeploy after code or env changes (recreates app containers):

```bash
docker compose build agent backend frontend
docker compose up -d --force-recreate agent backend frontend
```

Use `docker compose build --no-cache frontend` once if the dashboard bundle looks stale.

Agent image ([`agent/Dockerfile`](../agent/Dockerfile)) excludes torch/onnx; no `model_storage` mount.

### Paper TCP gate (testnet)

Set in root `.env` before bringing up the agent (do not commit `.env`):

```env
TCP_ENABLED=true
TCP_ENTRIES_REQUIRED=true
TCP_ENTRY_MODE=consolidation
ALGORITHMIC_ORDERS_ENABLED=true
DECISION_PATH=algorithmic
TRADING_MODE=testnet
POSITION_EXIT_ON_ML_REVERSAL_ENABLED=false
```

Redis must be healthy (TCP setup persistence). After deploy:

1. `GET http://localhost:8000/api/v1/health` — `trading_ready` when agent WS + Delta checks pass  
2. `docker logs jacksparrow-agent 2>&1` — look for `tcp_trend_identified`, `tcp_zone_approached`, `tcp_consolidation_detected`, `tcp_consolidation_entry_ready` (or `tcp_breakout_confirmed`), …  
3. Dashboard — TCP setup monitor on HOLD decisions  
4. After session: `python tools/commands/reconcile_risk_approvals.py logs/agent.log`

Rollback without rebuild: set `TCP_ENTRIES_REQUIRED=false` or `TCP_ENABLED=false` in `.env` and `docker compose up -d --force-recreate agent`.

---

## Services

| Service | Port (host) | Notes |
|---------|-------------|-------|
| postgres | 5432 | TimescaleDB |
| redis | 6379 | Password required |
| agent | 8002 (features), 8003 (WS) | Scoring + execution |
| backend | 8000 | REST + `/ws` |
| frontend | 3000 | Next.js |

Networks: single `jacksparrow-network` bridge.

---

## Health and trading_ready

- Backend: `GET /api/v1/health`  
- Agent container: `python -m agent.healthcheck`  
- **Algorithmic**: expect `model_serving` → `not_applicable`, `models_scored: false`  
- `trading_ready` true requires agent WS, DB, Redis, and Delta checks — **not** registered ML models  

---

## Logs and data volumes

| Mount | Purpose |
|-------|---------|
| `./logs/agent`, `./logs/backend` | Container logs |
| `./data` | Agent data dir |
| `postgres-data`, `redis-data` | DB persistence |

No `./agent/model_storage` volume.

---

## Optional Qdrant profile

Enable vector memory backend:

```bash
docker compose --profile vector-store up -d qdrant
```

Set `AGENT_VECTOR_STORE_BACKEND` and `QDRANT_URL` / `QDRANT_API_KEY` in `.env`.

---

## Production checklist

1. Rotate all placeholder secrets in `.env`  
2. Confirm `DECISION_PATH=algorithmic`  
3. Set `ALGORITHMIC_ORDERS_ENABLED` intentionally (false for observe-only)  
4. Verify Delta keys are testnet-scoped  
5. Run health endpoint and open dashboard  
6. Run pytest smoke tests ([Build guide](11-build-guide.md))  

---

## Related documentation

- [Build guide](11-build-guide.md)  
- [Backend](06-backend.md)  
- [Architecture](01-architecture.md)  