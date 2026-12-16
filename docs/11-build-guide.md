# Build Guide

## Overview

Step-by-step setup for local development and CI-style verification of **algorithmic-only** JackSparrow. No model bundles or Colab export steps.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Clone and environment](#clone-and-environment)
- [Database and Redis](#database-and-redis)
- [Python environments](#python-environments)
- [Frontend](#frontend)
- [Start services](#start-services)
- [Verify installation](#verify-installation)
- [Run tests](#run-tests)
- [Troubleshooting](#troubleshooting)
- [Related documentation](#related-documentation)

---

## Prerequisites

- Python 3.11+  
- Node.js 20+ and npm/pnpm (match `frontend/package.json`)  
- PostgreSQL (Timescale optional) and Redis — or use Docker for infra only  
- Git  

Optional: Docker Desktop for full compose stack.

---

## Clone and environment

```bash
git clone https://github.com/energyforreal/JackSparrow.git
cd JackSparrow
cp .env.example .env
```

Edit `.env`: Delta testnet keys, Postgres/Redis passwords, `JWT_SECRET_KEY`, `API_KEY`.

Required for live scoring:

- `DECISION_PATH=algorithmic`  
- `ALGORITHMIC_ORDERS_ENABLED=false` until you intentionally enable testnet orders  

Do **not** create `agent/.env` or `backend/.env` — root `.env` + `.env.example` only.

---

## Database and Redis

**Docker (infra only):**

```bash
docker compose up -d postgres redis
```

**Local Postgres**: create database `trading_agent`, user from `.env`. Backend runs `create_all` on startup unless `AUTO_CREATE_DB_SCHEMA=false`.

Ensure `DATABASE_URL` and `REDIS_URL` match your hosts (localhost when not using compose networking).

---

## Python environments

From repo root:

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -r backend/requirements.txt
pip install -r agent/requirements.txt
```

Set `PYTHONPATH` to repo root (compose sets this for containers).

---

## Frontend

```bash
cd frontend
npm install
npm run build   # optional CI check
cd ..
```

`frontend` loads env from repo root via project convention.

---

## Start services

**Option A — project command** (if configured): `start` from `.cursor/commands/`

**Option B — manual** (three terminals, repo root, venv active):

```bash
# Terminal 1 — agent
python -m agent.core.intelligent_agent

# Terminal 2 — backend
cd backend && uvicorn api.main:app --host 0.0.0.0 --port 8000

# Terminal 3 — frontend
cd frontend && npm run dev
```

**Option C — Docker Compose**: see [Deployment](10-deployment.md)

---

## Verify installation

1. `curl http://localhost:8000/api/v1/health` — `status` healthy or degraded with clear subcomponents  
2. Open `http://localhost:3000` — dashboard loads  
3. Agent logs show `algorithmic` decision path on prediction requests  
4. Health UI: no requirement for model nodes  

---

## Run tests

From repo root with venv active:

```bash
pytest tests/unit/test_algo_mtf_score.py -q
pytest tests/unit/test_algorithmic_decision.py -q
pytest tests/unit/test_trading_handler_algorithmic_gates.py -q
pytest tests/unit/test_tcp_*.py tests/unit/test_algorithmic_entry_policy_tcp.py -q
pytest tests/unit/backend/test_health_score.py -q
```

Frontend (TCP UI):

```bash
cd frontend && npm test -- --testPathPattern=algorithmicVerdict
```

Broader suite:

```bash
pytest tests/ agent/tests/ -q --ignore=agent/tests/e2e 2>/dev/null || pytest tests/ -q
```

CI typically runs agent + backend unit tests without GPU or model artifacts.

---

## Troubleshooting

| Symptom | Check |
|---------|--------|
| Agent cannot connect DB | `DATABASE_URL`, postgres running |
| Backend WS to agent fails | Agent on port 8003, `AGENT_WS_URL` |
| HOLD only, stale data issues | Delta candle API, clock sync |
| Orders never fire | `ALGORITHMIC_ORDERS_ENABLED`, risk approval, entry policy rejects |
| Health low for “models” | Expect N/A in algo mode; verify agent WS instead |

See [Debugging](13-debugging.md).

---

## Related documentation

- [Deployment](10-deployment.md)  
- [File structure](08-file-structure.md)  
- [Algorithmic methodology](03-algorithmic-methodology.md)  