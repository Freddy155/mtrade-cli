"""Order book and time & sales parsing."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .phoenix_wire import next_field, parse_symbol_fields
from .quotes import quote_key
from .util import parse_float, parse_int


@dataclass
class OrderBookLevel:
    bid_price: float | None = None
    bid_qty: float | None = None
    ask_price: float | None = None
    ask_qty: float | None = None


@dataclass
class OrderBook:
    exchange: str
    symbol: str
    levels: list[OrderBookLevel] = field(default_factory=list)


@dataclass
class TradeTick:
    exchange: str
    symbol: str
    price: float | None = None
    volume: float | None = None
    time: str | None = None
    side: str | None = None
    seq_id: int | None = None
    change: float | None = None
    pct_change: float | None = None


def parse_depth_frame(payload: bytes) -> tuple[str, str, list[OrderBookLevel]]:
    exchange, symbol, _ = parse_symbol_fields(payload)
    if not exchange or not symbol:
        return "", "", []

    side = -1
    level_idx = -1
    levels: dict[int, OrderBookLevel] = {}

    pos = 0
    while pos < len(payload):
        tag, value, pos = next_field(payload, pos)
        if tag == 227:
            side = parse_int(value, -1)
        elif tag == 228:
            level_idx = parse_int(value, -1)
            if level_idx < 0:
                continue
            levels.setdefault(level_idx, OrderBookLevel())
        elif tag == 224 and level_idx >= 0:
            level = levels.setdefault(level_idx, OrderBookLevel())
            price = parse_float(value)
            if side == 0:
                level.bid_price = price
            elif side == 1:
                level.ask_price = price
        elif tag in (225, 28323) and level_idx >= 0:
            level = levels.setdefault(level_idx, OrderBookLevel())
            qty = parse_float(value)
            if qty is None or qty <= 0:
                if side == 0:
                    level.bid_qty = None
                    level.bid_price = None
                elif side == 1:
                    level.ask_qty = None
                    level.ask_price = None
            elif side == 0:
                level.bid_qty = qty
            elif side == 1:
                level.ask_qty = qty

    ordered = [levels[i] for i in sorted(levels) if _level_has_data(levels[i])]
    return exchange, symbol, ordered


def parse_trade_frame(payload: bytes) -> tuple[str, str, TradeTick | None]:
    exchange, symbol, fields = parse_symbol_fields(payload)
    if not exchange or not symbol:
        return "", "", None
    side_raw = fields.get(67)
    side = "B" if side_raw == "1" else ("S" if side_raw else None)
    return (
        exchange,
        symbol,
        TradeTick(
            exchange=exchange,
            symbol=symbol,
            price=parse_float(fields.get(55)),
            volume=parse_float(fields.get(56)) or parse_float(fields.get(28325)),
            time=fields.get(53),
            side=side,
            seq_id=parse_int(fields.get(54), default=-1) if fields.get(54) else None,
            change=parse_float(fields.get(34)),
            pct_change=parse_float(fields.get(35)),
        ),
    )


def _level_has_data(level: OrderBookLevel) -> bool:
    return any(
        v is not None and v > 0
        for v in (level.bid_price, level.bid_qty, level.ask_price, level.ask_qty)
    )


class TradeBuffer:
    def __init__(self, maxlen: int = 80) -> None:
        self._maxlen = maxlen
        self._trades: dict[str, deque[TradeTick]] = {}

    def add(self, tick: TradeTick) -> None:
        key = quote_key(tick.exchange, tick.symbol)
        if key not in self._trades:
            self._trades[key] = deque(maxlen=self._maxlen)
        if tick.price is None:
            return
        self._trades[key].appendleft(tick)

    def get(self, key: str) -> list[TradeTick]:
        return list(self._trades.get(key, ()))
