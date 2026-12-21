from __future__ import annotations

from datetime import datetime

import ccxt
import pytest

from heimdall._contracts import FetchRequest
from heimdall.errors import RequestError
from heimdall.providers.ccxt import BinanceProvider
from heimdall.schemas import OHLCV_BARS


class _Exchange:
    """Stands in for a ccxt exchange: two coins, two stablecoins, one coin unpriced."""

    def fetch_balance(self) -> dict:
        return {
            "total": {"BTC": 0.5, "ETH": 2, "USDT": 100, "USDC": 50, "XYZ": 9, "SOL": 0}
        }

    def load_markets(self) -> dict:
        return {"BTC/USDT": {}, "ETH/USD": {}}

    def fetch_tickers(self, symbols: list[str]) -> dict:
        return {"BTC/USDT": {"last": 60_000}, "ETH/USD": {"last": 3_000}}

    def fetch_ohlcv(self, symbol: str, timeframe: str, since: int | None) -> list:
        day = 86_400_000
        start = 1_704_067_200_000  # 2024-01-01
        bars = [[start + i * day, 1, 2, 0.5, 1.5, 10] for i in range(3)]
        return [b for b in bars if since is None or b[0] >= since]


def _provider(exchange: object | None = None) -> BinanceProvider:
    p = BinanceProvider(api_key="k", secret="s")
    p._exchange = exchange or _Exchange()
    return p


def test_account_prices_coins_in_usd_and_skips_unpriced() -> None:
    account = _provider().account()
    assert account.cash == 150
    assert account.equity == 150 + 0.5 * 60_000 + 2 * 3_000  # XYZ has no USD market
    assert account.currency == "USD"
    assert account.paper is False


def test_refused_key_is_a_request_error() -> None:
    class _Refuses(_Exchange):
        def fetch_balance(self) -> dict:
            raise ccxt.AuthenticationError("bad key")

    with pytest.raises(RequestError):
        _provider(_Refuses()).account()


def test_fetch_pages_ohlcv_into_bars() -> None:
    result = _provider().fetch(
        FetchRequest(resource="BTC/USDT", interval="1d", start=datetime(2024, 1, 1))
    )
    assert result.schema is OHLCV_BARS
    assert result.frame.height == 3
    assert result.frame["timestamp"][0] == datetime(2024, 1, 1)
