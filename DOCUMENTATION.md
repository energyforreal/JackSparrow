# JackSparrow Documentation

> **Algorithmic trading agent for Delta Exchange India Testnet**

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

All maintained project documentation lives under **`docs/01-architecture.md` through `docs/15-audit-report.md`**. Use this file as the index only.

---

## Documentation index (canonical)

| # | Document | Topics |
|---|----------|--------|
| 01 | [Architecture](docs/01-architecture.md) | System design, tiers, communication, startup |
| 02 | [MCP layer](docs/02-mcp-layer.md) | Feature protocol, orchestration (algo-only; no model registry) |
| 03 | [Algorithmic methodology](docs/03-algorithmic-methodology.md) | MTF score, `DECISION_PATH`, `agent/strategy`, env vars |
| 04 | [Features](docs/04-features.md) | Product capabilities, signal triggers, chart overlays |
| 05 | [Logic & reasoning](docs/05-logic-reasoning.md) | Algorithmic decision path, risk gates, self-awareness |
| 06 | [Backend](docs/06-backend.md) | FastAPI, REST, WebSocket, `/signal/*` |
| 07 | [Frontend](docs/07-frontend.md) | Next.js, `useTradingData`, WebSocket UI |
| 08 | [File structure](docs/08-file-structure.md) | Repository layout (`agent/strategy`, slim `feature_store`) |
| 09 | [UI/UX](docs/09-ui-ux.md) | Dashboard design, accessibility |
| 10 | [Deployment](docs/10-deployment.md) | Env, Docker, DB, health (no model bundles) |
| 11 | [Build guide](docs/11-build-guide.md) | Setup, algo pytest, commands |
| 12 | [Logging](docs/12-logging.md) | Structured logging, audit journal |
| 13 | [Debugging](docs/13-debugging.md) | Diagnostics, signal recovery CLI |
| 14 | [Project rules](docs/14-project-rules.md) | Standards and contribution |
| 15 | [Audit report](docs/15-audit-report.md) | Audit workflow; algo-only migration notes |

---

## Suggested reading order

1. [Architecture](docs/01-architecture.md) — big picture  
2. [Algorithmic methodology](docs/03-algorithmic-methodology.md) + [Logic & reasoning](docs/05-logic-reasoning.md) — signals and decisions  
3. [MCP layer](docs/02-mcp-layer.md) — feature server and orchestrator  
4. [Deployment](docs/10-deployment.md) + [Build guide](docs/11-build-guide.md) — run the stack  
5. [Backend](docs/06-backend.md) / [Frontend](docs/07-frontend.md) — integration details  

---

## Quick commands

| Goal | Where to look |
|------|----------------|
| Start / validate stack | [Build guide – Project commands](docs/11-build-guide.md#project-commands), [Deployment – Validation](docs/10-deployment.md#validation-and-monitoring-commands) |
| Docker runtime ports & paths | [Deployment – Docker runtime topology](docs/10-deployment.md#docker-runtime-topology-reference) |
| `DECISION_PATH` / algo env | [Algorithmic methodology](docs/03-algorithmic-methodology.md#decision-path), [Deployment – Agent env](docs/10-deployment.md#agent-environment-variables), `.env.example` |
| TCP gate (paper testnet) | [Logic & reasoning – TCP](docs/05-logic-reasoning.md#tcp-trend-continuation-pullback-gate), [Deployment – Paper TCP](docs/10-deployment.md#paper-tcp-gate-testnet) |
| Delta WebSocket (testnet) | [Deployment – Agent env](docs/10-deployment.md#agent-environment-variables), `.env.example` |
| Entry lot sizing | [Logic & reasoning – Entry lot sizing](docs/05-logic-reasoning.md#entry-lot-sizing-portfolio-fraction) |
| WebSocket message shape | [Backend – WebSocket](docs/06-backend.md#websocket-protocol), [Frontend – WebSocket](docs/07-frontend.md#websocket-integration) |
| Latest signal REST hydrate | [Backend – GET `/api/v1/signal/latest`](docs/06-backend.md#get-apiv1signallatest) |
| No trades / stale UI signal | [Debugging – No trades](docs/13-debugging.md#no-trades-executed) |
| Algo unit tests | [Algorithmic methodology – Tests](docs/03-algorithmic-methodology.md#tests) |
| Troubleshooting | [Debugging](docs/13-debugging.md), [Deployment – Troubleshooting](docs/10-deployment.md#troubleshooting) |

---

## Reference specifications (`reference/`)

| Document | Topics |
|----------|--------|
| [price-action-pattern-intelligence.md](reference/price-action-pattern-intelligence.md) | TCP doctrine: patterns, S/R, trend continuation |
| [tcp-pattern-strategy.md](reference/tcp-pattern-strategy.md) | TCP module map (v2.1 overview) |
| [tcp-v2.1-strategy-integrity.md](reference/tcp-v2.1-strategy-integrity.md) | Prior TCP spec |
| [tcp-v2.2-strategy-integrity.md](reference/tcp-v2.2-strategy-integrity.md) | Current TCP acceptance and funnel |

---

## Contributing

When you change behavior, update the **numbered** doc that owns that topic. Do not add new standalone markdown under `docs/` except the `01`–`15` set (see [Project rules](docs/14-project-rules.md)).

**Last updated**: 2026-12-07 — TCP gate documentation, dashboard monitor, and Docker paper-deploy notes.