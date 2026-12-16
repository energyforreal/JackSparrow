# MCP Layer Documentation

## Overview

The Model Context Protocol (MCP) layer standardizes how the JackSparrow **agent** coordinates feature services, reasoning metadata, and prediction requests. In the **algorithmic-only** runtime, MCP orchestration always routes predictions through [`evaluate_algorithmic_prediction`](../agent/core/algorithmic_decision.py); the **MCP Model Protocol** (registry, ONNX nodes) is removed.

**Repository**: [https://github.com/energyforreal/JackSparrow](https://github.com/energyforreal/JackSparrow)

---

## Table of Contents

- [What is MCP?](#what-is-mcp)
- [MCP architecture (algo-only)](#mcp-architecture-algo-only)
- [MCP Feature Protocol](#mcp-feature-protocol)
- [MCP Model Protocol (historical)](#mcp-model-protocol-historical)
- [MCP Reasoning Protocol](#mcp-reasoning-protocol)
- [Orchestration flow](#orchestration-flow)
- [Integration points](#integration-points)
- [Error handling](#error-handling)
- [Related documentation](#related-documentation)

---

## What is MCP?

MCP provides:

- A single entrypoint for **prediction requests** (`process_prediction_request`)  
- Optional **feature HTTP** for diagnostics and future tooling  
- **Reasoning chains** attached to `DecisionReadyEvent` for audit and UI  
- Lifecycle management (feature server process, optional vector store)

---

## MCP architecture (algo-only)

```
Presentation (backend/frontend)
        │
        ▼
MCPOrchestrator (agent/core/mcp_orchestrator.py)
   ├── Feature server :8002 (optional warm-up; not required to score)
   ├── Vector store (memory or Qdrant profile)
   └── process_prediction_request → algorithmic_decision only
```

`DECISION_PATH=algorithmic` is enforced; legacy `TRANSFORMER_DECISION_PATH` values are not alternate live paths.

---

## MCP Feature Protocol

**Location**: agent feature server (port `FEATURE_SERVER_PORT`, default 8002)

- Serves registered features from [`feature_store/feature_registry.py`](../feature_store/feature_registry.py)  
- Backend may call via `FEATURE_SERVER_URL`; **algorithmic scoring** builds frames inside `agent/strategy/` and does not depend on this HTTP call on the hot path  
- Compose wires `FEATURE_SERVER_URL=http://agent:8002` for backend containers

---

## MCP Model Protocol (historical)

Previously:

- `agent/models/` nodes (`TransformerModelNode`, fusion)  
- `MODEL_DIR` bundles under `agent/model_storage/`  
- Discovery health checks and `/models/status` API  

**Current state**: Removed. Health reports `model_serving: not_applicable` when decision path is algorithmic. Do not configure `MODEL_DIR` or `REQUIRE_MODELS_ON_STARTUP`.

---

## MCP Reasoning Protocol

The orchestrator constructs a structured chain:

- Inputs: symbol, timestamp, algorithmic score breakdown  
- Steps: score summary, conclusion aligned with `PolicyVerdict`  
- Output: serialized on `DecisionReadyEvent.reasoning_chain` with `market_context.decision_path=algorithmic`

See [Logic and reasoning](05-logic-reasoning.md).

---

## Orchestration flow

1. `ModelPredictionRequestEvent` received (from market handler or admin command)  
2. Orchestrator selects algorithmic path via [`decision_path.py`](../agent/core/decision_path.py)  
3. `evaluate_algorithmic_prediction` loads OHLCV and calls `score_frames`  
4. Result mapped to `policy_verdict`; event published  
5. Backend subscriber fans out WebSocket updates to the dashboard  

No model batching, ONNX session pools, or fusion weights.

---

## Integration points

| Consumer | Usage |
|----------|--------|
| `intelligent_agent.py` | Starts orchestrator, registers handlers |
| `trading_handler.py` | Consumes `DecisionReadyEvent` |
| `backend/services/agent_event_subscriber.py` | Forwards agent events to WS clients |
| `frontend` | Displays reasoning + algo score panels |

---

## Error handling

- Scoring exceptions → HOLD + `error_code` on orchestrator result  
- Feature server start failure may log warning; algo path can still run if candles load  
- Vector store optional; defaults to in-memory backend  

---

## Related documentation

- [Architecture](01-architecture.md)  
- [Algorithmic methodology](03-algorithmic-methodology.md)  
- [Features](04-features.md)  
- [Backend](06-backend.md)  