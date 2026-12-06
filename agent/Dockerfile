# syntax=docker/dockerfile:1.7

# Build arguments for metadata
ARG BUILD_DATE
ARG VERSION=latest
ARG COMMIT_SHA=unknown

# Stage 1: Dependencies builder
FROM python:3.11.9-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY agent/requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip && \
    pip install --user --no-warn-script-location -r /tmp/requirements.txt

# Stage 2: Runtime
FROM python:3.11.9-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/home/agent/.local/bin:${PATH}" \
    DECISION_PATH=algorithmic \
    AGENT_SYMBOL=BTCUSD \
    AGENT_INTERVAL=15m

WORKDIR /app

# Install runtime dependencies only (no build tools needed)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd -r agent && useradd -r -g agent agent && \
    mkdir -p /app /logs && \
    chown -R agent:agent /app /logs

# Copy Python dependencies from builder
COPY --from=builder --chown=agent:agent /root/.local /home/agent/.local

# Copy application code - maintain agent directory structure  
COPY --chown=agent:agent agent /app/agent

COPY --chown=agent:agent shared /app/shared

# Copy shared feature_store package used by agent (for unified feature engine)
COPY --chown=agent:agent feature_store /app/feature_store

# Add build metadata labels
LABEL org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${COMMIT_SHA}" \
      org.opencontainers.image.title="JackSparrow Agent" \
      org.opencontainers.image.description="AI Trading Agent for JackSparrow"

# Switch to non-root user
USER agent

# Agent doesn't expose HTTP port anymore - use agent-api service

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD python -m agent.healthcheck || exit 1

CMD ["python", "-m", "agent.core.intelligent_agent"]

