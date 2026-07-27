"""TUI drawing and table layout."""

from __future__ import annotations

import curses
import time
from typing import TYPE_CHECKING

from .formatting import (
    APP_NAME,
    fmt_clock,
    fmt_market_qty,
    fmt_money,
    fmt_price,
    fmt_qty,
    fmt_sensitive,
    fmt_signed_money,
    fmt_signed_pct,
    fmt_trade_time,
    viewport_slice,
)
from .portfolio import (
    PortfolioPosition,
    portfolio_total_value,
    position_market_value,
    position_weight_pct,
    total_pnl_today,
    total_pnl_today_pct,
    total_pnl_unrealized,
    total_pnl_unrealized_pct,
)
from .price_client import Quote
from .quotes import quote_key
from .symbol_master import lookup_name

if TYPE_CHECKING:
    from .tui import WatchlistTUI

HELP_LINES = [
    "Keys",
    "  1/2/3   view mode (watchlist / split / portfolio)",
    "  Tab     switch panel focus",
    "  j/k     move selection",
    "  <- ->   scroll wide rows",
    "  a d     add / remove symbol",
    "  / s     filter / sort",
    "  b x     order book / trades",
    "  m $     reveal account & balances",
    "  p t     portfolio panel / PnL column",
    "  ? q     help / quit",
]


def draw_header(app: WatchlistTUI, stdscr: curses.window, width: int) -> tuple[int, int]:
    clock = fmt_clock()
    title = f" {APP_NAME}  {app.title}  {clock} "
    horizontal_rule(stdscr, 0, 0, width, title, curses.color_pair(6) | curses.A_BOLD)
    row = 1

    account = fmt_sensitive(app.account_number, visible=app.show_sensitive)
    user = fmt_sensitive(app.login_name or app.user_id, visible=app.show_sensitive)
    subline = f"Account {account}   User {user}"
    max_scroll = draw_scrolled(stdscr, row, 2, width - 4, subline, curses.A_DIM, app.h_scroll)

    parts: list[str] = [app.view_mode.value, f"sort:{app.sort_mode.value}"]
    if app.ws_address:
        parts.append(app.ws_address)
    if app.h_scroll_max > 0:
        parts.append("<->")
    if app.show_pnl and app.portfolio:
        day = total_pnl_today(app.portfolio, app.quotes)
        day_pct = total_pnl_today_pct(app.portfolio, app.quotes)
        total = total_pnl_unrealized(app.portfolio, app.quotes)
        total_pct = total_pnl_unrealized_pct(app.portfolio, app.quotes)
        if day is not None:
            parts.append(
                "Day "
                f"{fmt_signed_money(day, visible=app.show_sensitive)}"
                f" ({fmt_signed_pct(day_pct, visible=app.show_sensitive)})"
            )
        if total is not None:
            parts.append(
                "Total "
                f"{fmt_signed_money(total, visible=app.show_sensitive)}"
                f" ({fmt_signed_pct(total_pct, visible=app.show_sensitive)})"
            )
    if app.portfolio:
        total = portfolio_total_value(app.portfolio, app.quotes)
        if total is not None:
            parts.append(f"Holdings {fmt_money(total, visible=app.show_sensitive)}")
    status = "  ".join(parts)

    if status:
        status_x = width - len(status) - 2
        if status_x > 2 and status_x > len(subline) + 2:
            safe_addstr(stdscr, row, status_x, status, curses.A_DIM)
        else:
            row += 1
            max_scroll = max(
                max_scroll,
                draw_scrolled(stdscr, row, 2, width - 4, status, curses.A_DIM, app.h_scroll),
            )

    return row + 1, max_scroll


def draw_watchlist(app: WatchlistTUI, stdscr: curses.window, y: int, width: int, height: int) -> tuple[int, int]:
    active = app.focus.value == "watchlist"
    panel_header(stdscr, y, width, "Watchlist", active=active)
    y += 1
    cols = watchlist_columns()
    header = header_line(cols)
    max_scroll = draw_scrolled(stdscr, y, 1, width - 2, header, curses.A_UNDERLINE, app.h_scroll)
    y += 1

    rows = app.display_symbols()
    body_h = max(0, height - 2)
    if app.selected < app.scroll:
        app.scroll = app.selected
    if app.selected >= app.scroll + body_h:
        app.scroll = app.selected - body_h + 1

    for i, (exchange, symbol) in enumerate(rows[app.scroll : app.scroll + body_h]):
        abs_idx = app.scroll + i
        key = quote_key(exchange, symbol)
        quote = app.quotes.get(key)
        selected = abs_idx == app.selected and active
        attr = row_attr(app, key, quote, selected)
        line = format_watch_row(lookup_name(app.names, exchange, symbol), symbol, quote, cols)
        max_scroll = max(max_scroll, draw_scrolled(stdscr, y + i, 1, width - 2, line, attr, app.h_scroll))

    if not rows:
        safe_addstr(stdscr, y, 2, "empty — a to add")
    return y + body_h + 1, max_scroll


def draw_portfolio(app: WatchlistTUI, stdscr: curses.window, y: int, width: int, height: int) -> tuple[int, int]:
    active = app.focus.value == "portfolio"
    panel_header(stdscr, y, width, "Portfolio", active=active)
    y += 1
    cols = portfolio_columns(app.show_pnl)
    header = header_line(cols)
    max_scroll = draw_scrolled(stdscr, y, 1, width - 2, header, curses.A_UNDERLINE, app.h_scroll)
    y += 1

    body_h = max(0, height - 2)
    if app.portfolio_selected < app.portfolio_scroll:
        app.portfolio_scroll = app.portfolio_selected
    if app.portfolio_selected >= app.portfolio_scroll + body_h:
        app.portfolio_scroll = app.portfolio_selected - body_h + 1

    total_value = portfolio_total_value(app.portfolio, app.quotes)
    visible = app.portfolio[app.portfolio_scroll : app.portfolio_scroll + body_h]
    for i, pos in enumerate(visible):
        abs_idx = app.portfolio_scroll + i
        quote = app.quotes.get(pos.key)
        selected = abs_idx == app.portfolio_selected and active
        attr = row_attr(app, pos.key, quote, selected)
        line = format_portfolio_row(
            pos, quote, cols, app.names, app.show_pnl, app.show_sensitive, total_value
        )
        max_scroll = max(max_scroll, draw_scrolled(stdscr, y + i, 1, width - 2, line, attr, app.h_scroll))
    return y + body_h + 1, max_scroll


def draw_detail(app: WatchlistTUI, stdscr: curses.window, y: int, width: int) -> tuple[int, int]:
    rows = app.display_symbols()
    if app.focus.value == "watchlist" and rows:
        exchange, symbol = rows[min(app.selected, len(rows) - 1)]
        quote = app.quotes.get(quote_key(exchange, symbol))
        text = detail_text(exchange, symbol, lookup_name(app.names, exchange, symbol), quote)
    elif app.portfolio and app.focus.value == "portfolio":
        pos = app.portfolio[min(app.portfolio_selected, len(app.portfolio) - 1)]
        quote = app.quotes.get(pos.key)
        text = detail_text(
            pos.exchange,
            pos.symbol,
            lookup_name(app.names, pos.exchange, pos.symbol),
            quote,
        )
        holding_value = position_market_value(pos, quote)
        weight = position_weight_pct(pos, quote, portfolio_total_value(app.portfolio, app.quotes))
        text += f"  qty {fmt_qty(pos.quantity, visible=app.show_sensitive)}"
        if weight is not None:
            text += f"  {fmt_price(weight, decimals=1, suffix='%')} wt"
        if app.show_pnl:
            day = pos.pnl_today(quote)
            day_pct = pos.pnl_today_pct(quote)
            total = pos.pnl_total(quote)
            total_pct = pos.pnl_total_pct(quote)
            text += (
                f"  day {fmt_signed_money(day, visible=app.show_sensitive)}"
                f" ({fmt_signed_pct(day_pct, visible=app.show_sensitive)})"
                f"  total {fmt_signed_money(total, visible=app.show_sensitive)}"
                f" ({fmt_signed_pct(total_pct, visible=app.show_sensitive)})"
            )
        text += (
            f"  avg {fmt_money(pos.avg_cost, visible=app.show_sensitive)}"
            f"  val {fmt_money(holding_value, visible=app.show_sensitive)}"
        )
    else:
        text = "—"
    max_scroll = draw_scrolled(stdscr, y, 1, width - 2, f" {text} ", curses.A_DIM, app.h_scroll)
    return y + 1, max_scroll


def draw_footer(app: WatchlistTUI, stdscr: curses.window, height: int, width: int) -> None:
    keys = "? help   <- -> scroll   m reveal   q quit"
    status = app.status
    if app.input_mode:
        status = f"{app.status}{app.input_buffer}_"
    safe_addstr(stdscr, height - 2, 0, keys[: width - 1], curses.A_DIM)
    safe_addstr(stdscr, height - 1, 0, status[: width - 1], curses.A_BOLD)


def draw_help(stdscr: curses.window, height: int, width: int) -> None:
    lines = HELP_LINES + ["", "any key to close"]
    box_h = min(len(lines) + 2, height - 2)
    box_w = min(max(len(max(lines, key=len)) + 4, 40), width - 2)
    top = (height - box_h) // 2
    left = (width - box_w) // 2
    for row in range(box_h):
        safe_addstr(stdscr, top + row, left, " " * box_w, curses.color_pair(7))
    for i, line in enumerate(lines[: box_h - 2]):
        safe_addstr(stdscr, top + 1 + i, left + 2, line[: box_w - 4], curses.color_pair(7))


def draw_side_panel(
    app: WatchlistTUI, stdscr: curses.window, y: int, x: int, width: int, height: int
) -> int:
    key = app.selected_watch_key()
    if not key:
        safe_addstr(stdscr, y, x, "select symbol", curses.A_DIM)
        return 0

    max_scroll = 0
    book_h = height
    if app.show_order_book and app.show_trades:
        book_h = max(6, height * 55 // 100)

    row_y = y
    if app.show_order_book:
        panel_header(stdscr, row_y, width, "Book", active=False, col=x)
        row_y += 1
        book = app.feed.get_book(key)
        header = f"{'Bid':>8} {'Qty':>7}  {'Ask':>8} {'Qty':>7}"
        max_scroll = max(max_scroll, draw_scrolled(stdscr, row_y, x + 1, width - 2, header, curses.A_UNDERLINE, app.h_scroll))
        row_y += 1
        levels = book.levels if book else []
        body_h = book_h - 3 if app.show_trades else height - 2
        for i in range(max(0, body_h)):
            if i < len(levels):
                level = levels[i]
                line = (
                    f"{fmt_price(level.bid_price):>8} {fmt_market_qty(level.bid_qty):>7}  "
                    f"{fmt_price(level.ask_price):>8} {fmt_market_qty(level.ask_qty):>7}"
                )
            else:
                line = ""
            max_scroll = max(max_scroll, draw_scrolled(stdscr, row_y + i, x + 1, width - 2, line, 0, app.h_scroll))
        row_y += body_h + 1

    if app.show_trades:
        panel_header(stdscr, row_y, width, "Trades", active=False, col=x)
        row_y += 1
        header = f"{'When':<19} {'':3} {'Price':>8} {'Qty':>7}"
        max_scroll = max(max_scroll, draw_scrolled(stdscr, row_y, x + 1, width - 2, header, curses.A_UNDERLINE, app.h_scroll))
        row_y += 1
        trades = app.feed.get_trades(key)
        body_h = (height - (row_y - y)) - 1
        for i in range(max(0, body_h)):
            if i < len(trades):
                tick = trades[i]
                side = tick.side or " "
                when = fmt_trade_time(tick.time)
                line = f"{when:<19} {side:3} {fmt_price(tick.price):>8} {fmt_market_qty(tick.volume):>7}"
                attr = curses.color_pair(1) if side == "B" else curses.color_pair(2) if side == "S" else 0
            else:
                line = ""
                attr = 0
            max_scroll = max(max_scroll, draw_scrolled(stdscr, row_y + i, x + 1, width - 2, line, attr, app.h_scroll))
    return max_scroll


def row_attr(app: WatchlistTUI, key: str, quote: Quote | None, selected: bool) -> int:
    if selected:
        return curses.color_pair(3) | curses.A_BOLD
    if app.flash_until.get(key, 0) > time.monotonic():
        return curses.color_pair(4) | curses.A_BOLD
    if quote and quote.change is not None:
        return curses.color_pair(1) if quote.change >= 0 else curses.color_pair(2)
    return curses.A_NORMAL


def panel_header(
    stdscr: curses.window, y: int, width: int, title: str, *, active: bool, col: int = 0
) -> None:
    mark = ">" if active else " "
    text = f"{mark} {title} ".ljust(width - 1, "-")
    attr = curses.A_BOLD | (curses.color_pair(5) if active else 0)
    safe_addstr(stdscr, y, col, text[:width], attr)


def horizontal_rule(stdscr: curses.window, y: int, x: int, width: int, label: str, attr: int = 0) -> None:
    line = label.center(width, "-")
    safe_addstr(stdscr, y, x, line[:width], attr)


def draw_scrolled(
    stdscr: curses.window, y: int, x: int, width: int, text: str, attr: int, scroll: int
) -> int:
    visible, _, max_scroll = viewport_slice(text, scroll, width)
    safe_addstr(stdscr, y, x, visible, attr)
    return max_scroll


def safe_addstr(stdscr: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    try:
        stdscr.addnstr(y, x, text, max(0, stdscr.getmaxyx()[1] - x - 1), attr)
    except curses.error:
        pass


def watchlist_columns() -> list[tuple[str, int]]:
    return [
        ("name", 22),
        ("sym", 8),
        ("last", 10),
        ("bid", 8),
        ("bqty", 8),
        ("ask", 8),
        ("aqty", 8),
        ("chg", 8),
        ("pct", 8),
        ("vol", 10),
    ]


def portfolio_columns(show_pnl: bool) -> list[tuple[str, int]]:
    cols = [
        ("name", 20),
        ("sym", 8),
        ("qty", 8),
        ("last", 10),
        ("wt", 7),
        ("value", 12),
    ]
    if show_pnl:
        cols.append(("day_pnl", 10))
        cols.append(("day_pct", 7))
        cols.append(("tot_pnl", 10))
        cols.append(("tot_pct", 7))
    return cols


def header_line(cols: list[tuple[str, int]]) -> str:
    labels = {
        "name": "Name",
        "sym": "Sym",
        "last": "Last",
        "bid": "Bid",
        "bqty": "BQ",
        "ask": "Ask",
        "aqty": "AQ",
        "chg": "Chg",
        "pct": "%",
        "vol": "Vol",
        "day_pnl": "Day",
        "day_pct": "D%",
        "tot_pnl": "Total",
        "tot_pct": "T%",
        "wt": "Wt%",
        "qty": "Qty",
        "value": "Value",
    }
    return " ".join(
        f"{labels[key]:<{width}}" if key == "name" else f"{labels[key]:>{width}}"
        for key, width in cols
    )


def format_watch_row(name: str, symbol: str, quote: Quote | None, cols: list[tuple[str, int]]) -> str:
    name_w = next(w for k, w in cols if k == "name")
    values = {
        "name": name[:name_w],
        "sym": symbol,
        "last": fmt_price(quote.last if quote else None),
        "bid": fmt_price(quote.bid if quote else None),
        "bqty": fmt_market_qty(quote.bid_qty) if quote else "—",
        "ask": fmt_price(quote.ask if quote else None),
        "aqty": fmt_market_qty(quote.ask_qty) if quote else "—",
        "chg": fmt_price(quote.change if quote else None),
        "pct": fmt_price(quote.pct_change if quote else None, decimals=2, suffix="%"),
        "vol": fmt_price(quote.volume if quote else None, decimals=0),
    }
    if quote is None:
        values["last"] = "..."
    return join_columns(values, cols)


def format_portfolio_row(
    pos: PortfolioPosition,
    quote: Quote | None,
    cols: list[tuple[str, int]],
    names: dict[str, str],
    show_pnl: bool,
    show_sensitive: bool,
    total_value: float | None,
) -> str:
    last = quote.last if quote else pos.market_price
    value = position_market_value(pos, quote)
    weight = position_weight_pct(pos, quote, total_value)
    name_w = next(w for k, w in cols if k == "name")
    values = {
        "name": lookup_name(names, pos.exchange, pos.symbol)[:name_w],
        "sym": pos.symbol,
        "qty": fmt_qty(pos.quantity, visible=show_sensitive),
        "last": fmt_price(last),
        "wt": fmt_price(weight, decimals=1, suffix="%"),
        "value": fmt_money(value, visible=show_sensitive),
        "day_pnl": fmt_signed_money(pos.pnl_today(quote), visible=show_sensitive) if show_pnl else "",
        "day_pct": fmt_signed_pct(pos.pnl_today_pct(quote), visible=show_sensitive) if show_pnl else "",
        "tot_pnl": fmt_signed_money(pos.pnl_total(quote), visible=show_sensitive) if show_pnl else "",
        "tot_pct": fmt_signed_pct(pos.pnl_total_pct(quote), visible=show_sensitive) if show_pnl else "",
    }
    return join_columns(values, cols)


def detail_text(exchange: str, symbol: str, name: str, quote: Quote | None) -> str:
    if not quote:
        return f"{name} ({symbol})"
    return (
        f"{name} ({exchange}:{symbol})"
        f"  last {fmt_price(quote.last)}"
        f"  bid {fmt_price(quote.bid)}"
        f"  ask {fmt_price(quote.ask)}"
        f"  chg {fmt_price(quote.change)}"
    )


def join_columns(values: dict[str, str], cols: list[tuple[str, int]]) -> str:
    parts = []
    for key, width in cols:
        text = values.get(key, "")
        if key == "name":
            parts.append(f"{text:<{width}}")
        else:
            parts.append(f"{text:>{width}}")
    return " ".join(parts)
