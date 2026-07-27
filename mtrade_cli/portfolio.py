"""Portfolio positions from the trade server."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .price_client import Quote
from .quotes import quote_key, resolve_name
from .util import parse_float


@dataclass
class PortfolioPosition:
    exchange: str
    symbol: str
    quantity: float
    avg_cost: float
    description: str
    lot_size: int = 1
    market_price: float | None = None

    @property
    def key(self) -> str:
        return quote_key(self.exchange, self.symbol)

    def pnl_today(self, quote: Quote | None) -> float | None:
        if quote is None or quote.change is None:
            return None
        return self.quantity * self.lot_size * quote.change

    def pnl_today_pct(self, quote: Quote | None) -> float | None:
        if quote is None:
            return None
        if quote.pct_change is not None:
            return quote.pct_change
        if quote.last is None or quote.change is None:
            return None
        prev_price = quote.last - quote.change
        if prev_price == 0:
            return None
        return quote.change / prev_price * 100.0

    def cost_basis(self) -> float:
        return self.quantity * self.lot_size * self.avg_cost

    def pnl_total(self, quote: Quote | None) -> float | None:
        last = quote.last if quote else self.market_price
        if last is None:
            return None
        return self.quantity * self.lot_size * (last - self.avg_cost)

    def pnl_total_pct(self, quote: Quote | None) -> float | None:
        pnl = self.pnl_total(quote)
        basis = self.cost_basis()
        if pnl is None or basis <= 0:
            return None
        return pnl / basis * 100.0


def parse_portfolio_rows(rows: list[dict[str, str]]) -> list[PortfolioPosition]:
    positions: list[PortfolioPosition] = []
    for fields in rows:
        exchange = fields.get("EXG", "").strip()
        symbol = fields.get("SYMBOL", "").strip()
        if not exchange or not symbol:
            continue
        qty = parse_float(fields.get("QTY"))
        if qty is None or qty == 0:
            continue
        description = resolve_name(
            fields,
            "SYM_SRT_DESC",
            "SYMBOL_DESCRIPTION",
            fallback=symbol,
        )
        positions.append(
            PortfolioPosition(
                exchange=exchange.upper(),
                symbol=symbol.upper(),
                quantity=qty,
                avg_cost=parse_float(fields.get("AVG_CST")) or 0.0,
                description=description,
                lot_size=int(parse_float(fields.get("LOT_SIZE")) or 1),
                market_price=parse_float(fields.get("MKT_PRI")),
            )
        )
    return positions


def _sum_optional(
    positions: list[PortfolioPosition],
    quotes: dict[str, Quote],
    getter: Callable[[PortfolioPosition, Quote | None], float | None],
) -> float | None:
    total = 0.0
    has_value = False
    for pos in positions:
        value = getter(pos, quotes.get(pos.key))
        if value is None:
            continue
        total += value
        has_value = True
    return total if has_value else None


def total_pnl_today(positions: list[PortfolioPosition], quotes: dict[str, Quote]) -> float | None:
    return _sum_optional(positions, quotes, lambda pos, quote: pos.pnl_today(quote))


def total_pnl_today_pct(
    positions: list[PortfolioPosition], quotes: dict[str, Quote]
) -> float | None:
    total_pnl = 0.0
    total_base = 0.0
    for pos in positions:
        quote = quotes.get(pos.key)
        pnl = pos.pnl_today(quote)
        if pnl is None or quote is None or quote.change is None:
            continue
        last = quote.last if quote.last is not None else pos.market_price
        if last is None:
            continue
        prev_price = last - quote.change
        if prev_price <= 0:
            continue
        total_pnl += pnl
        total_base += pos.quantity * pos.lot_size * prev_price
    if total_base <= 0:
        return None
    return total_pnl / total_base * 100.0


def total_pnl_unrealized(
    positions: list[PortfolioPosition], quotes: dict[str, Quote]
) -> float | None:
    return _sum_optional(positions, quotes, lambda pos, quote: pos.pnl_total(quote))


def total_pnl_unrealized_pct(
    positions: list[PortfolioPosition], quotes: dict[str, Quote]
) -> float | None:
    total_pnl = 0.0
    total_basis = 0.0
    for pos in positions:
        quote = quotes.get(pos.key)
        pnl = pos.pnl_total(quote)
        if pnl is None:
            continue
        basis = pos.cost_basis()
        if basis <= 0:
            continue
        total_pnl += pnl
        total_basis += basis
    if total_basis <= 0:
        return None
    return total_pnl / total_basis * 100.0


def position_market_value(pos: PortfolioPosition, quote: Quote | None) -> float | None:
    last = quote.last if quote else pos.market_price
    if last is None:
        return None
    return pos.quantity * pos.lot_size * last


def portfolio_total_value(
    positions: list[PortfolioPosition], quotes: dict[str, Quote]
) -> float | None:
    return _sum_optional(positions, quotes, position_market_value)


def position_weight_pct(
    pos: PortfolioPosition, quote: Quote | None, total_value: float | None
) -> float | None:
    value = position_market_value(pos, quote)
    if value is None or total_value is None or total_value <= 0:
        return None
    return value / total_value * 100.0
