"""Crypto exchanges through CCXT: candles, and the account's balance.

One small subclass per exchange; CCXT maps each call onto the exchange's own API.
They read only (`account`), so a read-only key is enough. Placing orders
(`submit`, `cancel`, `orders`) is a later step.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import UTC
from typing import Annotated, Any

import ccxt
import polars as pl

from heimdall._contracts import FetchRequest, FetchResult
from heimdall._time import utcnow
from heimdall.broker import Account
from heimdall.errors import RequestError, UpstreamError
from heimdall.providers._base import (
    Capabilities,
    Provider,
    ProviderMetadata,
    require_interval,
)
from heimdall.schemas import OHLCV_BARS

_INTERVALS = ("1m", "5m", "15m", "1h", "1d", "1w", "1M")
# heimdall's names for the intervals CCXT calls otherwise.
_ALIASES = {"1wk": "1w", "1mo": "1M"}
# ponytail: stablecoins count as exactly 1 USD; price them like any coin if a depeg
# ever matters.
_USD = frozenset({"USD", "USDT", "USDC", "DAI", "FDUSD"})
_QUOTES = ("USDT", "USD", "USDC")


def usd_prices(
    exchange: Any, coins: list[str], call: Any = lambda fn, *a: fn(*a)
) -> dict[str, float]:
    """Each coin's last price on `exchange`, against the first USD quote it lists.
    Wallets (`heimdall.providers.ethereum`) share it, on a keyless exchange."""
    markets = call(exchange.load_markets)
    symbols: dict[str, str] = {}
    for coin in coins:
        for quote in _QUOTES:
            if f"{coin}/{quote}" in markets:
                symbols[coin] = f"{coin}/{quote}"
                break
    if not symbols:
        return {}
    tickers = call(exchange.fetch_tickers, list(symbols.values()))
    out: dict[str, float] = {}
    for coin, symbol in symbols.items():
        last = (tickers.get(symbol) or {}).get("last")
        if last:
            out[coin] = float(last)
    return out


class _CcxtProvider(Provider):
    """A CCXT exchange: OHLCV bars for a market (`BTC/USDT`), and `account()`."""

    capabilities = Capabilities(
        data_kinds=(OHLCV_BARS.name,),
        intervals=(*_INTERVALS, *_ALIASES),
        supports_date_range=True,
        requires_auth=False,
        rate_limit_per_min=600,
    )

    @property
    @abstractmethod
    def exchange_id(self) -> str:
        """CCXT's id for the exchange (`binance`)."""

    def __init__(
        self,
        *,
        api_key: Annotated[str, "API key. A read-only key is enough."] = "",
        secret: Annotated[str, "API secret."] = "",
        sandbox: Annotated[
            bool, "The keys are the exchange's testnet's: no real money."
        ] = False,
        timeout: Annotated[float, "HTTP timeout in seconds."] = 30.0,
    ) -> None:
        self.paper = bool(sandbox)
        self._exchange = getattr(ccxt, self.exchange_id)(
            {
                "apiKey": api_key,
                "secret": secret,
                "timeout": int(float(timeout) * 1000),
                "enableRateLimit": True,
            }
        )
        if self.paper:
            self._exchange.set_sandbox_mode(True)

    def _fetch(self, request: FetchRequest) -> FetchResult:
        symbol = request.resource
        interval = require_interval(request, self.capabilities, default="1d")
        timeframe = _ALIASES.get(interval, interval)
        since = (
            int(request.start.replace(tzinfo=UTC).timestamp() * 1000)
            if request.start
            else None
        )
        end = (
            int(request.end.replace(tzinfo=UTC).timestamp() * 1000)
            if request.end
            else None
        )

        rows: list[list[float]] = []
        while True:
            page = self._call(self._exchange.fetch_ohlcv, symbol, timeframe, since)
            page = [r for r in page if end is None or r[0] <= end]
            if not page or (rows and page[-1][0] <= rows[-1][0]):
                break
            rows += [r for r in page if not rows or r[0] > rows[-1][0]]
            if since is None:
                break  # no start: the exchange's latest page is the answer
            since = int(rows[-1][0]) + 1

        if not rows:
            raise RequestError(f"{self.id} has no bars for {symbol!r} in the range")

        frame = pl.DataFrame(
            rows,
            schema=["t", "open", "high", "low", "close", "volume"],
            orient="row",
        ).select(
            pl.from_epoch("t", time_unit="ms").alias("timestamp"),
            pl.lit(symbol).alias("symbol"),
            *(
                pl.col(c).cast(pl.Float64)
                for c in ("open", "high", "low", "close", "volume")
            ),
        )
        OHLCV_BARS.validate(frame)
        return FetchResult(
            frame=frame,
            schema=OHLCV_BARS,
            provider_id=self.id,
            request=request,
            retrieved_at=utcnow(),
            metadata={"symbol": symbol, "interval": interval, "rows": frame.height},
        )

    # ------------------------------------------------------------------ #
    #  Broker (read-only for now): `heimdall.broker.Account`
    # ------------------------------------------------------------------ #

    def account(self) -> Account:
        """Every coin held, priced in USD. `cash` is the stablecoins."""
        totals = self._call(self._exchange.fetch_balance).get("total") or {}
        held = {c: float(q) for c, q in totals.items() if q and float(q) > 0}
        cash = sum(q for c, q in held.items() if c in _USD)
        coins = [c for c in held if c not in _USD]
        prices = self._prices(coins) if coins else {}
        equity = cash
        for coin in coins:
            price = prices.get(coin)
            if price is None:
                self._log.warning("no USD market, left out", coin=coin)
                continue
            equity += held[coin] * price
        return Account(cash=cash, equity=equity, currency="USD", paper=self.paper)

    def _prices(self, coins: list[str]) -> dict[str, float]:
        return usd_prices(self._exchange, coins, self._call)

    def _call(self, fn: Any, *args: Any) -> Any:
        try:
            return fn(*args)
        except ccxt.AuthenticationError as exc:
            raise RequestError(f"{self.id} refused the key: {exc}") from exc
        except ccxt.BadSymbol as exc:
            raise RequestError(f"{self.id}: {exc}") from exc
        except ccxt.BaseError as exc:
            raise UpstreamError(f"{self.id} request failed: {exc}") from exc


class BinanceProvider(_CcxtProvider):
    """Binance spot: candles and the account's balance."""

    metadata = ProviderMetadata(name="binance", description="Binance spot via CCXT.")
    exchange_id = "binance"


class KrakenProvider(_CcxtProvider):
    """Kraken spot: candles and the account's balance."""

    metadata = ProviderMetadata(name="kraken", description="Kraken spot via CCXT.")
    exchange_id = "kraken"


class CoinbaseProvider(_CcxtProvider):
    """Coinbase Advanced Trade: candles and the account's balance."""

    metadata = ProviderMetadata(
        name="coinbase", description="Coinbase Advanced Trade via CCXT."
    )
    exchange_id = "coinbase"


PROVIDERS = (BinanceProvider, KrakenProvider, CoinbaseProvider)
