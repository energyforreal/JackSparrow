"""
Testnet portfolio service — maps Delta exchange snapshots to API response shapes.

Portfolio balances and open positions are sourced from the agent's exchange gateway
(Delta India testnet private APIs), not from INITIAL_BALANCE + local DB ledger math.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.core.redis import get_cache, set_cache
from backend.services.agent_service import agent_service
from backend.services.fx_rate_service import get_usdinr_rate
from backend.services.time_service import time_service

logger = structlog.get_logger()

_CACHE_KEY = "portfolio:testnet:summary"
_CACHE_TTL_SECONDS = 5
_CONNECTIVITY_CACHE_KEY = "testnet:exchange:connected"
_AGENT_CLIENT_ORDER_PREFIX = "js_"


class TestnetExchangeUnavailableError(Exception):
    """Delta testnet private API is unreachable; trading must halt."""

    def __init__(
        self,
        message: str = "Delta testnet connection is down",
        *,
        agent_error: Optional[str] = None,
        delta_client_ip: Optional[str] = None,
    ):
        self.message = message
        self.agent_error = agent_error
        self.delta_client_ip = delta_client_ip
        super().__init__(message)


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_result_list(payload: Any) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    result = payload.get("result")
    if isinstance(result, list):
        return [r for r in result if isinstance(r, dict)]
    if isinstance(result, dict):
        return [result]
    return []


def _wallet_totals_usd(wallet_payload: Any) -> Dict[str, float]:
    """Sum USD/USDT wallet rows; prefer Delta-native INR fields when present."""
    rows = _extract_result_list(wallet_payload)
    balance_usd = 0.0
    available_usd = 0.0
    balance_inr = 0.0
    available_inr = 0.0
    net_equity = 0.0
    if isinstance(wallet_payload, dict):
        meta = wallet_payload.get("meta")
        if isinstance(meta, dict):
            net_equity = _coerce_float(meta.get("net_equity"))

    for row in rows:
        sym = str(row.get("asset_symbol") or row.get("symbol") or "").upper()
        if sym not in ("USD", "USDT", "USDC"):
            continue
        balance_usd += _coerce_float(row.get("balance") or row.get("total_balance"))
        available_usd += _coerce_float(
            row.get("available_balance") or row.get("available") or row.get("balance")
        )
        balance_inr += _coerce_float(row.get("balance_inr"))
        available_inr += _coerce_float(row.get("available_balance_inr"))

    if net_equity > 0 and balance_usd <= 0:
        balance_usd = net_equity
        available_usd = net_equity

    return {
        "balance_usd": balance_usd,
        "available_usd": available_usd,
        "balance_inr": balance_inr,
        "available_inr": available_inr,
        "net_equity_usd": net_equity,
    }


def _parse_exchange_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _map_margined_position(row: Dict[str, Any], cv: float) -> Dict[str, Any]:
    symbol = str(row.get("product_symbol") or row.get("symbol") or "UNKNOWN")
    signed_size = _coerce_float(row.get("size"))
    lots = abs(int(signed_size)) if signed_size else 0
    side = "LONG" if signed_size >= 0 else "SHORT"
    entry_price = _coerce_float(row.get("entry_price"))
    mark_price = _coerce_float(row.get("mark_price") or row.get("index_price") or entry_price)
    margin_usd = _coerce_float(row.get("margin"))
    unrealized = _coerce_float(row.get("unrealized_pnl") or row.get("unrealized_funding_pnl"))
    exchange_id = row.get("id") or row.get("position_id")
    position_id = f"ex_{exchange_id}" if exchange_id is not None else f"ex_{symbol}_{lots}"
    opened_at = (
        _parse_exchange_timestamp(row.get("created_at"))
        or _parse_exchange_timestamp(row.get("updated_at"))
        or datetime.now(timezone.utc)
    )

    return {
        "position_id": str(position_id),
        "exchange_position_id": str(exchange_id) if exchange_id is not None else None,
        "product_id": row.get("product_id"),
        "symbol": symbol,
        "side": side,
        "quantity": lots,
        "lots": lots,
        "entry_price": entry_price,
        "mark_price": mark_price,
        "current_price": mark_price,
        "liquidation_price": _coerce_float(row.get("liquidation_price")) or None,
        "liquidation_price_usd": _coerce_float(row.get("liquidation_price")) or None,
        "unrealized_pnl": unrealized,
        "leverage": int(_coerce_float(row.get("leverage"), 0)) or None,
        "notional_usd": entry_price * lots * cv if lots and entry_price else None,
        "margin_used_position_usd": margin_usd,
        "status": "OPEN",
        "opened_at": opened_at,
        "stop_loss": None,
        "take_profit": None,
    }


def _parse_order_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _order_row_is_agent(order: Dict[str, Any]) -> bool:
    cid = str(
        order.get("client_order_id")
        or order.get("client_order_id_str")
        or ""
    )
    if cid.startswith(_AGENT_CLIENT_ORDER_PREFIX):
        return True
    meta = order.get("meta_data") or order.get("metadata")
    if isinstance(meta, dict):
        inner = str(meta.get("client_order_id") or "")
        if inner.startswith(_AGENT_CLIENT_ORDER_PREFIX):
            return True
    return False


def _collect_agent_order_ids(order_history_payload: Any) -> set[str]:
    """Order ids from history rows attributed to the agent (``js_`` client_order_id)."""
    ids: set[str] = set()
    for row in _extract_result_list(order_history_payload):
        if not _order_row_is_agent(row):
            continue
        oid = row.get("id") or row.get("order_id")
        if oid is not None:
            ids.add(str(oid))
    return ids


def _parse_fill_timestamp(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        if isinstance(value, (int, float)):
            ts = float(value)
            if ts > 1e12:
                ts /= 1_000_000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        raw = str(value).strip()
        if raw.isdigit():
            ts = float(raw)
            if ts > 1e12:
                ts /= 1_000_000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc)


def _map_delta_fill_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """Map Delta GET /v2/fills row to ClosedTradeResponse-compatible dict."""
    fill_id = row.get("id")
    order_id = row.get("order_id")
    symbol = str(row.get("product_symbol") or row.get("symbol") or "BTCUSD")
    side_raw = str(row.get("side") or "buy").upper()
    side = "BUY" if side_raw.startswith("B") else "SELL"
    quantity = _coerce_float(row.get("size"))
    fill_price = _coerce_float(row.get("price"))
    executed_at = _parse_fill_timestamp(row.get("created_at"))
    raw_commission = row.get("commission")
    commission_usd: Optional[float]
    if raw_commission is None or raw_commission == "":
        commission_usd = None
    else:
        commission_usd = float(raw_commission)
    meta = row.get("meta_data") if isinstance(row.get("meta_data"), dict) else {}
    order_type = meta.get("order_type") if meta else None

    trade_id = f"fill_{fill_id}" if fill_id is not None else f"fill_{symbol}_{int(executed_at.timestamp())}"

    return {
        "trade_id": trade_id,
        "position_id": "",
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "entry_price": 0.0,
        "exit_price": fill_price,
        "price": fill_price,
        "fill_price": fill_price,
        "pnl": 0.0,
        "pnl_usd": 0.0,
        "status": "FILLED",
        "entry_time": None,
        "exit_time": executed_at,
        "duration_seconds": 0,
        "executed_at": executed_at,
        "exchange_order_id": str(order_id) if order_id is not None else None,
        "fill_id": str(fill_id) if fill_id is not None else None,
        "role": str(row.get("role") or "") or None,
        "commission_usd": commission_usd,
        "fill_type": str(row.get("fill_type") or "") or None,
        "order_type": str(order_type) if order_type else None,
        "data_source": "exchange_fill",
        "record_kind": "fill",
    }


def _map_order_history_row(row: Dict[str, Any], usdinr: Decimal) -> Dict[str, Any]:
    from backend.services.portfolio_service import PortfolioService

    order_id = row.get("id") or row.get("order_id")
    symbol = str(row.get("product_symbol") or row.get("symbol") or "BTCUSD")
    side_raw = str(row.get("side") or "buy").upper()
    side = "BUY" if side_raw.startswith("B") else "SELL"
    size = _coerce_float(row.get("size") or row.get("filled_size") or row.get("unfilled_size"))
    price = _coerce_float(
        row.get("average_fill_price")
        or row.get("avg_fill_price")
        or row.get("limit_price")
        or row.get("price")
    )
    entry_time = (
        _parse_order_timestamp(row.get("created_at"))
        or _parse_order_timestamp(row.get("updated_at"))
        or datetime.now(timezone.utc)
    )
    exit_time = (
        _parse_order_timestamp(row.get("updated_at"))
        or _parse_order_timestamp(row.get("created_at"))
        or entry_time
    )
    duration_seconds = PortfolioService._compute_duration_seconds(entry_time, exit_time)

    pnl_usd = _coerce_float(row.get("realized_pnl") or row.get("pnl"))
    return {
        "trade_id": f"order_{order_id}" if order_id is not None else f"order_{symbol}_{int(exit_time.timestamp())}",
        "position_id": str(order_id) if order_id is not None else "",
        "exchange_order_id": str(order_id) if order_id is not None else None,
        "symbol": symbol,
        "side": side,
        "quantity": size,
        "entry_price": price,
        "exit_price": price,
        "pnl": float(Decimal(str(pnl_usd)) * usdinr),
        "pnl_usd": pnl_usd,
        "status": "CLOSED",
        "entry_time": entry_time,
        "exit_time": exit_time,
        "duration_seconds": duration_seconds,
        "executed_at": exit_time,
    }


class TestnetPortfolioService:
    """Build portfolio API payloads from Delta testnet exchange snapshots."""

    def __init__(self) -> None:
        self._contract_value_btc = float(getattr(settings, "contract_value_btc", 0.001))
        self._last_unavailable_log_at: float = 0.0

    @staticmethod
    def _extract_delta_client_ip(agent_error: Optional[str]) -> Optional[str]:
        if not agent_error:
            return None
        match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", agent_error)
        return match.group(0) if match else None

    def _build_unavailable_message(
        self, agent_error: Optional[str] = None
    ) -> tuple[str, Optional[str]]:
        """Human-readable unavailable message and detected Delta client IP."""
        client_ip = self._extract_delta_client_ip(agent_error)
        if client_ip:
            return (
                "Delta testnet rejected API access for egress IP "
                f"{client_ip}. Add this IP to your India testnet API key "
                "allowed list (or disable IP restriction). Docker uses your "
                "machine's public IP, not a LAN address.",
                client_ip,
            )
        if agent_error:
            return (agent_error, None)
        return ("Delta testnet connection is down", None)

    def _log_exchange_unavailable(self, agent_error: Optional[str] = None) -> None:
        """Rate-limit repeated unavailable logs when private Delta API is down."""
        import time

        now = time.time()
        if (now - self._last_unavailable_log_at) < 120.0:
            return
        self._last_unavailable_log_at = now
        message, client_ip = self._build_unavailable_message(agent_error)
        extra: Dict[str, Any] = {"detail": message}
        if client_ip:
            extra["delta_client_ip"] = client_ip
            extra["hint"] = (
                "Whitelist delta_client_ip on the same testnet API key loaded in root .env"
            )
        if agent_error:
            extra["agent_error"] = agent_error
        logger.error(
            "testnet_exchange_unavailable",
            message="Delta testnet snapshot unavailable; trading halted",
            **extra,
        )

    async def fetch_exchange_snapshot(
        self, symbol: Optional[str] = None
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        symbol = symbol or str(getattr(settings, "trading_symbol", "BTCUSD") or "BTCUSD")
        snapshot, agent_error = await agent_service.get_exchange_portfolio_result(
            symbol=symbol
        )
        if not snapshot or not isinstance(snapshot, dict):
            await set_cache(
                _CONNECTIVITY_CACHE_KEY,
                {"connected": False, "error": agent_error},
                ttl=10,
            )
            return None, agent_error
        if snapshot.get("success") is False:
            err = str(snapshot.get("error") or agent_error or "Exchange snapshot failed")
            await set_cache(_CONNECTIVITY_CACHE_KEY, {"connected": False, "error": err}, ttl=10)
            return None, err
        await set_cache(_CONNECTIVITY_CACHE_KEY, {"connected": True}, ttl=10)
        return snapshot, None

    async def is_exchange_available(self, symbol: Optional[str] = None) -> bool:
        cached = await get_cache(_CONNECTIVITY_CACHE_KEY)
        if isinstance(cached, dict) and cached.get("connected") is True:
            return True
        snapshot, _ = await self.fetch_exchange_snapshot(symbol=symbol)
        return snapshot is not None

    def build_summary_from_snapshot(
        self,
        snapshot: Dict[str, Any],
        *,
        sync_status: str = "live",
    ) -> Dict[str, Any]:
        cv = self._contract_value_btc
        margined_rows = _extract_result_list(snapshot.get("margined_positions"))
        open_rows = [r for r in margined_rows if abs(_coerce_float(r.get("size"))) > 0]

        positions_list = [_map_margined_position(r, cv) for r in open_rows]
        total_unrealized_usd = sum(_coerce_float(p.get("unrealized_pnl")) for p in positions_list)
        margin_used_usd = sum(
            _coerce_float(p.get("margin_used_position_usd")) for p in positions_list
        )

        wallet = _wallet_totals_usd(snapshot.get("wallet_balances"))
        balance_usd = wallet["balance_usd"]
        available_usd = wallet["available_usd"]

        # Fallback: if balance field was missing/zero, reconstruct from available + margin.
        # Also applies when there are no positions (margin_used = 0) but available_usd > 0.
        if balance_usd <= 0 and (margin_used_usd > 0 or available_usd > 0):
            balance_usd = available_usd + margin_used_usd + total_unrealized_usd
        if available_usd <= 0 and balance_usd > 0:
            available_usd = max(0.0, balance_usd - margin_used_usd)

        # total_value_usd mirrors Delta's "Account Value" = wallet balance + unrealized PnL.
        # Without open positions total_unrealized_usd is 0, so this equals the wallet balance.
        return {
            "total_value_usd": balance_usd + total_unrealized_usd,
            "available_usd": available_usd,
            "margin_used_usd": margin_used_usd,
            "total_unrealized_usd": total_unrealized_usd,
            "balance_inr_exchange": wallet.get("balance_inr") or 0.0,
            "available_inr_exchange": wallet.get("available_inr") or 0.0,
            "positions_list": positions_list,
            "sync_status": sync_status,
            "order_history": snapshot.get("order_history"),
        }

    async def _finalize_summary_inr(self, partial: Dict[str, Any]) -> Dict[str, Any]:
        fallback_rate = Decimal(str(await get_usdinr_rate()))
        total_usd = Decimal(str(partial.get("total_value_usd", 0)))
        available_usd = Decimal(str(partial.get("available_usd", 0)))
        margin_usd = Decimal(str(partial.get("margin_used_usd", 0)))
        unrealized_usd = Decimal(str(partial.get("total_unrealized_usd", 0)))
        # wallet balance in USD = account value minus unrealized
        wallet_balance_usd = total_usd - unrealized_usd

        balance_inr_ex = Decimal(str(partial.get("balance_inr_exchange") or 0))
        available_inr_ex = Decimal(str(partial.get("available_inr_exchange") or 0))

        # Prefer Delta's own INR conversion (matches Delta testnet UI); fall back to app FX rate.
        if balance_inr_ex > 0 and wallet_balance_usd > 0:
            usdinr_rate = balance_inr_ex / wallet_balance_usd
            total_inr = balance_inr_ex + (unrealized_usd * usdinr_rate)
            available_inr = available_inr_ex if available_inr_ex > 0 else (available_usd * usdinr_rate)
        else:
            usdinr_rate = fallback_rate
            total_inr = total_usd * usdinr_rate
            available_inr = available_usd * usdinr_rate

        margin_inr = margin_usd * usdinr_rate
        unrealized_inr = unrealized_usd * usdinr_rate

        positions_list = partial.get("positions_list") or []
        for pos in positions_list:
            u = Decimal(str(pos.get("unrealized_pnl") or 0))
            pos["unrealized_pnl"] = float(u * usdinr_rate)
            pos["unrealized_pnl_usd"] = float(u)
            pos["unrealized_pnl_inr"] = float(u * usdinr_rate)
            ep = Decimal(str(pos.get("entry_price") or 0))
            mp = Decimal(str(pos.get("mark_price") or ep))
            pos["entry_price_usd"] = float(ep)
            pos["current_price_usd"] = float(mp)
            pos["entry_price"] = float(ep * usdinr_rate)
            pos["current_price"] = float(mp * usdinr_rate)
            pos["mark_price"] = float(mp * usdinr_rate)

        synced_at = time_service.get_time_info()["server_time"]
        return {
            "total_value": float(total_inr),
            # USD equivalent of total_value for direct comparison with Delta testnet display.
            "total_value_usd": float(total_usd),
            "wallet_balance_usd": float(wallet_balance_usd),
            "available_balance": float(available_inr),
            "margin_used": float(margin_inr),
            "usd_inr_rate": float(usdinr_rate),
            "open_positions": len(positions_list),
            "total_unrealized_pnl": float(unrealized_inr),
            "total_unrealized_pnl_usd": float(unrealized_usd),
            "total_realized_pnl": 0.0,
            "positions": positions_list,
            "data_source": "delta_testnet",
            "sync_status": partial.get("sync_status", "live"),
            "exchange_synced_at": synced_at,
            "contract_value_btc": self._contract_value_btc,
            "timestamp": synced_at,
        }

    async def _attach_agent_realized_pnl(self, summary: Dict[str, Any]) -> Dict[str, Any]:
        """Sum closed round-trip PnL from the agent ledger (testnet Recent Trades source)."""
        try:
            from backend.services.agent_trade_ledger_service import get_agent_closed_trades

            rows = await get_agent_closed_trades(limit=500)
            realized_inr = sum(float(r.get("pnl") or 0) for r in rows)
            realized_usd = sum(float(r.get("pnl_usd") or 0) for r in rows)
            summary["total_realized_pnl"] = realized_inr
            summary["total_realized_pnl_usd"] = realized_usd
        except Exception as exc:
            logger.debug("testnet_realized_pnl_attach_skipped", error=str(exc))
        return summary

    async def get_portfolio_summary(self, db: AsyncSession) -> Optional[Dict[str, Any]]:
        _ = db  # testnet portfolio is exchange-only; no local DB ledger
        cached = await get_cache(_CACHE_KEY)
        if cached and isinstance(cached, dict) and cached.get("sync_status") == "live":
            return cached

        snapshot, agent_error = await self.fetch_exchange_snapshot()
        if not snapshot:
            self._log_exchange_unavailable(agent_error)
            message, client_ip = self._build_unavailable_message(agent_error)
            raise TestnetExchangeUnavailableError(
                message,
                agent_error=agent_error,
                delta_client_ip=client_ip,
            )

        try:
            partial = self.build_summary_from_snapshot(snapshot, sync_status="live")
            summary = await self._finalize_summary_inr(partial)
            summary = await self._attach_agent_realized_pnl(summary)
            await set_cache(_CACHE_KEY, summary, ttl=_CACHE_TTL_SECONDS)
            return summary
        except TestnetExchangeUnavailableError:
            raise
        except Exception as exc:
            logger.error(
                "testnet_portfolio_build_failed",
                error=str(exc),
                exc_info=True,
            )
            raise TestnetExchangeUnavailableError(
                "Delta testnet connection is down (portfolio mapping failed)"
            ) from exc

    async def list_open_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        snapshot, agent_error = await self.fetch_exchange_snapshot(symbol=symbol)
        if not snapshot:
            message, client_ip = self._build_unavailable_message(agent_error)
            raise TestnetExchangeUnavailableError(
                message,
                agent_error=agent_error,
                delta_client_ip=client_ip,
            )
        partial = self.build_summary_from_snapshot(snapshot, sync_status="live")
        positions = partial.get("positions_list") or []
        if symbol:
            sym = symbol.upper()
            positions = [p for p in positions if str(p.get("symbol", "")).upper() == sym]
        return positions

    async def get_recent_fills_from_exchange(
        self,
        *,
        symbol: Optional[str] = None,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> List[Dict[str, Any]]:
        """Agent-attributed fills from Delta GET /v2/fills (testnet)."""
        rows, _ = await self.get_recent_fills_from_exchange_with_meta(
            symbol=symbol, limit=limit, db=db
        )
        return rows

    async def get_recent_fills_from_exchange_with_meta(
        self,
        *,
        symbol: Optional[str] = None,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> tuple[List[Dict[str, Any]], str]:
        """Returns (fill rows, fills_attribution) where attribution is agent_only or all_fills."""
        _ = db
        symbol = symbol or str(getattr(settings, "trading_symbol", "BTCUSD") or "BTCUSD")
        fills_snapshot = await agent_service.get_exchange_fills(symbol=symbol, limit=limit)
        if not fills_snapshot:
            raise TestnetExchangeUnavailableError()

        if fills_snapshot.get("success") is False:
            raise TestnetExchangeUnavailableError(
                str(fills_snapshot.get("error") or "Delta fills unavailable")
            )

        fills_body = fills_snapshot.get("fills") or {}
        order_history = fills_snapshot.get("order_history") or {}
        agent_order_ids = _collect_agent_order_ids(order_history)
        fills_attribution = "agent_only" if agent_order_ids else "all_fills"

        rows = _extract_result_list(fills_body)
        mapped: List[Dict[str, Any]] = []
        for row in rows:
            order_id = row.get("order_id")
            # When attribution is available, only show agent-attributed fills.
            # When unavailable (no js_ orders in recent history), show all fills.
            if agent_order_ids and order_id is not None and str(order_id) not in agent_order_ids:
                continue
            mapped.append(_map_delta_fill_row(row))

        mapped.sort(
            key=lambda r: r.get("executed_at") or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        return mapped[:limit], fills_attribution

    async def get_recent_closed_trades_from_exchange(
        self,
        *,
        symbol: Optional[str] = None,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> List[Dict[str, Any]]:
        """Deprecated: use get_recent_fills_from_exchange for fill-level history."""
        return await self.get_recent_fills_from_exchange(
            symbol=symbol,
            limit=limit,
            db=db,
        )


testnet_portfolio_service = TestnetPortfolioService()
