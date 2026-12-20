"""Load TcpParams for replay from optional frozen research configs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_from_settings, tcp_params_merge


def frozen_params_block(path: Path) -> dict[str, Any]:
    """Read the ``params`` object from a frozen_config JSON artifact."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data.get("params"), dict):
        return dict(data["params"])
    raise ValueError(f"no params block in {path}")


def tcp_params_for_replay(frozen_config: Path | None = None) -> TcpParams:
    """Settings-backed params with optional frozen_config overrides."""
    base = tcp_params_from_settings()
    if frozen_config is None:
        return base
    return tcp_params_merge(base, frozen_params_block(frozen_config))