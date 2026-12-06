"""
Market data service.

Fetches market data from Delta Exchange API or agent service.
"""

from typing import Optional, Dict, Any, List
import httpx
import asyncio
import time
import structlog

from backend.core.config import settings
from backend.core.redis import get_cache, set_cache
from backend.services.agent_service import agent_service

logger = structlog.get_logger()


class MarketService:
    """Service for fetching market data."""
    
    def __init__(self):
        """Initialize market service."""
        self.base_url = settings.delta_exchange_base_url
        # Optimized cache TTLs based on data freshness requirements
        self.cache_ttl_ticker = 2  # Ticker: 1-2 seconds (very fresh)
        self.cache_ttl_candles = {  # Candles: based on interval
            "1m": 5,
            "3m": 5,
            "5m": 5,
            "15m": 10,
            "30m": 15,
            "1h": 30,
            "2h": 60,
            "4h": 120,
            "1d": 300
        }
        self.cache_ttl_orderbook = 1  # Orderbook: 1 second (very fresh)

    @staticmethod
    def _unwrap_market_data_response(
        agent_response: Optional[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Normalize agent WS/Redis payloads to a candle market_data dict.

        Outbound WebSocket responses are already unwrapped to ``data``.
        Redis responses keep the ``{success, data}`` envelope.
        """
        if not isinstance(agent_response, dict):
            return None
        if isinstance(agent_response.get("candles"), list):
            return agent_response
        if agent_response.get("success") is False:
            return None
        nested = agent_response.get("data")
        if isinstance(nested, dict) and isinstance(nested.get("candles"), list):
            return nested
        return None
    
    async def get_market_data(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 100,
        include_structure: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Get OHLCV candles from the agent shared candle pipeline only.

        Does not open a second Delta history fetch from the backend. The agent
        serves memory cache / candle store / the same loader scoring uses.
        When ``include_structure`` is true, the agent also returns support,
        resistance, and pattern markers for the chart.
        """
        
        # Check cache first
        cache_key = f"market_data:{symbol}:{interval}:{limit}"
        if include_structure:
            cache_key = f"{cache_key}:structure"
        cached = await get_cache(cache_key)
        if cached and cached.get("candles"):
            if not include_structure or cached.get("support_zones") is not None:
                return cached
        
        try:
            agent_response = await agent_service._send_command(
                "get_market_data",
                parameters={
                    "symbol": symbol,
                    "interval": interval,
                    "limit": limit,
                    "include_structure": include_structure,
                },
                timeout=45 if include_structure else 30,
            )
            
            market_data = self._unwrap_market_data_response(agent_response)
            if market_data and market_data.get("candles"):
                ttl = self.cache_ttl_candles.get(interval, 15)
                await set_cache(cache_key, market_data, ttl=ttl)
                return market_data
            logger.warning(
                "market_service_get_market_data_empty",
                symbol=symbol,
                interval=interval,
                limit=limit,
                response_keys=sorted(agent_response.keys())
                if isinstance(agent_response, dict)
                else None,
                error=(agent_response or {}).get("error")
                if isinstance(agent_response, dict)
                else None,
            )
        except Exception as e:
            logger.error(
                "market_service_get_market_data_failed",
                symbol=symbol,
                interval=interval,
                limit=limit,
                error=str(e),
                exc_info=True
            )

        return None
    
    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get current ticker information."""
        
        # Check cache first
        cache_key = f"ticker:{symbol}"
        cached = await get_cache(cache_key)
        if cached:
            return cached
        
        # Try to get from agent service
        agent_available = False
        try:
            agent_response = await agent_service._send_command(
                "get_ticker",
                parameters={"symbol": symbol},
                timeout=5
            )
            
            if agent_response and agent_response.get("success"):
                ticker = agent_response.get("data")
                if ticker:
                    # Cache with optimized TTL for ticker
                    await set_cache(cache_key, ticker, ttl=self.cache_ttl_ticker)
                    return ticker
                agent_available = True
        except Exception as e:
            logger.warning(
                "market_service_get_ticker_agent_failed",
                symbol=symbol,
                error=str(e),
                message="Agent unavailable, falling back to Delta Exchange API"
            )
        
        # Fallback: fetch directly from Delta Exchange API
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                url = f"{self.base_url}/v2/tickers/{symbol}"
                response = await client.get(url)
                
                if response.status_code == 200:
                    data = response.json()
                    result = data.get("result", {})
                    
                    # Format ticker data to match agent response format
                    ticker = {
                        "symbol": symbol,
                        "price": float(result.get("close", 0)),
                        "open": float(result.get("open", 0)),
                        "high": float(result.get("high", 0)),
                        "low": float(result.get("low", 0)),
                        "volume": float(result.get("volume", 0)),
                        "change_24h": float(result.get("change_24h", 0)),
                        "timestamp": result.get("timestamp") or result.get("close_time")
                    }
                    
                    # Cache the result
                    await set_cache(cache_key, ticker, ttl=self.cache_ttl_ticker)
                    
                    logger.info(
                        "market_service_get_ticker_fallback_success",
                        symbol=symbol,
                        source="delta_exchange_api",
                        agent_available=agent_available
                    )
                    
                    return ticker
                else:
                    logger.error(
                        "market_service_get_ticker_delta_api_error",
                        symbol=symbol,
                        status_code=response.status_code,
                        response_text=response.text[:200]
                    )
        except Exception as e:
            logger.error(
                "market_service_get_ticker_fallback_failed",
                symbol=symbol,
                error=str(e),
                exc_info=True
            )
        
        return None
    
    async def get_orderbook(
        self,
        symbol: str,
        depth: int = 20
    ) -> Optional[Dict[str, Any]]:
        """Get order book."""
        
        # Check cache first
        cache_key = f"orderbook:{symbol}:{depth}"
        cached = await get_cache(cache_key)
        if cached:
            return cached
        
        # Try to get from agent service
        try:
            agent_response = await agent_service._send_command(
                "get_orderbook",
                parameters={
                    "symbol": symbol,
                    "depth": depth
                },
                timeout=5
            )
            
            if agent_response and agent_response.get("success"):
                orderbook = agent_response.get("data")
                if orderbook:
                    # Cache with optimized TTL for orderbook
                    await set_cache(cache_key, orderbook, ttl=self.cache_ttl_orderbook)
                    return orderbook
        except Exception as e:
            logger.error(
                "market_service_get_orderbook_failed",
                symbol=symbol,
                depth=depth,
                error=str(e),
                exc_info=True
            )
        
        return None

    async def get_mark_price(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get mark price for perpetual symbol."""
        ticker = await self.get_ticker(symbol)
        if not ticker:
            return None
        return {
            "symbol": symbol,
            "mark_price": float(ticker.get("price", 0)),
            "timestamp": ticker.get("timestamp")
        }

    async def get_funding_history(self, symbol: str, hours: int = 72) -> List[Dict[str, Any]]:
        """Fetch historical funding rate candles from Delta Exchange REST API."""
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                end_ts = int(time.time())
                start_ts = int(end_ts - hours * 3600)
                url = f"{self.base_url}/v2/history/candles"
                params = {
                    "symbol": f"FUNDING:{symbol}",
                    "resolution": "1h",
                    "start": start_ts,
                    "end": end_ts,
                    "limit": 1000,
                }
                response = await client.get(url, params=params)
                if response.status_code != 200:
                    logger.error(
                        "market_service_funding_history_error",
                        symbol=symbol,
                        status_code=response.status_code,
                        response_text=response.text[:300],
                    )
                    return []

                data = response.json()
                if not data.get("success") or not data.get("result"):
                    return []

                rates = []
                for row in data.get("result", []):
                    rates.append({
                        "time": row.get("time"),
                        "funding_rate": row.get("close"),
                    })
                return rates

        except Exception as e:
            logger.error(
                "market_service_funding_history_failed",
                symbol=symbol,
                error=str(e),
                exc_info=True,
            )
            return []


# Global market service instance
market_service = MarketService()

