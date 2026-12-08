# File Structure Documentation

## Overview

Directory layout and module responsibilities for **JackSparrow** (algorithmic-only runtime).

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

---

## Table of Contents

- [Complete project structure](#complete-project-structure)
- [Module responsibilities](#module-responsibilities)
- [Configuration files](#configuration-files)
- [Test organization](#test-organization)
- [Scripts and commands](#scripts-and-commands)
- [Documentation](#documentation)
- [Dependency management](#dependency-management)
- [Removed paths (historical)](#removed-paths-historical)
- [Related documentation](#related-documentation)

---

## Complete project structure

```
JackSparrow/
├── agent/                          # Agent runtime (scoring, risk, execution)
│   ├── core/
│   │   ├── intelligent_agent.py    # Main agent lifecycle
│   │   ├── mcp_orchestrator.py     # Prediction + reasoning wrapper
│   │   ├── algorithmic_decision.py # Live decision path
│   │   ├── decision_path.py        # DECISION_PATH resolution
│   │   ├── algorithmic_entry_policy.py
│   │   ├── chart_overlays.py       # UI support/resistance payloads
│   │   ├── execution.py
│   │   ├── market_frames.py        # OHLCV fetch helpers
│   │   └── config.py
│   ├── strategy/                   # Algorithmic MTF scorer
│   │   ├── contract.py             # Weights, thresholds, ATR constants
│   │   ├── mtf_score.py
│   │   ├── decision_contract.py
│   │   ├── quality.py              # decision_data_issues, normalize
│   │   ├── chart_display.py
│   │   └── ohlcv_resample.py
│   ├── events/
│   │   └── handlers/               # trading_handler, market_data_handler, …
│   ├── data/                       # market_data_service
│   ├── risk/
│   ├── memory/                     # Optional vector store
│   ├── api/                        # Agent-side HTTP if used
│   └── requirements.txt
│
├── backend/
│   ├── api/
│   │   ├── main.py
│   │   ├── routes/                 # health, trading, portfolio, market, signal, …
│   │   └── websocket/
│   ├── services/                   # agent_service, health_poller, …
│   ├── core/
│   └── requirements.txt
│
├── frontend/                       # Next.js dashboard
│
├── feature_store/                  # Structure + patterns (scorer + optional MCP)
│   ├── market_structure.py
│   ├── structure_constants.py
│   ├── pattern_features/
│   ├── feature_registry.py
│   ├── feature_pipeline.py
│   └── unified_feature_engine.py
│
├── shared/                         # Cross-service types/schemas
├── config/                         # paths.py, shared config
├── tests/                          # Integration + API tests
├── agent/tests/                    # Agent unit tests (algo suites)
├── scripts/                        # Ops, audits, tooling (no Colab ML)
├── docs/                           # Canonical docs 01–15
├── reference/                      # Deep specs (algo-only swinging spec, persistence)
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## Module responsibilities

| Area | Responsibility |
|------|----------------|
| `agent/strategy/` | Score 4h/1h/15m/5m; build algorithmic decision dict |
| `agent/strategy/tcp/` | TCP lifecycle engine (trend → zone → consolidation → breakout gate) |
| `research/swinging/tcp_*.py` | Historical TCP replay and metrics (shared FSM with live) |
| `agent/core/algorithmic_decision.py` | Candle load + orchestrator entrypoint |
| `agent/core/mcp_orchestrator.py` | Feature server lifecycle; `process_prediction_request` |
| `agent/events/handlers/trading_handler.py` | DecisionReady → entry policy → risk → execution |
| `feature_store/` | Market structure and pattern helpers consumed by scorer |
| `backend/api/routes/signal.py` | REST `/signal/latest`, edge history for UI |
| `backend/api/routes/health.py` | Health; model serving marked N/A for algorithmic path |

---

## Configuration files

| File | Purpose |
|------|---------|
| `.env` / `.env.example` | `DECISION_PATH`, `ALGORITHMIC_ORDERS_ENABLED`, Delta keys, Redis/DB |
| `docker-compose.yml` | Service images, env defaults, volumes (no model bundles) |
| `config/paths.py` | Repo-root path helpers |
| `agent/core/config.py` | Pydantic settings for agent |
| `backend/core/config.py` | Backend settings |

---

## Test organization

| Location | Focus |
|----------|--------|
| `agent/tests/test_algo_mtf_score.py` | Scoring components |
| `agent/tests/test_algorithmic_*.py` | Decision path, entry policy, orchestrator |
| `tests/` | Backend API, health, websocket smoke |

Run agent tests from repo root with the project venv; see [Build guide](11-build-guide.md).

---

## Scripts and commands

- `.cursor/commands/` — `start`, `restart`, `audit`, `error` (see project rules)  
- `scripts/` — Deployment helpers, diagnostics (ML training/export scripts **removed**)  

---

## Documentation

Canonical guides: `docs/01-architecture.md` … `docs/15-audit-report.md`  
Index: [`DOCUMENTATION.md`](../DOCUMENTATION.md)  
Cursor context: `.cursor/rules/project-docs-context.mdc`

Per [documentation organization](../.cursor/rules/documentation-organization.mdc), do not add new numbered files under `docs/`; update existing `01`–`15` in place.

---

## Dependency management

**Agent** (`agent/requirements.txt`): pandas, numpy, structlog, FastAPI clients, Delta SDK, Redis, DB drivers — **no** torch, onnxruntime, or xgboost.

**Backend** (`backend/requirements.txt`): FastAPI, SQLAlchemy, Redis, websockets.

**Frontend** (`frontend/package.json`): Next.js, React, chart libraries.

---

## Removed paths (historical)

These directories are gone in algo-only JackSparrow; do not reference them in new code:

| Path | Former role |
|------|-------------|
| `research/` | Training notebooks and experiments |
| `export/` | ONNX / bundle export |
| `agent/models/` | MCP model nodes |
| `agent/model_storage/` | Transformer / joblib bundles |
| `feature_store/transformer_btcusd/` | ML inference matrices |
| `scripts/colab/` | Colab sync |

Filename **`docs/03-ml-models.md`** is kept for link stability; content describes **algorithmic methodology**.

---

## Related documentation

- [Architecture](01-architecture.md)  
- [Algorithmic methodology](03-ml-models.md)  
- [Build guide](11-build-guide.md)  
- [Deployment](10-deployment.md)  