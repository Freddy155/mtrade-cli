"""Interactive terminal UI."""

from __future__ import annotations

import curses
import enum
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .formatting import fmt_clock
from .local_db import add_symbol, remove_symbol
from .market_data import OrderBook, TradeTick
from .portfolio import PortfolioPosition
from .price_client import PriceFeed, Quote
from .quotes import parse_symbol, quote_key
from .symbol_master import lookup_name
from .util import chain_callback
from . import tui_render as render


class ViewMode(enum.Enum):
    WATCHLIST = "watchlist"
    SPLIT = "split"
    PORTFOLIO = "portfolio"


class SortMode(enum.Enum):
    CUSTOM = "custom"
    SYMBOL = "symbol"
    CHANGE = "change"
    NAME = "name"


class FocusPanel(enum.Enum):
    WATCHLIST = "watchlist"
    PORTFOLIO = "portfolio"


@dataclass
class WatchlistTUI:
    title: str
    symbols: list[tuple[str, str]]
    quotes: dict[str, Quote]
    names: dict[str, str]
    feed: PriceFeed
    db_path: Path | str
    watchlist: str
    default_exchange: str
    portfolio: list[PortfolioPosition] = field(default_factory=list)
    ws_address: str | None = None
    login_name: str = ""
    user_id: str = ""
    account_number: str = ""
    show_portfolio: bool = True
    show_pnl: bool = True
    show_sensitive: bool = False
    show_order_book: bool = False
    show_trades: bool = False
    view_mode: ViewMode = ViewMode.SPLIT
    sort_mode: SortMode = SortMode.CUSTOM
    focus: FocusPanel = FocusPanel.WATCHLIST
    status: str = ""
    input_buffer: str = ""
    input_mode: str | None = None
    show_help: bool = False
    filter_text: str = ""
    selected: int = 0
    scroll: int = 0
    portfolio_selected: int = 0
    portfolio_scroll: int = 0
    h_scroll: int = 0
    h_scroll_max: int = 0
    flash_until: dict[str, float] = field(default_factory=dict)
    _stop: threading.Event = field(default_factory=threading.Event)
    _dirty: threading.Event = field(default_factory=threading.Event)
    _last_clock: str = ""

    def run(self) -> None:
        if self.portfolio:
            self.show_portfolio = True
            self.view_mode = ViewMode.SPLIT if self.symbols else ViewMode.PORTFOLIO
        try:
            curses.wrapper(self._main)
        finally:
            self._stop.set()

    def display_symbols(self) -> list[tuple[str, str]]:
        rows = list(self.symbols)
        if self.filter_text:
            needle = self.filter_text.lower()
            rows = [
                item
                for item in rows
                if needle in item[1].lower()
                or needle in lookup_name(self.names, item[0], item[1]).lower()
                or needle in quote_key(item[0], item[1]).lower()
            ]
        if self.sort_mode == SortMode.SYMBOL:
            rows.sort(key=lambda x: x[1])
        elif self.sort_mode == SortMode.NAME:
            rows.sort(key=lambda x: lookup_name(self.names, x[0], x[1]))
        elif self.sort_mode == SortMode.CHANGE:
            rows.sort(
                key=lambda x: (self.quotes.get(quote_key(x[0], x[1])) or Quote(x[0], x[1])).change
                or 0.0,
                reverse=True,
            )
        return rows

    def selected_watch_key(self) -> str | None:
        rows = self.display_symbols()
        if not rows:
            return None
        exchange, symbol = rows[min(self.selected, len(rows) - 1)]
        return quote_key(exchange, symbol)

    def sync_detail_subscription(self) -> None:
        if not (self.show_order_book or self.show_trades):
            return
        rows = self.display_symbols()
        if not rows:
            return
        exchange, symbol = rows[min(self.selected, len(rows) - 1)]
        self.feed.subscribe_symbol_detail(exchange, symbol)

    def _main(self, stdscr: curses.window) -> None:
        def on_update(quote: Quote) -> None:
            self.flash_until[quote_key(quote.exchange, quote.symbol)] = time.monotonic() + 0.35
            self._dirty.set()

        def on_book(_book: OrderBook) -> None:
            self._dirty.set()

        def on_trade(_tick: TradeTick) -> None:
            self._dirty.set()

        prev_update = self.feed.on_update
        prev_book = self.feed.on_book
        prev_trade = self.feed.on_trade
        self.feed.on_update = chain_callback(prev_update, on_update)
        self.feed.on_book = chain_callback(prev_book, on_book)
        self.feed.on_trade = chain_callback(prev_trade, on_trade)

        curses.curs_set(0)
        stdscr.nodelay(True)
        stdscr.timeout(16)
        self._init_colors()

        while not self._stop.is_set():
            key = stdscr.getch()
            if key != -1 and self._handle_key(key):
                break

            clock = fmt_clock()
            now = time.monotonic()
            flashing = any(deadline > now for deadline in self.flash_until.values())
            if self._dirty.is_set() or clock != self._last_clock or flashing:
                self._last_clock = clock
                self._dirty.clear()
                self._draw(stdscr)

        self.feed.on_update = prev_update
        self.feed.on_book = prev_book
        self.feed.on_trade = prev_trade

    def _init_colors(self) -> None:
        if not curses.has_colors():
            return
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(4, curses.COLOR_YELLOW, -1)
        curses.init_pair(5, curses.COLOR_CYAN, -1)
        curses.init_pair(6, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_WHITE)

    def _draw(self, stdscr: curses.window) -> None:
        height, width = stdscr.getmaxyx()
        if height < 12 or width < 72:
            stdscr.erase()
            stdscr.addstr(0, 0, "terminal too small (need 72x12)")
            stdscr.refresh()
            return

        stdscr.erase()
        header_h, max_scroll = render.draw_header(self, stdscr, width)
        y = header_h
        footer_h = 2

        show_watch = self.view_mode in (ViewMode.WATCHLIST, ViewMode.SPLIT)
        show_port = self.show_portfolio and self.portfolio and self.view_mode in (
            ViewMode.PORTFOLIO,
            ViewMode.SPLIT,
        )
        show_side = self.show_order_book or self.show_trades
        main_width = (width * 58 // 100) if show_side else width
        side_x = main_width + 1
        side_width = width - side_x

        if show_watch and show_port:
            watch_h = max(5, (height - y - footer_h - 1) * 2 // 3)
            port_h = height - y - footer_h - watch_h - 1
        elif show_port:
            watch_h = 0
            port_h = height - y - footer_h - 1
        else:
            watch_h = height - y - footer_h - 1
            port_h = 0

        if show_watch:
            y, panel_scroll = render.draw_watchlist(self, stdscr, y, main_width, watch_h)
            max_scroll = max(max_scroll, panel_scroll)
        if show_port:
            y, panel_scroll = render.draw_portfolio(self, stdscr, y, main_width, port_h)
            max_scroll = max(max_scroll, panel_scroll)
        if show_side and side_width >= 24:
            max_scroll = max(
                max_scroll,
                render.draw_side_panel(
                    self, stdscr, header_h, side_x, side_width, height - footer_h - header_h
                ),
            )

        _, detail_scroll = render.draw_detail(self, stdscr, y, width)
        max_scroll = max(max_scroll, detail_scroll)
        self.h_scroll_max = max_scroll
        if self.h_scroll > self.h_scroll_max:
            self.h_scroll = self.h_scroll_max

        render.draw_footer(self, stdscr, height, width)
        if self.show_help:
            render.draw_help(stdscr, height, width)
        stdscr.refresh()

    def _handle_key(self, key: int) -> bool:
        if key == -1:
            return False
        if self.show_help:
            self.show_help = False
            self._dirty.set()
            return False
        if self.input_mode:
            handled = self._handle_input(key)
            self._dirty.set()
            return handled

        if key in (ord("q"), ord("Q"), 27):
            return True
        if key == ord("?"):
            self.show_help = True
            self._dirty.set()
            return False
        if key in (curses.KEY_LEFT,):
            self._scroll_horizontal(-8)
            return False
        if key in (curses.KEY_RIGHT,):
            self._scroll_horizontal(8)
            return False
        if key in (9, ord("1")):
            self.view_mode = ViewMode.WATCHLIST
            self.focus = FocusPanel.WATCHLIST
            self._reset_h_scroll()
        elif key == ord("2"):
            self.view_mode = ViewMode.SPLIT
            self._reset_h_scroll()
        elif key == ord("3"):
            self.view_mode = ViewMode.PORTFOLIO
            self.focus = FocusPanel.PORTFOLIO
            self._reset_h_scroll()
        elif key in (curses.KEY_UP, ord("k")):
            self._move(-1)
            self._reset_h_scroll()
        elif key in (curses.KEY_DOWN, ord("j")):
            self._move(1)
            self._reset_h_scroll()
        elif key in (curses.KEY_PPAGE,):
            self._move(-12)
        elif key in (curses.KEY_NPAGE,):
            self._move(12)
        elif key in (ord("g"), curses.KEY_HOME):
            self._jump(0)
        elif key in (ord("G"), curses.KEY_END):
            self._jump(-1)
        elif key in (ord("\t"), curses.KEY_BTAB):
            self._toggle_focus()
            self._reset_h_scroll()
        elif key in (ord("a"), ord("A")):
            self.input_mode = "add"
            self.input_buffer = ""
            self.status = "symbol: "
        elif key in (ord("d"), ord("D"), curses.KEY_DC):
            self._delete_selected()
        elif key in (ord("p"), ord("P")):
            if self.portfolio:
                self.show_portfolio = not self.show_portfolio
                if not self.show_portfolio and self.view_mode == ViewMode.SPLIT:
                    self.view_mode = ViewMode.WATCHLIST
        elif key in (ord("t"), ord("T")):
            self.show_pnl = not self.show_pnl
        elif key in (ord("m"), ord("M"), ord("$")):
            self.show_sensitive = not self.show_sensitive
        elif key in (ord("b"), ord("B")):
            self.show_order_book = not self.show_order_book
            self.sync_detail_subscription()
            self._reset_h_scroll()
        elif key in (ord("x"), ord("X")):
            self.show_trades = not self.show_trades
            self.sync_detail_subscription()
            self._reset_h_scroll()
        elif key in (ord("s"), ord("S")):
            modes = list(SortMode)
            self.sort_mode = modes[(modes.index(self.sort_mode) + 1) % len(modes)]
        elif key == ord("/"):
            self.input_mode = "filter"
            self.input_buffer = self.filter_text
            self.status = "filter: "
        else:
            return False
        self._dirty.set()
        return False

    def _handle_input(self, key: int) -> bool:
        if key == 27:
            self.input_mode = None
            self.input_buffer = ""
            self.status = ""
            return False
        if key in (10, 13, getattr(curses, "KEY_ENTER", 343)):
            text = self.input_buffer.strip()
            mode = self.input_mode
            self.input_mode = None
            self.input_buffer = ""
            if mode == "add" and text:
                self._submit_add(text)
            elif mode == "filter":
                self.filter_text = text
                self.selected = 0
                self.scroll = 0
                self._reset_h_scroll()
            return False
        if key in (curses.KEY_BACKSPACE, 127, 8):
            self.input_buffer = self.input_buffer[:-1]
            return False
        if 32 <= key <= 126:
            self.input_buffer += chr(key)
        return False

    def _toggle_focus(self) -> None:
        if not self.portfolio or not self.show_portfolio:
            self.focus = FocusPanel.WATCHLIST
            return
        self.focus = (
            FocusPanel.PORTFOLIO if self.focus == FocusPanel.WATCHLIST else FocusPanel.WATCHLIST
        )

    def _submit_add(self, text: str) -> None:
        try:
            exchange, symbol = parse_symbol(text, self.default_exchange)
        except ValueError as exc:
            self.status = str(exc)
            return
        key = quote_key(exchange, symbol)
        if any(ex == exchange and sym == symbol for ex, sym in self.symbols):
            self.status = f"{symbol} already listed"
            return
        if not add_symbol(exchange, symbol, watchlist=self.watchlist, db_path=self.db_path):
            self.status = f"{symbol} already listed"
            return
        self.symbols.append((exchange, symbol))
        self.feed.subscribe([(exchange, symbol)])
        if key not in self.names:
            self.names[key] = symbol
        self.selected = len(self.display_symbols()) - 1
        self.status = f"added {symbol}"

    def _delete_selected(self) -> None:
        rows = self.display_symbols()
        if not rows:
            return
        exchange, symbol = rows[min(self.selected, len(rows) - 1)]
        remove_symbol(exchange, symbol, watchlist=self.watchlist, db_path=self.db_path)
        if (exchange, symbol) in self.symbols:
            self.symbols.remove((exchange, symbol))
        self.quotes.pop(quote_key(exchange, symbol), None)
        self.selected = min(self.selected, max(0, len(self.display_symbols()) - 1))

    def _move(self, delta: int) -> None:
        if self.focus == FocusPanel.PORTFOLIO and self.portfolio:
            self.portfolio_selected = max(
                0, min(len(self.portfolio) - 1, self.portfolio_selected + delta)
            )
            return
        rows = self.display_symbols()
        if not rows:
            return
        self.selected = max(0, min(len(rows) - 1, self.selected + delta))
        if self.focus == FocusPanel.WATCHLIST:
            self.sync_detail_subscription()

    def _jump(self, index: int) -> None:
        if self.focus == FocusPanel.PORTFOLIO and self.portfolio:
            self.portfolio_selected = 0 if index == 0 else len(self.portfolio) - 1
            return
        rows = self.display_symbols()
        if not rows:
            return
        self.selected = 0 if index == 0 else len(rows) - 1
        self._reset_h_scroll()
        self.sync_detail_subscription()

    def _reset_h_scroll(self) -> None:
        self.h_scroll = 0
        self._dirty.set()

    def _scroll_horizontal(self, delta: int) -> None:
        if self.h_scroll_max <= 0:
            return
        self.h_scroll = max(0, min(self.h_scroll_max, self.h_scroll + delta))
        self._dirty.set()
