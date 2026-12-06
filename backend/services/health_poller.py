"""
Health Poller Service.

Periodically polls agent health for internal use. Health and agent-state broadcasts
are consolidated in the unified WebSocket manager (single schema, single publisher).
"""

import asyncio
from typing import Optional
import structlog

logger = structlog.get_logger()


class HealthPoller:
    """Service that periodically polls agent health (no direct broadcast).

    Unified WebSocket manager is the single publisher for health and agent state
    via _health_sync_loop and _agent_state_sync_loop using check_overall_health
    and agent_service.get_current_state(). This poller can be used for metrics
    or triggering other logic without duplicating broadcast payloads.
    """

    def __init__(self, poll_interval: int = 30):
        """Initialize health poller.

        Args:
            poll_interval: Polling interval in seconds (default: 30)
        """
        self.poll_interval = poll_interval
        self.running = False
        self._poll_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        """Start the health polling loop (no broadcast)."""
        if self.running:
            logger.warning("health_poller_already_running", message="Health poller is already running")
            return
        self.running = True
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info(
            "health_poller_started",
            service="backend",
            poll_interval=self.poll_interval,
            message="Periodic health polling started (broadcasts via unified manager only)",
        )

    async def stop(self) -> None:
        """Stop the health polling loop."""
        if not self.running:
            return
        self.running = False
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        logger.info("health_poller_stopped", service="backend")

    async def _poll_loop(self) -> None:
        """Main polling loop (no broadcast; unified manager owns health/agent_state).

        Intentionally does **not** call ``agent_service.get_agent_status()`` — that
        duplicates ``_agent_state_sync_loop`` / health sync and drove WS churn.
        Model serving was removed; this loop only keeps the task alive for future hooks.
        """
        while self.running:
            await asyncio.sleep(self.poll_interval)


# Global health poller instance
health_poller = HealthPoller()