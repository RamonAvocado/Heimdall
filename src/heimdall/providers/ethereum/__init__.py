"""An Ethereum address (a MetaMask wallet), read-only: `ethereum`.

Needs only the public address; nothing can be signed or sent with it:

    heimdall.configure("ethereum", address="0x...")
"""

from __future__ import annotations

from .provider import EthereumProvider

__all__ = ["EthereumProvider", "_register_lazy"]


def _register_lazy(registry: object) -> None:
    """Hook called by `heimdall._load_bundled` when the `ethereum` extra is in."""
    from heimdall.providers._registry import ProviderRegistry

    assert isinstance(registry, ProviderRegistry)
    if EthereumProvider.id not in registry.list():
        registry.register_lazy(EthereumProvider.id, EthereumProvider.from_env)
