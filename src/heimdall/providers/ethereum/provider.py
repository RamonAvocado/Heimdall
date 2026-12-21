"""`ethereum`: what an address holds on Ethereum mainnet, priced in USD.

Reads ETH and a fixed list of major tokens through a public JSON-RPC node, in one
batch, and prices them on a keyless exchange through CCXT. It never signs anything.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

import ccxt
import httpx

from heimdall._contracts import FetchRequest, FetchResult
from heimdall.broker import Account
from heimdall.errors import ConfigError, RequestError, UpstreamError
from heimdall.providers._base import Capabilities, Provider, ProviderMetadata
from heimdall.providers.ccxt.provider import _USD, usd_prices

_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
# ERC-20 `balanceOf(address)`.
_BALANCE_OF = "0x70a08231"
# ponytail: a fixed token list on mainnet; an indexer (Alchemy, Covalent) when
# long-tail tokens or L2s matter.
#: contract -> (symbol it is priced as, decimals). Wrapped coins price as the coin.
TOKENS: dict[str, tuple[str, int]] = {
    "0xdAC17F958D2ee523a2206206994597C13D831ec7": ("USDT", 6),
    "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48": ("USDC", 6),
    "0x6B175474E89094C44Da98b954EedeAC495271d0F": ("DAI", 18),
    "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2": ("ETH", 18),  # WETH
    "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599": ("BTC", 8),  # WBTC
}


class EthereumProvider(Provider):
    """An Ethereum address's ETH and major tokens, as an `Account` in USD."""

    metadata = ProviderMetadata(
        name="ethereum", description="An Ethereum address, read-only."
    )
    capabilities = Capabilities(data_kinds=(), supports_date_range=False)

    def __init__(
        self,
        *,
        address: Annotated[str, "The wallet's public address (0x...)."],
        rpc_url: Annotated[str, "Ethereum JSON-RPC endpoint."] = (
            "https://ethereum-rpc.publicnode.com"
        ),
        timeout: Annotated[float, "HTTP timeout in seconds."] = 30.0,
    ) -> None:
        if not _ADDRESS.match(address or ""):
            raise ConfigError(f"not an Ethereum address: {address!r}")
        self.address = address
        self._rpc_url = rpc_url
        self._timeout = float(timeout)
        self._prices_on = ccxt.kraken({"enableRateLimit": True})

    def _fetch(self, request: FetchRequest) -> FetchResult:
        raise RequestError("ethereum only reports an account's balance")

    def account(self) -> Account:
        """ETH plus the tokens in `TOKENS`, in USD. `cash` is the stablecoins."""
        held: dict[str, float] = {}
        for coin, qty in self._balances():
            held[coin] = held.get(coin, 0.0) + qty
        held = {c: q for c, q in held.items() if q > 0}
        cash = sum(q for c, q in held.items() if c in _USD)
        coins = [c for c in held if c not in _USD]
        try:
            prices = usd_prices(self._prices_on, coins) if coins else {}
        except ccxt.BaseError as exc:
            raise UpstreamError(f"ethereum: pricing failed: {exc}") from exc
        equity = cash + sum(held[c] * prices[c] for c in coins if c in prices)
        return Account(cash=cash, equity=equity, currency="USD", paper=False)

    def _balances(self) -> list[tuple[str, float]]:
        padded = self.address[2:].lower().rjust(64, "0")
        calls: list[dict[str, Any]] = [
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "eth_getBalance",
                "params": [self.address, "latest"],
            }
        ]
        for i, contract in enumerate(TOKENS, start=1):
            calls.append(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": "eth_call",
                    "params": [
                        {"to": contract, "data": _BALANCE_OF + padded},
                        "latest",
                    ],
                }
            )
        try:
            response = httpx.post(self._rpc_url, json=calls, timeout=self._timeout)
            response.raise_for_status()
            replies = {r["id"]: r for r in response.json()}
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise UpstreamError(f"ethereum RPC failed: {exc}") from exc

        def amount(i: int, decimals: int) -> float:
            reply = replies.get(i) or {}
            if "error" in reply:
                raise UpstreamError(f"ethereum RPC failed: {reply['error']}")
            raw = reply.get("result") or "0x0"
            return int(raw, 16) / 10**decimals if raw != "0x" else 0.0

        out = [("ETH", amount(0, 18))]
        for i, (symbol, decimals) in enumerate(TOKENS.values(), start=1):
            out.append((symbol, amount(i, decimals)))
        return out
