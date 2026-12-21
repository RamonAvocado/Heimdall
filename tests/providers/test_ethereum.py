from __future__ import annotations

import httpx
import pytest
import respx

from heimdall.errors import ConfigError, UpstreamError
from heimdall.providers.ethereum import EthereumProvider
from heimdall.providers.ethereum.provider import TOKENS

RPC = "https://rpc.test"
ADDRESS = "0x" + "ab" * 20


class _Kraken:
    def load_markets(self) -> dict:
        return {"ETH/USD": {}, "BTC/USD": {}}

    def fetch_tickers(self, symbols: list[str]) -> dict:
        return {"ETH/USD": {"last": 3_000}, "BTC/USD": {"last": 60_000}}


def _provider() -> EthereumProvider:
    p = EthereumProvider(address=ADDRESS, rpc_url=RPC)
    p._prices_on = _Kraken()
    return p


def _hex(qty: float, decimals: int) -> str:
    return hex(int(qty * 10**decimals))


@respx.mock
def test_account_sums_eth_tokens_and_stablecoins() -> None:
    # 1 ETH, 100 USDT, 50 USDC, 0 DAI, 0.5 WETH, 0.1 WBTC
    amounts = [
        _hex(1, 18),
        _hex(100, 6),
        _hex(50, 6),
        "0x",
        _hex(0.5, 18),
        _hex(0.1, 8),
    ]
    route = respx.post(RPC).mock(
        return_value=httpx.Response(
            200,
            json=[
                {"jsonrpc": "2.0", "id": i, "result": a} for i, a in enumerate(amounts)
            ],
        )
    )
    account = _provider().account()
    batch = route.calls.last.request.read()
    assert ADDRESS[2:] in batch.decode() and len(TOKENS) == 5
    assert account.cash == 150
    assert account.equity == pytest.approx(150 + 1.5 * 3_000 + 0.1 * 60_000)
    assert (account.currency, account.paper) == ("USD", False)


@respx.mock
def test_rpc_error_is_upstream_error() -> None:
    respx.post(RPC).mock(
        return_value=httpx.Response(
            200, json=[{"jsonrpc": "2.0", "id": 0, "error": {"code": -1}}]
        )
    )
    with pytest.raises(UpstreamError):
        _provider().account()


def test_rejects_a_bad_address() -> None:
    with pytest.raises(ConfigError):
        EthereumProvider(address="0x123")
