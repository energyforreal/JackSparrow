"""Timestamped state machine for one trend-consolidation setup.

A setup may move only along the research sequence, or into ``INVALIDATED``
or ``EXPIRED`` before a trade is open. It cannot jump from a confirmed
range to a qualified entry.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
import structlog

logger = structlog.get_logger(__name__)

NO_SETUP = "NO_SETUP"
TREND_CONFIRMED = "TREND_CONFIRMED"
CONSOLIDATION_FORMING = "CONSOLIDATION_FORMING"
CONSOLIDATION_CONFIRMED = "CONSOLIDATION_CONFIRMED"
BREAKOUT_PENDING = "BREAKOUT_PENDING"
BREAKOUT_CONFIRMED = "BREAKOUT_CONFIRMED"
RETEST_PENDING = "RETEST_PENDING"
RETEST_CONFIRMED = "RETEST_CONFIRMED"
ENTRY_QUALIFIED = "ENTRY_QUALIFIED"
TRADE_OPEN = "TRADE_OPEN"
TRADE_CLOSED = "TRADE_CLOSED"
INVALIDATED = "INVALIDATED"
EXPIRED = "EXPIRED"

SETUP_STATES = (
    NO_SETUP,
    TREND_CONFIRMED,
    CONSOLIDATION_FORMING,
    CONSOLIDATION_CONFIRMED,
    BREAKOUT_PENDING,
    BREAKOUT_CONFIRMED,
    RETEST_PENDING,
    RETEST_CONFIRMED,
    ENTRY_QUALIFIED,
    TRADE_OPEN,
    TRADE_CLOSED,
    INVALIDATED,
    EXPIRED,
)

_FORWARD: dict[str, frozenset[str]] = {
    NO_SETUP: frozenset({TREND_CONFIRMED}),
    TREND_CONFIRMED: frozenset({CONSOLIDATION_FORMING}),
    CONSOLIDATION_FORMING: frozenset({CONSOLIDATION_CONFIRMED}),
    CONSOLIDATION_CONFIRMED: frozenset({BREAKOUT_PENDING}),
    BREAKOUT_PENDING: frozenset({BREAKOUT_CONFIRMED}),
    BREAKOUT_CONFIRMED: frozenset({RETEST_PENDING}),
    RETEST_PENDING: frozenset({RETEST_CONFIRMED}),
    RETEST_CONFIRMED: frozenset({ENTRY_QUALIFIED}),
    ENTRY_QUALIFIED: frozenset({TRADE_OPEN}),
    TRADE_OPEN: frozenset({TRADE_CLOSED}),
    TRADE_CLOSED: frozenset({NO_SETUP}),
    INVALIDATED: frozenset({NO_SETUP}),
    EXPIRED: frozenset({NO_SETUP}),
}

_OPENABLE = frozenset(
    {
        TREND_CONFIRMED,
        CONSOLIDATION_FORMING,
        CONSOLIDATION_CONFIRMED,
        BREAKOUT_PENDING,
        BREAKOUT_CONFIRMED,
        RETEST_PENDING,
        RETEST_CONFIRMED,
        ENTRY_QUALIFIED,
    }
)


class TransitionError(ValueError):
    """Raised when a setup tries to skip or reverse the sequence."""


@dataclass
class Transition:
    """One logged change of setup state.

    Attributes:
        timestamp: ISO time of the closed bar that caused the change.
        from_state: State before the change.
        to_state: State after the change.
        reason: Stable reason code.
    """

    timestamp: str
    from_state: str
    to_state: str
    reason: str


def _stamp(timestamp: object) -> str:
    stamp = pd.Timestamp(timestamp)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    return stamp.isoformat()


@dataclass
class SetupMachine:
    """One setup identity and its ordered transitions.

    Attributes:
        setup_id: Unique id. A new setup must not reuse an id.
        state: Current state.
        direction: ``long``, ``short``, or ``neutral``.
        transitions: Timestamped log. The machine appends every accepted move.
    """

    setup_id: str
    state: str = NO_SETUP
    direction: str = "neutral"
    transitions: list[Transition] = field(default_factory=list)

    def move(self, to_state: str, timestamp: object, reason: str) -> None:
        """Move to ``to_state`` when the research sequence allows it.

        Args:
            to_state: Destination state.
            timestamp: Closed-bar time of the decision.
            reason: Why the transition happened.

        Raises:
            TransitionError: If the destination is not allowed from here.
        """
        if to_state not in SETUP_STATES:
            raise TransitionError(f"unknown state: {to_state}")
        allowed = set(_FORWARD[self.state])
        if self.state in _OPENABLE and to_state in (INVALIDATED, EXPIRED):
            allowed.add(to_state)
        if to_state not in allowed:
            raise TransitionError(f"cannot move {self.state} to {to_state}")
        prior = self.state
        self.transitions.append(
            Transition(
                timestamp=_stamp(timestamp),
                from_state=prior,
                to_state=to_state,
                reason=str(reason),
            )
        )
        self.state = to_state
        logger.info(
            "tcbr_transition",
            setup_id=self.setup_id,
            from_state=prior,
            to_state=to_state,
            reason=str(reason),
            timestamp=self.transitions[-1].timestamp,
        )


def new_setup(timestamp: object, direction: str) -> SetupMachine:
    """Create a setup id and leave it in ``NO_SETUP``.

    Args:
        timestamp: Trend confirmation time. It is part of the id.
        direction: ``long`` or ``short``.

    Returns:
        A machine that has not yet confirmed the trend.
    """
    stamp = pd.Timestamp(timestamp)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    token = stamp.strftime("%Y%m%dT%H%M%S%fZ")
    side = "long" if direction == "long" else "short"
    return SetupMachine(setup_id=f"tcbr-{side}-{token}", direction=side)
