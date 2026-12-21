"""Crypto exchanges through CCXT: `binance`, `kraken`, `coinbase`.

Candles need no key; `account()` needs an API key pair (read-only works):

    heimdall.configure("binance", api_key="...", secret="...")
"""

from __future__ import annotations

from .provider import PROVIDERS, BinanceProvider, CoinbaseProvider, KrakenProvider

__all__ = ["BinanceProvider", "CoinbaseProvider", "KrakenProvider", "_register_lazy"]


def _register_lazy(registry: object) -> None:
    """Hook called by `heimdall._load_bundled` when the `ccxt` extra is installed."""
    from heimdall.providers._registry import ProviderRegistry

    assert isinstance(registry, ProviderRegistry)
    for cls in PROVIDERS:
        if cls.id not in registry.list():
            registry.register_lazy(cls.id, cls.from_env)
