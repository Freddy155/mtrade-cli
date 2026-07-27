from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .formatting import APP_NAME


def quote_key(exchange: str, symbol: str) -> str:
    return f"{exchange}~{symbol}"


def parse_symbol(
    value: str,
    default_exchange: str = "CASE",
    *,
    strict: bool = True,
) -> tuple[str, str] | None:
    value = value.strip()
    if "~" in value:
        exchange, symbol = value.split("~", 1)
        exchange = exchange.strip()
        symbol = symbol.strip()
        if not exchange or not symbol:
            if strict:
                raise ValueError(f"Invalid symbol format: {value!r} (expected EXCHANGE~SYMBOL)")
            return None
        return exchange.upper(), symbol.upper()
    if not value:
        if strict:
            raise ValueError(f"Invalid symbol format: {value!r} (expected EXCHANGE~SYMBOL)")
        return None
    return default_exchange.upper(), value.upper()


def resolve_name(fields: dict[str, str], *keys: str, fallback: str) -> str:
    for key in keys:
        name = fields.get(key, "").strip()
        if name:
            return name
    return fallback


def quote_to_dict(quote: Any, names: dict[str, str] | None = None) -> dict:
    key = quote_key(quote.exchange, quote.symbol)
    return {
        "key": key,
        "exchange": quote.exchange,
        "symbol": quote.symbol,
        "description": (names or {}).get(key, quote.symbol),
        "last": quote.last,
        "bid": quote.bid,
        "ask": quote.ask,
        "bid_qty": quote.bid_qty,
        "ask_qty": quote.ask_qty,
        "last_qty": quote.last_qty,
        "change": quote.change,
        "pct_change": quote.pct_change,
        "volume": quote.volume,
        "high": quote.high,
        "low": quote.low,
        "open": quote.open,
        "close": quote.close,
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def snapshot_payload(quotes: dict[str, Any], names: dict[str, str]) -> dict:
    return {
        "type": "snapshot",
        "app": APP_NAME,
        "quotes": [quote_to_dict(q, names) for q in quotes.values()],
    }
