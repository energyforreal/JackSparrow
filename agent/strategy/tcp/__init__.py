"""Trend-Continuation Pullback (TCP) strategy engine."""

from agent.strategy.tcp.contract import TCP_SPEC_VERSION, TcpDirection, TcpState
from agent.strategy.tcp.engine import TcpAdvanceResult, TcpStateEngine

__all__ = [
    "TCP_SPEC_VERSION",
    "TcpDirection",
    "TcpState",
    "TcpAdvanceResult",
    "TcpStateEngine",
]