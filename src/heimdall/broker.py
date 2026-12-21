"""Brokers: providers that place orders as well as read data.

A provider is a broker when it also implements `Broker`. The host sizes the
orders; a broker only sends them on and reports what filled:

    broker.submit(Order("AAPL", qty=3))            # buy 3 at the next open
    broker.orders([order_id])[0].filled_qty        # 3 once it filled

One class per broker API (Alpaca, later CCXT, IBKR), each mapping these four
calls onto it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

__all__ = ["Account", "Broker", "Order", "OrderState"]


@dataclass(frozen=True)
class Order:
    symbol: str
    #: Signed: positive buys, negative sells.
    qty: float
    #: "market" fills at the next price; "stop" once the price crosses `stop_price`.
    type: Literal["market", "stop"] = "market"
    stop_price: float | None = None
    #: "opg": at the next open (what Mimird's own book assumes); "day"; "gtc".
    time_in_force: Literal["opg", "day", "gtc"] = "opg"


@dataclass(frozen=True)
class OrderState:
    id: str
    #: "open" until it ends in "filled", "cancelled" or "rejected".
    status: Literal["open", "filled", "cancelled", "rejected"]
    #: Signed like `Order.qty`; may be part of the order when it was cancelled.
    filled_qty: float
    filled_price: float | None
    fee: float = 0.0


@dataclass(frozen=True)
class Account:
    cash: float
    equity: float
    currency: str
    #: Orders go to the broker's paper account, with no real money.
    paper: bool


@runtime_checkable
class Broker(Protocol):
    def account(self) -> Account: ...
    def submit(self, order: Order) -> str:
        """Send `order`; returns the broker's id for it."""
        ...

    def cancel(self, order_id: str) -> None: ...
    def orders(self, ids: list[str]) -> list[OrderState]: ...
