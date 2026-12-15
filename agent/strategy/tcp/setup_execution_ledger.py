"""Track TCP setups that already received a fill (one entry per setup_id)."""

from __future__ import annotations

from typing import Set

_LEDGER: dict[str, Set[str]] = {}


def _key(symbol: str) -> str:
    return str(symbol or "").strip().upper()


def is_setup_executed(symbol: str, setup_id: str) -> bool:
    """Return True when this setup_id already filled for symbol."""
    if not setup_id:
        return False
    return setup_id in _LEDGER.get(_key(symbol), set())


def mark_setup_executed(symbol: str, setup_id: str) -> None:
    """Record successful entry for setup_id."""
    if not setup_id:
        return
    sym = _key(symbol)
    _LEDGER.setdefault(sym, set()).add(str(setup_id))


def clear_setup_ledger(symbol: str | None = None) -> None:
    """Test helper: drop ledger entries."""
    if symbol is None:
        _LEDGER.clear()
        return
    _LEDGER.pop(_key(symbol), None)


class ExecutedSetupRegistry:
    """Backtest registry mirroring live one-entry-per-setup semantics."""

    def __init__(self) -> None:
        self._ids: set[str] = set()

    def seen(self, setup_id: str) -> bool:
        return bool(setup_id) and setup_id in self._ids

    def record(self, setup_id: str) -> None:
        if setup_id:
            self._ids.add(setup_id)