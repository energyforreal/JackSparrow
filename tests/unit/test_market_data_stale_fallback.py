"""Unit tests for Delta market data stale REST fallback and symbol normalization."""

import time
from unittest.mock import AsyncMock

import pytest

from agent.data.symbols import normalize_symbol_for_delta_api
from agent.data.market_data_service import MarketDataService


def test_normalize_symbol_for_delta_api_strips_p_suffix():
    assert normalize_symbol_for_delta_api("BTCUSD.P") == "BTCUSD"
    assert normalize_symbol_for_delta_api("BTCUSD") == "BTCUSD"
    assert normalize_symbol_for_delta_api("") == ""


def test_ticker_stale_true_when_no_tick_yet():
    mds = MarketDataService()
    assert mds._ticker_stale("BTCUSD") is True


def test_ticker_stale_false_when_recent_good_tick(monkeypatch):
    mds = MarketDataService()
    monkeypatch.setattr(
        "agent.data.market_data_service.settings",
        type(
            "S",
            (),
            {"market_data_stale_rest_poll_seconds": 60.0},
        )(),
        raising=False,
    )
    # Patch settings on module - cleaner: use real settings and set attribute
    from agent.core import config as config_module

    prev = config_module.settings.market_data_stale_rest_poll_seconds
    try:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            60.0,
        )
        mds._last_good_tick_monotonic["BTCUSD"] = time.monotonic()
        assert mds._ticker_stale("BTCUSD") is False
    finally:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            prev,
        )


def test_ticker_stale_true_when_old_tick(monkeypatch):
    mds = MarketDataService()
    from agent.core import config as config_module

    prev = config_module.settings.market_data_stale_rest_poll_seconds
    try:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            1.0,
        )
        mds._last_good_tick_monotonic["BTCUSD"] = time.monotonic() - 10.0
        assert mds._ticker_stale("BTCUSD") is True
    finally:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            prev,
        )


@pytest.mark.asyncio
async def test_start_market_data_stream_noop_without_force():
    mds = MarketDataService()
    mds.streaming_running = True
    mds._streaming_task = None

    await mds.start_market_data_stream(["BTCUSD"], "5m", force=False)

    assert mds.streaming_running is True


@pytest.mark.asyncio
async def test_start_market_data_stream_force_restarts_when_running(monkeypatch):
    mds = MarketDataService()
    mds.streaming_running = True
    mds._last_candle_cache["BTCUSD:5m"] = {"timestamp": "old"}
    mds._streaming_task = None
    mds._websocket_enabled = False
    mds._websocket_connected = False
    monkeypatch.setattr(mds, "_connect_websocket", AsyncMock())

    await mds.start_market_data_stream(["BTCUSD"], "5m", force=True)

    assert mds._last_candle_cache == {}
    assert mds.streaming_running is True
    assert mds._streaming_task is not None


@pytest.mark.asyncio
async def test_poll_ticker_via_rest_when_stale_triggers_check(monkeypatch):
    mds = MarketDataService()
    mds._websocket_enabled = True
    mds._websocket_connected = True
    mds._ws_ticker_subscription_ok = True
    mds._last_good_tick_monotonic["BTCUSD"] = time.monotonic() - 9999.0

    mock_check = AsyncMock()
    mds._check_and_emit_ticker_with_fluctuation = mock_check

    from agent.core import config as config_module

    prev = config_module.settings.market_data_stale_rest_poll_seconds
    try:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            15.0,
        )
        await mds._poll_ticker_via_rest_if_needed("BTCUSD")
    finally:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            prev,
        )

    mock_check.assert_awaited_once_with("BTCUSD")


@pytest.mark.asyncio
async def test_poll_ticker_skips_when_ws_trusted_and_fresh(monkeypatch):
    mds = MarketDataService()
    mds._websocket_enabled = True
    mds._websocket_connected = True
    mds._ws_ticker_subscription_ok = True
    mds._last_good_tick_monotonic["BTCUSD"] = time.monotonic()

    mock_check = AsyncMock()
    mds._check_and_emit_ticker_with_fluctuation = mock_check

    from agent.core import config as config_module

    prev = config_module.settings.market_data_stale_rest_poll_seconds
    try:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            60.0,
        )
        await mds._poll_ticker_via_rest_if_needed("BTCUSD")
    finally:
        object.__setattr__(
            config_module.settings,
            "market_data_stale_rest_poll_seconds",
            prev,
        )

    mock_check.assert_not_called()


def test_price_from_delta_wss_message_precedence():
    assert (
        MarketDataService._price_from_delta_wss_message(
            {"mark_price": 100.0, "close": 99.0, "spot_price": 98.0}
        )
        == 100.0
    )
    assert (
        MarketDataService._price_from_delta_wss_message(
            {"close": 99.0, "spot_price": 98.0}
        )
        == 99.0
    )
    assert (
        MarketDataService._price_from_delta_wss_message(
            {"spot_price": 98.0}
        )
        == 98.0
    )
    assert MarketDataService._price_from_delta_wss_message({"mark_price": 0}) == 0.0


def test_on_delta_ws_connection_lost_clears_flags():
    mds = MarketDataService()
    mds._ws_ticker_subscription_ok = True
    mds._websocket_connected = True
    mds._on_delta_ws_connection_lost("connection_closed")
    assert mds._ws_ticker_subscription_ok is False
    assert mds._websocket_connected is False


def test_turnover_usd_from_delta_message_null_usd_uses_turnover():
    message = {
        "turnover_usd": None,
        "turnover": 404512633.71,
        "turnover_symbol": "USD",
    }
    assert MarketDataService._turnover_usd_from_delta_message(message) == pytest.approx(
        404512633.71
    )


def test_float_or_zero_handles_none_and_strings():
    assert MarketDataService._float_or_zero(None) == 0.0
    assert MarketDataService._float_or_zero("50744.4") == pytest.approx(50744.4)
    assert MarketDataService._float_or_zero("") == 0.0


@pytest.mark.asyncio
async def test_handle_websocket_ticker_null_turnover_usd(monkeypatch):
    mds = MarketDataService()
    processed = []

    async def capture(symbol, ticker_data):
        processed.append((symbol, ticker_data))

    monkeypatch.setattr(mds, "_process_ticker_update", capture)
    monkeypatch.setattr(
        mds,
        "_check_and_emit_ticker_with_fluctuation_from_data",
        AsyncMock(),
    )

    await mds._handle_websocket_ticker(
        {
            "symbol": "BTCUSD",
            "close": "50656.6",
            "mark_price": "50726.65",
            "volume": 8387.084,
            "quotes": {"best_bid": "50656.6", "best_ask": "50744.4"},
            "open": 46689.0,
            "high": 50744.4,
            "low": 46188.0,
            "oi": "2294.4630",
            "turnover_usd": None,
            "turnover": 100.5,
            "turnover_symbol": "USD",
            "spot_price": "50679.8",
        }
    )

    assert len(processed) == 1
    assert processed[0][0] == "BTCUSD"
    assert processed[0][1]["turnover_usd"] == pytest.approx(100.5)
